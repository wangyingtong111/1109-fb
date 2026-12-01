require "securerandom"
require "friendly_id/candidate"

module FriendlyId
  # This class provides the slug candidate functionality.
  # @see FriendlyId::Slugged
  class Candidates
    include Enumerable

    def initialize(object, *array)
      @object = object
      values = array.length == 1 && array.first.is_a?(Array) ? array.first : array
      @entries = to_candidate_entries(object, values)
      # Normalized slug => slug, shared by every decision so the same value is
      # normalized only once even when the collection is shared between scopes.
      @normalized_slugs = {}
    end

    # The candidate entries, preserving their order and provider information.
    attr_reader :entries

    # The most recent {FriendlyId::Candidates::Decision} taken against this
    # collection. Kept so a follow-up report inspection costs nothing.
    attr_accessor :last_decision

    # Lazily yield the normalized slugs in the same format the legacy slug
    # generator and conflict resolvers expect. Blank and reserved entries are
    # filtered exactly the way the original implementation did.
    def each
      return legacy_slugs unless block_given?

      legacy_slugs.each { |slug| yield slug }
    end

    # Walk the candidates against an availability check and return a
    # {FriendlyId::Candidates::Decision} describing what happened. Providers for
    # candidates that were never reached are not invoked.
    def decide(availability_check)
      decision = Decision.new(self, availability_check)
      decision.resolve
      @last_decision = decision
      decision
    end

    # Build a report without picking a winner: every candidate is evaluated in
    # order so the report can show how each one would fare in this scope. The
    # decision for a given check is reused, so previewing after generating never
    # re-runs a provider, normalization, or availability query.
    def preview(availability_check)
      decision = @last_decision && @last_decision.for_check?(availability_check) ?
        @last_decision : decide(availability_check)
      decision.tap do
        decision.entries.each do |entry|
          decision.evaluate(entry) unless decision.evaluated?(entry)
        end
      end
    end

    # Normalized values computed so far, keyed by the raw normalized string.
    attr_reader :normalized_slugs

    def object
      @object
    end

    # The first non-blank normalized slug, used as the base for the conflict
    # resolver. Blank candidates are excluded so an empty base never produces a
    # separator with nothing in front of it. Falls back to the first slug when
    # every candidate is blank, preserving the legacy enumerable contract.
    def conflict_base
      decision = last_decision || decide(->(_slug) { true })
      non_blank = decision.entries.reject { |entry| decision.state_for(entry) == :blank }
      return nil if non_blank.empty?

      non_blank.first.slug
    end

    private

    # Materialize the normalized slugs in the legacy format. Blank entries are
    # dropped first, then reserved ones; when every entry was dropped the
    # original values are kept so validation still has something to reject.
    #
    # This view deliberately treats every normalized slug as available: it is
    # independent from a real generation decision, so reserved entries survive
    # for the model's exclusion validation instead of being turned into UUIDs.
    def legacy_slugs
      decision = Decision.new(self, ->(_slug) { true }).resolve_all
      non_blank = decision.entries.reject { |entry| decision.state_for(entry) == :blank }
      non_blank = decision.entries if non_blank.empty?
      usable = non_blank.reject { |entry| decision.state_for(entry) == :reserved }
      usable = non_blank if usable.empty?
      usable.map(&:slug)
    end

    def to_candidate_entries(object, array)
      array.map { |candidate| Candidate.new(object, providers_for(object, candidate)) }
    end

    def providers_for(object, candidate)
      case candidate
      when Candidate
        candidate.providers
      when String
        [-> { candidate }]
      when Array
        candidate.flat_map { |part| providers_for(object, part) }
      when Symbol
        [object.method(candidate)]
      else
        if candidate.respond_to?(:call)
          [candidate]
        else
          [-> { candidate.to_s }]
        end
      end
    end

    # The outcome of walking a {FriendlyId::Candidates} collection against one
    # scope's availability check. A decision is cheap to inspect repeatedly:
    # asking for its report never invokes another provider.
    class Decision
      attr_reader :entries, :selected, :availability_check

      def initialize(candidates, availability_check)
        @candidates = candidates
        @entries = candidates.entries
        @availability_check = availability_check
        @selected = nil
        # Availability answers keyed by normalized slug, so a normalized value
        # is queried at most once within this scope's decision.
        @availability = {}
        # Per-entry states recorded for this specific scope. Sharing a
        # Candidates collection across scopes therefore keeps provider calls and
        # normalization global while keeping outcomes scope-specific.
        @states = {}
      end

      def for_check?(check)
        check.equal?(availability_check)
      end

      def resolve
        entries.each do |entry|
          state = evaluate(entry)
          if selectable?(state)
            @selected = entry
            break
          end
        end
        self
      end

      # Reserved entries are never selected by generation: they are skipped so
      # a later candidate can win, matching the legacy filter behavior. They
      # remain visible through the enumerable view for model validation.
      def selectable?(state)
        state == :available
      end

      # Evaluate every entry regardless of availability, without recording a
      # winner. Used by the legacy enumerable view which needs all normalized
      # slugs even when the first one is already usable.
      def resolve_all
        entries.each { |entry| evaluate(entry) }
        self
      end

      # Evaluate a single entry and record the state it reached. Already
      # evaluated entries are left untouched so no step is ever performed twice.
      def evaluate(entry)
        return @states[entry] if @states.key?(entry)

        begin
          entry.materialize!(@candidates.normalized_slugs)
          @states[entry] = classify(entry)
        rescue StandardError => error
          entry.error = error
          @states[entry] = :error
          raise
        end

        @states[entry]
      end

      def state_for(entry)
        @states[entry] || :unevaluated
      end

      def evaluated?(entry)
        @states.key?(entry)
      end

      def slug
        selected&.slug
      end

      def report
        Report.new(entries, selected, @states)
      end

      private

      def classify(entry)
        return :blank if entry.slug.empty?

        # Reserved words are only unavailable when the config says so. By
        # default the generator treats them like any other slug and leaves the
        # rejection to the model's exclusion validation, mirroring the legacy
        # SlugGenerator#available? behavior.
        if reserved_state_for(entry)
          return :conflict if reserved_as_conflict?(entry)
          return :reserved
        end

        available?(entry.slug) ? :available : :conflict
      end

      # Reserved entries still get marked so the legacy enumerable view can
      # filter them, but they remain selectable unless treated as a conflict.
      def reserved_state_for(entry)
        config = @candidates.object.friendly_id_config
        return nil unless config.uses?(::FriendlyId::Reserved)
        return nil unless config.reserved_words
        return nil unless config.reserved_words.include?(entry.slug)

        :reserved
      end

      def reserved_as_conflict?(entry)
        @candidates.object.friendly_id_config.treat_reserved_as_conflict
      end

      def available?(slug)
        @availability.fetch(slug) do
          @availability[slug] = availability_check.call(slug)
        end
      end
    end

    # An immutable-ish view over a decision's entries suitable for display or
    # logging. Building it performs no evaluation of its own.
    class Report
      attr_reader :selected

      def initialize(entries, selected, states)
        @entries = entries
        @selected = selected
        @states = states
      end

      def entries
        @entries.map { |entry| EntryReport.new(entry, entry == selected, @states[entry] || :unevaluated) }
      end

      def selected_slug
        selected&.slug
      end

      def to_a
        entries
      end
    end

    # Serializable description of one candidate's role in a decision.
    class EntryReport
      STATES = Candidate::STATES + [:error]

      attr_reader :state, :slug, :source

      def initialize(entry, selected, state)
        @entry = entry
        @state = state
        @slug = entry.slug
        @source = entry.source
        @selected = selected
      end

      def selected?
        @selected
      end

      def evaluated?
        state != :unevaluated
      end

      def unevaluated?
        !evaluated?
      end

      def to_h
        {
          state: state,
          slug: slug,
          source: source,
          evaluated: evaluated?,
          selected: selected?
        }
      end
    end
  end
end
