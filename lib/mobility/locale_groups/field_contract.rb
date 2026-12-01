# frozen_string_literal: true

module Mobility
  module LocaleGroups
    # Describes how a single field participates in a language group.
    #
    # A field contract owns the decision about whether a value counts as
    # "complete". This keeps the meaning of an empty value (for example an
    # empty abstract) with the field's contract rather than hard-coding it into
    # the selection logic.
    #
    # @example A required field with default presence semantics
    #   FieldContract.new(:title, required: true)
    #
    # @example A required field whose own contract treats "" as complete
    #   FieldContract.new(:abstract, required: true,
    #                     complete: ->(value) { !value.nil? })
    #
    # @example An optional field that may fall back independently of the group
    #   FieldContract.new(:footer, optional_policy: :independent)
    class FieldContract
      # Optional fields use one of two policies:
      #
      # - +:selected_locale+: the value may only come from the locale chosen
      #   for the whole group (no independent fallback).
      # - +:independent+: the value may fall back on its own through the
      #   locale preference order if the selected locale has no value.
      OPTIONAL_POLICIES = %i[selected_locale independent].freeze

      # @return [Symbol] field/attribute name
      attr_reader :name

      # @param [Symbol, String] name field name
      # @param [Boolean] required whether the field must be complete for a
      #   locale candidate to be eligible
      # @param [Symbol] optional_policy policy used when the field is optional
      # @param [#call, nil] complete optional predicate deciding whether a
      #   fetched value counts as complete; defaults to presence semantics
      def initialize(name, required: false,
                     optional_policy: :selected_locale,
                     complete: nil)
        @name = name.to_sym
        @required = required
        unless OPTIONAL_POLICIES.include?(optional_policy)
          raise ArgumentError,
                "invalid optional_policy #{optional_policy.inspect}, " \
                "expected one of #{OPTIONAL_POLICIES.map(&:inspect).join(', ')}"
        end
        @optional_policy = optional_policy
        @complete_predicate = complete
      end

      # @return [Boolean]
      def required?
        @required
      end

      # @return [Boolean]
      def optional?
        !required?
      end

      # @return [Symbol]
      def optional_policy
        @optional_policy
      end

      # @return [#call, nil] predicate used to judge value completeness
      def completeness_predicate
        @complete_predicate
      end

      # Whether a fetched value satisfies this field's completeness contract.
      #
      # The default contract uses {Mobility::Util.present?}, so an empty
      # string is not complete. A custom predicate lets a field contract decide
      # for itself whether an empty value counts.
      #
      # @param [Object] value
      # @return [Boolean]
      def complete?(value)
        if @complete_predicate
          !!@complete_predicate.call(value)
        else
          Util.present?(value)
        end
      end

      # @return [Hash]
      def to_h
        {
          name: name,
          required: required?,
          optional_policy: optional_policy
        }
      end
    end
  end
end
