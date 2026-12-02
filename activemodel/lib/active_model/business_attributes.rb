# frozen_string_literal: true

require "active_support/core_ext/object/deep_dup"

module ActiveModel
  # Active \Model \Business \Attributes
  # ====================================
  #
  # Provides an explicit, transactional entry point for assigning a payload
  # that may address the same attribute through more than one name.
  #
  # During a rename, an {#alias_attribute}[rdoc-ref:ActiveModel::AttributeMethods::ClassMethods#alias_attribute]
  # lets old clients keep writing the legacy name while new clients write the
  # canonical one. Ordinary writers still work independently, but a single
  # payload may carry both names. +assign_business_attributes+ groups those
  # names, compares the values through the attribute's own type, and only
  # invokes the real setter once it is sure the patch is not self-contradictory.
  #
  # The assignment is atomic: when any group conflicts (or any setter rejects
  # its value), no change survives and the record, including its Dirty
  # tracking, is left untouched.
  #
  # ```
  # class Campaign
  #   include ActiveModel::Attributes
  #   include ActiveModel::BusinessAttributes
  #
  #   attribute :allowance, :integer
  #   alias_attribute :limit, :allowance
  # end
  #
  # campaign = Campaign.new
  # campaign.assign_business_attributes(allowance: "7", limit: "7")
  # campaign.allowance # => 7
  # campaign.business_attribute_assignment # => { "allowance" => { source: "allowance", value: 7 } }
  # ```
  module BusinessAttributes
    extend ActiveSupport::Concern

    # Raised when a payload provides conflicting values for names that resolve
    # to the same attribute.
    class ConflictingAttributes < StandardError
      def initialize(conflicts)
        @conflicts = conflicts

        descriptions = conflicts.map do |conflict|
          sources = conflict[:sources].map do |source|
            "#{source[:name].inspect} (#{source[:value].inspect})"
          end.join(" and ")
          record_prefix = conflict[:record] ? "#{conflict[:record].class} " : ""
          "#{record_prefix}#{sources} both map to #{conflict[:attribute].inspect}"
        end

        super("Conflicting business attributes: #{descriptions.join("; ")}")
      end

      # Every conflict detected while building the assignment. Each entry
      # carries the affected +:record+, the canonical +:attribute+ the names
      # resolve to, and the original +:sources+ (name and raw value).
      attr_reader :conflicts

      # The record involved when the exception was raised for a single record.
      def record
        records = conflicts.map { |conflict| conflict[:record] }.uniq
        records.first if records.length == 1
      end
    end

    # Like ActiveModel::AttributeAssignment#assign_attributes, but treats names
    # that resolve to the same attribute as one group.
    #
    # Values are cast with the attribute's type before comparison, so
    # +allowance: "7"+ and +limit: 7+ are equivalent when +allowance+ is an
    # integer. Equivalent values trigger the setter exactly once. Conflicting
    # values raise ActiveModel::BusinessAttributes::ConflictingAttributes and
    # leave the record unchanged.
    def assign_business_attributes(new_attributes)
      Assignment.new(self).apply(new_attributes)
      self
    end

    # A frozen hash of the assignments applied by the most recent successful
    # call, keyed by the canonical attribute name. Each entry records the
    # original payload name that was adopted together with the normalized
    # value, so the accepted source can be reviewed after the record is saved.
    #
    # ```
    # campaign.assign_business_attributes(limit: "7")
    # campaign.business_attribute_assignment
    # # => { "allowance" => { source: "limit", value: 7 } }
    # ```
    def business_attribute_assignment
      @business_attribute_assignment ||= {}.freeze
    end

    # Removes the record of the last business assignment. Persistence layers
    # can call this alongside their own post-save bookkeeping.
    def clear_business_attribute_assignment
      @business_attribute_assignment = nil
    end

    # Coordinates business assignments across several records so that two
    # payload paths reaching the same object and canonical attribute are only
    # applied once, while distinct objects are still validated independently.
    #
    # Identity follows the objects themselves: adding the same instance twice
    # merges into one assignment, whereas two different instances are tracked
    # separately even when their current values happen to be equal.
    class Batch
      def initialize
        @staged = {}
      end

      # Stages +attributes+ for +record+. Reusing the same record returns its
      # existing assignment, so repeated paths merge rather than overwrite.
      def add(record, attributes)
        @staged.fetch(record.object_id) do
          @staged[record.object_id] = { record: record, assignment: Assignment.new(record) }
        end.fetch(:assignment).tap { |assignment| assignment.stage(attributes) }
      end

      # Validates and applies every staged assignment. Raises
      # ConflictingAttributes containing every conflict in the batch, so a
      # failure in one row does not discard the validation results collected
      # for the others. Nothing is written when any conflict exists.
      def apply!
        conflicts = @staged.values.flat_map do |entry|
          entry[:assignment].conflicts
        end
        raise ConflictingAttributes.new(conflicts) unless conflicts.empty?

        @staged.each_value do |entry|
          entry[:assignment].commit!
        end
      end

      def records
        @staged.values.map { |entry| entry[:record] }
      end
    end

    # Groups, compares, and guards the writes for a single record.
    class Assignment # :nodoc:
      attr_reader :conflicts

      def initialize(record)
        @record = record
        @groups = {}
        @conflicts = []
        @applied = false
      end

      # Resolves and validates a payload without touching the record.
      def stage(attributes)
        unless attributes.respond_to?(:each_pair)
          raise ArgumentError, "When assigning attributes, you must pass a hash as an argument, #{attributes.class} passed."
        end

        attributes = @record.send(:sanitize_for_mass_assignment, attributes) if @record.respond_to?(:sanitize_for_mass_assignment, true)

        attributes.each_pair do |name, value|
          canonical = resolve_attribute_name(name)
          group = (@groups[canonical] ||= Group.new(canonical))
          group.add(name.to_s, value, cast(canonical, value))
        end

        refresh_conflicts
        self
      end

      # Stages and immediately commits a payload.
      def apply(attributes)
        stage(attributes)
        commit!
      end

      # Invokes each setter at most once. Called only after every group is
      # known to be consistent.
      def commit!
        return self if @applied

        raise ConflictingAttributes.new(@conflicts) unless @conflicts.empty?

        snapshot = snapshot_record

        begin
          adopted = {}
          @groups.each do |canonical, group|
            next unless group.changed?(@record)

            setter = :"#{canonical}="
            begin
              @record.public_send(setter, group.normalized_value)
            rescue NoMethodError
              raise if @record.respond_to?(setter)

              if @record.respond_to?(:attribute_writer_missing)
                @record.public_send(:attribute_writer_missing, canonical, group.normalized_value)
              else
                raise
              end
            end
            adopted[canonical] = { source: group.adopted_name, value: group.normalized_value }.freeze
          end
        rescue
          restore_record(snapshot)
          raise
        end

        @record.instance_variable_set(:@business_attribute_assignment, adopted.freeze)
        @applied = true
        self
      end

      private
        # Resolves through the record's own class, so a subclass that gives an
        # alias another meaning is never overridden by a parent-class mapping.
        def resolve_attribute_name(name)
          string_name = name.to_s
          aliases = @record.class.attribute_aliases if @record.class.respond_to?(:attribute_aliases)
          aliases&.key?(string_name) ? aliases[string_name].to_s : string_name
        end

        # Casts with the target attribute's type, matching the contract the
        # real setter would apply; models without typed attributes compare the
        # raw values.
        def cast(canonical, value)
          return value unless @record.class.respond_to?(:type_for_attribute)

          type = @record.class.type_for_attribute(canonical)
          type ? type.cast(value) : value
        end

        def refresh_conflicts
          @conflicts = @groups.each_value.filter_map do |group|
            next if group.consistent?

            group.conflict.merge(record: @record)
          end
        end

        # Captures the whole instance state so a setter failing halfway
        # through the batch rolls earlier writes back. The typed attribute set
        # is duplicated; ordinary ivars are shared, matching writers that
        # replace rather than mutate their values.
        def snapshot_record
          @record.instance_variables.index_with do |variable|
            value = @record.instance_variable_get(variable)
            variable == :@attributes ? value.deep_dup : value
          end
        end

        def restore_record(snapshot)
          snapshot.each do |variable, value|
            @record.instance_variable_set(variable, variable == :@attributes ? value.deep_dup : value)
          end
        end

      # Collects every payload entry that resolves to one canonical attribute.
      class Group # :nodoc:
        attr_reader :canonical, :sources

        def initialize(canonical)
          @canonical = canonical
          @sources = []
        end

        def add(name, raw_value, normalized_value)
          @sources << { name: name, value: raw_value, normalized: normalized_value }
        end

        def consistent?
          first = @sources.first[:normalized]
          @sources.all? { |source| values_equal?(first, source[:normalized]) }
        end

        def conflict
          {
            attribute: @canonical,
            sources: @sources.map { |source| { name: source[:name], value: source[:value] } },
          }
        end

        def normalized_value
          @sources.first[:normalized]
        end

        def adopted_name
          @sources.first[:name]
        end

        # Only writes when the normalized value differs from the record's
        # current value, so re-assigning the same value stays a no-op.
        def changed?(record)
          current = record.public_send(@canonical) if record.respond_to?(@canonical)
          !values_equal?(current, normalized_value)
        end

        private
          # Symmetric comparison keeps custom `==` implementations honest.
          def values_equal?(left, right)
            left == right || right == left
          end
      end

      private_constant :Group
    end

    private_constant :Assignment
  end
end
