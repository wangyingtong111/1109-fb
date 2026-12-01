# frozen_string_literal: true

module Mobility
  module LocaleGroups
    # A resolved field value together with exactly where it came from.
    #
    # @!attribute field
    #   @return [Symbol] field name
    # @!attribute value
    #   @return [Object] resolved value (nil when no source had a value)
    # @!attribute source_locale
    #   @return [Symbol, nil] locale the value was actually read from
    # @!attribute required
    #   @return [Boolean] whether the field is required in this group
    # @!attribute policy
    #   @return [Symbol] optional policy that applied (:selected_locale or
    #     :independent); nil for required fields
    class FieldValue
      attr_reader :field, :value, :source_locale, :required, :policy

      def initialize(field:, value:, source_locale:, required:, policy: nil)
        @field = field.to_sym
        @value = value
        @source_locale = source_locale&.to_sym
        @required = required
        @policy = policy
      end

      def required?
        @required
      end

      # @return [Hash]
      def to_h
        {
          field: field,
          value: value,
          source_locale: source_locale,
          required: required,
          policy: policy
        }
      end
    end

    # Trace of one locale candidate considered during group selection.
    #
    # @!attribute locale
    #   @return [Symbol] candidate locale
    # @!attribute complete
    #   @return [Boolean] whether every required field was complete
    # @!attribute missing
    #   @return [Array<Symbol>] required fields that were not complete
    # @!attribute field_values
    #   @return [Hash{Symbol => Object}] raw values read for required fields
    # @!attribute skipped_at
    #   @return [Symbol, nil] name of the first field that failed completeness
    class Candidate
      attr_reader :locale, :complete, :missing, :field_values, :skipped_at

      def initialize(locale:, complete:, missing:, field_values:, skipped_at: nil)
        @locale = locale.to_sym
        @complete = complete
        @missing = missing.map(&:to_sym)
        @field_values = field_values
        @skipped_at = skipped_at&.to_sym
      end

      def complete?
        @complete
      end

      def to_h
        {
          locale: locale,
          complete: complete,
          missing: missing,
          skipped_at: skipped_at,
          field_values: field_values
        }
      end
    end
  end
end
