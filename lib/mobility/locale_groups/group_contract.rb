# frozen_string_literal: true

module Mobility
  module LocaleGroups
    # Describes a related group of fields that must be read as a single
    # language unit.
    #
    # Required fields decide which locale candidates are eligible: a locale is
    # only eligible when every required field is complete in that same locale.
    # Optional fields never affect eligibility and instead follow their own
    # {FieldContract#optional_policy}.
    #
    # The set of required fields can be resolved at read time from the record
    # type, by passing a proc as +required:. This lets one contract serve
    # several record types whose required fields differ.
    #
    # @example Static required fields
    #   GroupContract.new(:approval,
    #     field_options: {
    #       title: { required: true },
    #       abstract: { required: true },
    #       footer: { optional_policy: :independent }
    #     },
    #     locale_preference: %i[fr en])
    #
    # @example Required fields derived from the record type at read time
    #   GroupContract.new(:page, required: ->(record) { record.type == :legal ?
    #                              %i[title body] : %i[title] }, ...)
    class GroupContract
      # @return [Symbol] logical name of the group
      attr_reader :name

      # @param [Symbol, String] name logical group name
      # @param [Array<Symbol>, Proc, nil] required required field names, or a
      #   proc receiving the record that returns the names
      # @param [Hash{Symbol => Hash}] field_options per-field options merged
      #   into the built {FieldContract}
      # @param [Array<Symbol>] locale_preference ordered locales to try
      # @param [Array<FieldContract>] fields explicit field contracts
      def initialize(name, required: nil, field_options: {},
                     locale_preference: [], fields: nil)
        @name = name.to_sym
        @static_required = nil
        @required_resolver = nil
        @explicit_fields = fields
        @field_options = symbolize_keys(field_options)
        @locale_preference = Array(locale_preference).map(&:to_sym)

        if required.is_a?(Proc)
          @required_resolver = required
        elsif required
          @static_required = Array(required).map(&:to_sym)
        elsif !fields
          # Required fields may be declared inline through field options.
          @static_required = @field_options.select { |_, opts| opts[:required] }
                                          .keys.map(&:to_sym)
        end
      end

      # Ordered locales to consider for the group.
      #
      # @param [Object] record record being read
      # @return [Array<Symbol>]
      def locale_preference(record = nil)
        if @locale_preference.empty? && record.respond_to?(:locale_preference)
          Array(record.locale_preference).map(&:to_sym)
        else
          @locale_preference
        end
      end

      # Required field names for a given record, resolving any record-type
      # dependent proc at read time.
      #
      # @param [Object] record
      # @return [Array<Symbol>]
      def required_fields(record = nil)
        names =
          if @required_resolver
            Array(@required_resolver.call(record)).map(&:to_sym)
          elsif @static_required
            @static_required
          else
            []
          end
        order = declaration_order
        names.sort_by { |field_name| order.index(field_name) || Float::INFINITY }
      end

      # Field contracts in declaration order, building them lazily from the
      # static field options and the resolved required field names.
      #
      # @param [Object] record record used to resolve required fields
      # @return [Array<FieldContract>]
      def field_contracts(record = nil)
        return @explicit_fields if @explicit_fields

        required = required_fields(record)
        names = (required + @field_options.keys).uniq
        names.map do |field_name|
          options = @field_options[field_name] || {}
          FieldContract.new(field_name, **options.except(:required),
                            required: required.include?(field_name))
        end
      end

      # @param [Symbol, String] field_name
      # @param [Object] record
      # @return [FieldContract]
      def field_contract(field_name, record = nil)
        field_contracts(record).find { |contract| contract.name == field_name.to_sym } ||
          raise(KeyError, "no field contract for #{field_name.inspect} in group #{name.inspect}")
      end

      # Stable identity used to separate cache entries for structurally
      # different contracts that share a group name. A custom completeness
      # predicate is identified by its object, so swapping predicates changes
      # the fingerprint.
      #
      # @param [Object] record
      # @return [Array]
      def fingerprint(record = nil)
        field_contracts(record).map do |contract|
          [
            contract.name,
            contract.required?,
            contract.optional_policy,
            contract.completeness_predicate
          ]
        end
      end

      private

      # Declaration order across explicit contracts and static field options.
      def declaration_order
        if @explicit_fields
          @explicit_fields.map(&:name)
        else
          @field_options.keys.map(&:to_sym)
        end
      end

      def symbolize_keys(hash)
        hash.each_with_object({}) do |(field, options), result|
          result[field.to_sym] = (options || {}).transform_keys(&:to_sym)
        end
      end
    end
  end
end
