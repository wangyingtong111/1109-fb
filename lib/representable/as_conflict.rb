# frozen_string_literal: true

module Representable
  # Adjudicates collisions between several internal properties that declare the
  # same external key through the existing `:as` mechanism (or resolve to the
  # same name at runtime via a dynamic `:as`).
  #
  # The diagnosis always uses the shape
  #
  #   { "ref" => ["id", "origin"] }
  #
  # where the hash key is the contested external key and the array lists the
  # contending internal field names in declaration order. The machine-readable
  # receipt returned by {AsConflictError#report} wraps it as
  # `{ "conflict" => { "ref" => ["id", "origin"] } }`.
  #
  # A {Session} is created per `#to_hash`/`#from_hash` call and is carried only
  # by the mutable pipeline options. It never writes to Definitions, Bindings or
  # class-level caches, so two representer contracts (or two protocol versions
  # queried for the same object) can never share a verdict or a cached order.
  module AsConflict
    # Raised when participating declarations contend for one external key and
    # the current protocol/call did not state an authoritative source.
    class Error < RuntimeError
      attr_reader :conflicts, :direction, :representer, :attribution,
                  :resolutions, :participants

      def initialize(conflicts, message = nil, direction: :render,
                     representer: nil, attribution: {}, resolutions: {},
                     participants: {})
        @conflicts     = self.class.normalize_report(conflicts)
        @direction     = direction.to_sym
        @representer   = representer
        @attribution   = self.class.normalize_map(attribution)
        @resolutions   = self.class.normalize_map(resolutions)
        @participants  = participants
        super(message || build_message)
      end

      # `{ "conflict" => { "ref" => ["id", "origin"] } }`.
      def report
        {"conflict" => @conflicts}
      end

      alias_method :to_h, :report

      def self.normalize_report(report)
        return {} unless report.is_a?(::Hash)

        report.each_with_object({}) do |(key, fields), output|
          output[key.to_s] = Array(fields).map(&:to_s)
        end
      end

      def self.normalize_map(map)
        return {} unless map.is_a?(::Hash)

        map.each_with_object({}) do |(key, value), output|
          output[key.to_s] = value.nil? ? nil : value.to_s
        end
      end

      private

      def build_message
        details = @conflicts.map do |key, fields|
          "external key #{key.inspect} is claimed by internal fields " \
            "#{fields.map { |field| field.inspect }.join(" and ")}"
        end.join("; ")

        hint = @conflicts.keys.map do |key|
          "as_attribution(#{key.inspect} => :true_source_field) or " \
            "to_hash/from_hash(attribution: { #{key.inspect} => :field })"
        end.join("; ")

        "Representable :as conflict on #{@direction} run" \
          "#{@representer ? " for #{@representer}" : ""}: #{details}. " \
          "The protocol gave no priority, so the value is never decided by " \
          "which declaration is generated last. Declare the authoritative " \
          "source explicitly (#{hint}), mark the owning property with " \
          "`as_owner: true`, or request the diagnosis with " \
          "`conflict: :report`."
      end
    end

    # Backwards-friendly aliases.
    AsConflictError = Error
    ConflictError  = Error

    # Static, declaration-only view of a contract. Dynamic `:as` procs are not
    # evaluated here (that would run stage judgments ahead of the mapping);
    # their collisions are adjudicated inside the per-run {Session}.
    module Index
      def self.each_definition(definitions, &block)
        return unless definitions.respond_to?(:each)

        definitions.each(&block)
      end

      # Raw declared option, bypassing the runtime Option wrapping that
      # `Definition#[]` applies to dynamic keys such as `:as`. This never
      # evaluates a dynamic `:as` proc.
      def self.raw_option(definition, name)
        raw = definition.instance_variable_get(:@options)
        return raw[name] if raw.is_a?(::Hash) && raw.key?(name)

        definition[name]
      end

      def self.static_as(definition)
        as = raw_option(definition, :as)
        as.is_a?(::String) ? as : nil
      end

      # @return [Hash<String, Array<String>>] static external key -> internal
      #   field names that declare that key, in declaration order, only for
      #   keys claimed by more than one static `:as`/name.
      def self.static_conflicts(definitions)
        claimants = {}
        each_definition(definitions) do |definition|
          as = static_as(definition)
          next unless as

          claimants[as] ||= []
          claimants[as] << definition.name.to_s
        end
        claimants.select { |_key, fields| fields.size > 1 }
      end

      # Static ownership markers (`as_owner: true`) keyed by the static external
      # name they declare.
      def self.declaration_owners(definitions)
        owners = {}
        each_definition(definitions) do |definition|
          next unless raw_option(definition, :as_owner)

          as = static_as(definition)
          owners[as] = definition.name.to_s if as
        end
        owners
      end

      def self.declared_names(definitions)
        names = []
        each_definition(definitions) { |definition| names << definition.name.to_s }
        names
      end
    end

    # One adjudication session per mapping call.
    class Session
      Claim = Struct.new(:name, :key, :order, :owner, :suppressed,
                         keyword_init: true)

      def initialize(run_options = {}, definitions = nil, direction: :render,
                     representer: nil)
        @run_options  = run_options.is_a?(::Hash) ? run_options : {}
        @definitions  = definitions
        @direction    = direction.to_sym
        @representer  = representer

        @declared_names       = Index.declared_names(definitions)
        @static_conflicts     = Index.static_conflicts(definitions)
        @contract_owners      = Index.declaration_owners(definitions)
        @contract_attribution = contract_attribution_map
        @attribution          = build_run_attribution
        @bare_owner           = bare_owner_field

        @claims    = {}
        @conflicts = {}
        @order     = 0
        @sink      = @run_options[:as_report].is_a?(::Hash) ? @run_options[:as_report] : nil

        validate_attribution!
      end

      attr_reader :direction, :claims, :conflicts, :attribution,
                  :contract_attribution, :static_conflicts

      # Called by the shared pipeline immediately after the external name has
      # been assigned (`AssignAs`/`AssignName`). The `:as` proc and any `:if`
      # stage judgment have already run exactly once as part of the normal
      # pipeline; this method never re-evaluates them.
      #
      # @return [Boolean] true to continue the binding pipeline, false to stop
      #   it because an explicit attribution assigned the shared key to
      #   another internal field.
      def claim(binding, key, direction: @direction)
        key  = key.to_s
        name = binding.name.to_s
        @order += 1

        @contract_owners[key] ||= name if binding[:as_owner]

        owner = resolve_owner(key, name)
        claim = Claim.new(name: name, key: key, order: @order,
                          owner: owner == name, suppressed: false)
        (@claims[key] ||= []) << claim

        if owner && owner != name
          claim.suppressed = true
          write_sink
          return false
        end

        active = @claims[key].reject(&:suppressed)
        if active.size >= 2 && owner.nil?
          @conflicts[key] = active.map(&:name)
        end

        write_sink
        true
      end

      # For parse calls with statically known collisions, fail before any
      # binding reads the document or writes the object, so a confirmed conflict
      # never mutates the business object. Dynamic collisions are adjudicated
      # during the single pipeline pass via {#claim}/{#finish!}.
      def preflight_doc!(doc)
        return unless @direction == :parse && doc.respond_to?(:has_key?)

        @static_conflicts.each do |key, fields|
          next unless doc.has_key?(key)
          next if resolve_owner(key, nil)

          raise Error.new(
            {key => fields}, direction: :parse, representer: @representer,
            attribution: @attribution, resolutions: {},
            participants: static_participants(key, fields)
          )
        end
      end

      # Raises the aggregated diagnosis after every participating binding has
      # resolved its name in this single pass.
      def finish!
        write_sink
        return if @conflicts.empty?

        raise Error.new(
          @conflicts, direction: @direction, representer: @representer,
          attribution: @attribution, resolutions: resolutions,
          participants: participants
        )
      end

      # Participation ledger: every internal position that actually reached
      # name adjudication in this run (passed `:if`/nil/skip gates and
      # computed its `:as` name). It is never inferred from the last item
      # read back from the document.
      def participants
        @claims.each_with_object({}) do |(key, claims), output|
          output[key] = claims.map do |claim|
            {
              "name"       => claim.name,
              "selected"   => claim.owner && !claim.suppressed,
              "suppressed" => claim.suppressed,
              "order"      => claim.order
            }
          end
        end
      end

      def resolutions
        @claims.each_with_object({}) do |(key, _claims), output|
          owner = resolve_owner(key, nil)
          output[key] = owner if owner
        end
      end

      def snapshot
        {
          "participants" => participants,
          "resolutions"  => resolutions,
          "conflicts"     => @conflicts.dup
        }
      end

      private

      def resolve_owner(key, claimant_name)
        @attribution[key] ||
          @contract_attribution[key] ||
          @contract_owners[key] ||
          bare_owner_for(key, claimant_name)
      end

      def bare_owner_for(key, claimant_name)
        return nil unless @bare_owner

        return @bare_owner if claimant_name == @bare_owner

        contenders = @static_conflicts[key] || @claims[key]&.map(&:name)
        @bare_owner if contenders && contenders.include?(@bare_owner)
      end

      def build_run_attribution
        map = {}
        [:attribution, :as_attribution, :conflict_attribution, :owner, :conflict_owner].each do |name|
          value = @run_options[name]
          merge_attribution!(map, value) unless value.nil?
        end

        user_options = @run_options[:user_options]
        if user_options.is_a?(::Hash)
          [:attribution, :as_attribution, :conflict_attribution, :owner].each do |name|
            merge_attribution!(map, user_options[name]) unless user_options[name].nil?
          end
        end

        map
      end

      def merge_attribution!(map, value)
        case value
        when ::Hash
          Error.normalize_map(value).each { |key, field| map[key] = field }
        when ::String, ::Symbol
          # A single field name is interpreted after the contested keys are
          # known (see #bare_owner_for); remember it as a bare owner.
          @bare_owner = value.to_s
        end
      end

      def bare_owner_field
        @bare_owner
      end

      def contract_attribution_map
        config = @definitions
        return {} unless config.respond_to?(:as_attributions)

        Error.normalize_map(config.as_attributions || {})
      rescue StandardError
        {}
      end

      def validate_attribution!
        return if @declared_names.empty?

        targets = @attribution.values.compact + @contract_attribution.values.compact
        targets << @bare_owner if @bare_owner

        targets.each do |field|
          next if @declared_names.include?(field)

          raise ArgumentError,
                "Representable attribution names #{field.inspect}, but the contract declares " \
                  "internal fields #{@declared_names.map(&:inspect).join(", ")}."
        end
      end

      def static_participants(key, fields)
        fields.each_with_index.map do |name, index|
          {"name" => name, "selected" => false, "suppressed" => false, "order" => index + 1}
        end
      end

      def write_sink
        return unless @sink

        @sink["participants"] = participants
        @sink["resolutions"]  = resolutions
        @sink["conflicts"]    = @conflicts.dup unless @conflicts.empty?
      end
    end

    # Adjudication hook invoked from `AssignAs`/`AssignName` immediately after
    # the external name has been resolved. It only observes the already-computed
    # `options[:as]`, so it never re-evaluates a dynamic `:as` or stage `:if`.
    Adjudicate = ->(input, options) do
      session = options[:as_session]
      return input unless session

      session.claim(options[:binding], options[:as],
                    direction: options[:direction] || :render) ?
        input :
        Pipeline::Stop
    end

    module ClassMethods
      # Static conflict report for a representer class/module, e.g.
      # `R.as_conflicts #=> {"ref" => ["id", "origin"]}`.
      def as_conflicts
        Index.static_conflicts(definitions)
      end

      # Benchmark-shaped diagnosis without running a mapping:
      # `R.as_conflict_report #=> {"conflict" => {"ref" => ["id", "origin"]}}`.
      def as_conflict_report
        {"conflict" => as_conflicts}
      end
    end
  end

  AsConflictAdjudicate = AsConflict::Adjudicate

  # Top-level error constants for callers that rescue
  # `Representable::AsConflictError` / `Representable::ConflictError`.
  AsConflictError = AsConflict::Error
  ConflictError   = AsConflict::Error
end
