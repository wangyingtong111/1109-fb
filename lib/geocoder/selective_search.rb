require 'geocoder/exceptions'

module Geocoder

  ##
  # Selective determination on top of Geocoder.search.
  #
  # A service desk often receives several same-named candidates from a
  # local directory. This class keeps the original service ordering for
  # browsing, but adds a criteria-based entry point: an address is only
  # filled in when exactly one candidate verifiably matches the
  # application's confirmed scope (eg a business district). Results that
  # lack the required attribute are treated as indeterminate -- they are
  # never merged with precise matches on display-name string alone.
  #
  # Manual confirmations are kept in a registry keyed by
  # [application_id, query text], so opening another search for the same
  # application does not overwrite a previous approval. A confirmation
  # records the candidate's source id and the adopted basis; if a later
  # query uses a formally different scope, the confirmation is retired to
  # history and its coordinates are never reused as a new selection.
  #
  class SelectiveSearch

    ##
    # A single geocoding result plus its original position in the
    # service's result ordering.
    #
    class Candidate
      attr_reader :result, :position

      def initialize(result, position)
        @result = result
        @position = position
      end

      def coordinates
        result.coordinates
      end

      def display_name
        self[:display_name] || self[:address]
      end

      def source_id
        self[:source_id]
      end

      def deprecated?
        value = self[:deprecated]
        value == true || value.to_s == 'true' ||
          self[:status].to_s == 'deprecated'
      end

      ##
      # The real attributes as delivered by the directory/lookup.
      #
      def attributes
        result.respond_to?(:data) && result.data.is_a?(Hash) ? result.data : {}
      end

      def [](attr)
        if result.respond_to?(attr)
          result.public_send(attr)
        else
          data = attributes
          data[attr.to_s] || data[attr.to_sym]
        end
      end
    end

    ##
    # A candidate annotated with the per-attribute matching basis.
    #
    class Entry
      attr_reader :candidate, :basis

      def initialize(candidate, basis)
        @candidate = candidate
        @basis = basis
      end

      def matched?
        basis.values.all? { |v| v == :matched }
      end

      def indeterminate?
        basis.values.any? { |v| v == :indeterminate } &&
          basis.values.none? { |v| v == :unmatched }
      end

      def unmatched?
        basis.values.any? { |v| v == :unmatched }
      end
    end

    ##
    # The outcome of evaluating criteria against the current candidates.
    #
    class Decision
      attr_reader :criteria, :entries, :confirmation

      def initialize(criteria:, entries:, confirmation: nil, confirmed_candidate: nil)
        @criteria = criteria
        @entries = entries
        @confirmation = confirmation
        @confirmed_candidate = confirmed_candidate
      end

      def matched
        entries.select(&:matched?).map(&:candidate)
      end

      def indeterminate
        entries.select(&:indeterminate?).map(&:candidate)
      end

      def unmatched
        entries.select(&:unmatched?).map(&:candidate)
      end

      def status
        @status ||=
          if @confirmed_candidate
            :selected
          elsif matched.size == 1 && indeterminate.empty?
            :selected
          elsif matched.empty?
            :pending
          else
            :ambiguous
          end
      end

      def selected?
        status == :selected
      end

      def pending?
        status == :pending
      end

      def ambiguous?
        status == :ambiguous
      end

      ##
      # True when the selection carries the identity of a previous manual
      # confirmation rather than a fresh criteria match.
      #
      def from_confirmation?
        !@confirmed_candidate.nil?
      end

      def candidate
        return @confirmed_candidate if @confirmed_candidate
        matched.first if selected?
      end

      def coordinates
        candidate && candidate.coordinates
      end

      ##
      # Original position of the selected candidate in the service's
      # result ordering (zero-based).
      #
      def position
        candidate && candidate.position
      end
    end

    ##
    # A recorded manual approval. Holds the source id of the chosen
    # location and the basis (eg business district) adopted at confirm
    # time. Retired confirmations are kept as history only.
    #
    class Confirmation
      attr_reader :application_id, :query_text, :source_id, :display_name,
        :coordinates, :attributes, :basis

      def initialize(application_id:, query_text:, source_id:, display_name:,
                     coordinates:, attributes:, basis:)
        @application_id = application_id
        @query_text = query_text
        @source_id = source_id
        @display_name = display_name
        @coordinates = coordinates
        @attributes = attributes
        @basis = basis
        @historical = false
      end

      def historical?
        @historical
      end

      def retire!
        @historical = true
      end
    end

    @registry = {}

    class << self
      attr_reader :registry

      def reset_registry!
        @registry = {}
      end

      def normalize_basis(basis)
        basis.to_h.each_with_object({}) do |(key, value), normalized|
          normalized[key.to_s] = value.to_s
        end
      end
    end

    attr_reader :application_id, :query, :candidates

    def initialize(query, application_id:, **options)
      @application_id = application_id
      @query = query.is_a?(Geocoder::Query) ? query : Geocoder::Query.new(query, options)
      refresh
    end

    def query_text
      query.text
    end

    ##
    # Re-run the query and rebuild the candidate list. Existing
    # confirmations are preserved; identity is re-recognized by source id
    # on the next #select call, regardless of result ordering.
    #
    def refresh
      results = Geocoder.search(query)
      @candidates = results.each_with_index.map do |result, index|
        Candidate.new(result, index)
      end
      self
    end

    ##
    # Evaluate criteria (eg {district: "South"}) against all candidates.
    # Returns a Decision; never writes to the confirmation registry.
    #
    def select(criteria = {})
      entries = build_entries(criteria)
      confirmation = self.confirmation
      confirmed_candidate = nil
      if confirmation
        if confirmation.basis == self.class.normalize_basis(criteria)
          confirmed_candidate = candidates.find do |candidate|
            candidate.source_id == confirmation.source_id
          end
          confirmation.retire! unless confirmed_candidate
        else
          # scope formally changed: keep as history, never reuse old
          # coordinates as a new selection
          confirmation.retire!
        end
      end
      Decision.new(
        criteria: criteria,
        entries: entries,
        confirmation: confirmation,
        confirmed_candidate: confirmed_candidate
      )
    end

    ##
    # Preview the selectable entries and their matching basis without
    # confirming anything.
    #
    alias_method :preview, :select

    ##
    # Record a manual approval for the given candidate (a Candidate or
    # its original position). Raises DeprecatedSourceError if the
    # candidate's source has been deprecated; any existing confirmation
    # (delivery receipt) is left untouched in that case.
    #
    def confirm(candidate_or_position, basis: {})
      candidate =
        if candidate_or_position.is_a?(Candidate)
          candidate_or_position
        else
          candidates.fetch(candidate_or_position)
        end
      if candidate.deprecated?
        raise DeprecatedSourceError,
          "source #{candidate.source_id.inspect} has been deprecated; " \
          "a new candidate must be selected"
      end
      confirmation = Confirmation.new(
        application_id: application_id,
        query_text: query_text,
        source_id: candidate.source_id,
        display_name: candidate.display_name,
        coordinates: candidate.coordinates,
        attributes: candidate.attributes,
        basis: self.class.normalize_basis(basis)
      )
      self.class.registry[registry_key] = confirmation
      confirmation
    end

    ##
    # The current confirmation for this application and query, if any.
    #
    def confirmation
      self.class.registry[registry_key]
    end

    private

    def registry_key
      [application_id, query_text]
    end

    def build_entries(criteria)
      candidates.map do |candidate|
        basis = {}
        criteria.each do |attr, expected|
          value = candidate[attr]
          basis[attr.to_sym] =
            if value.nil?
              :indeterminate
            elsif value.to_s == expected.to_s
              :matched
            else
              :unmatched
            end
        end
        Entry.new(candidate, basis)
      end
    end
  end
end
