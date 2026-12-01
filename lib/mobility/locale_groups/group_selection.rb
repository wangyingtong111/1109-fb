# frozen_string_literal: true

module Mobility
  module LocaleGroups
    # Outcome of selecting a whole language group from one snapshot.
    #
    # Independent of any particular view (editor vs. official), this object
    # carries everything needed to render or audit the decision:
    #
    # - which locale was adopted (or why none was)
    # - the data version the decision was computed from
    # - every candidate tried, with the first field that caused a skip
    # - each resolved field with its value and source locale
    #
    # @!attribute group
    #   @return [Symbol] group name
    # @!attribute selected_locale
    #   @return [Symbol, nil] adopted locale, nil when no candidate was eligible
    # @!attribute version
    #   @return [Object] data version the snapshot was pinned to
    # @!attribute candidates
    #   @return [Array<Candidate>] all considered locales in preference order
    # @!attribute fields
    #   @return [Hash{Symbol => FieldValue}] resolved fields by name
    class GroupSelection
      attr_reader :group, :selected_locale, :version, :candidates, :fields

      def initialize(group:, selected_locale:, version:, candidates:, fields:, cache_hit: false)
        @group = group.to_sym
        @selected_locale = selected_locale&.to_sym
        @version = version
        @candidates = candidates
        @fields = fields
        @cache_hit = cache_hit
      end

      # @return [Boolean] whether a locale with all required fields was found
      def issuable?
        !selected_locale.nil?
      end

      # @return [Boolean] whether the result came from the version-aware cache
      def cache_hit?
        @cache_hit
      end

      # Required fields missing across every candidate, grouped by locale.
      # Only meaningful when the group is not issuable.
      #
      # @return [Hash{Symbol => Array<Symbol>}]
      def missing_by_locale
        candidates.each_with_object({}) do |candidate, result|
          result[candidate.locale] = candidate.missing unless candidate.complete?
        end
      end

      # Flat list of required fields missing on every tried locale.
      #
      # @return [Array<Symbol>]
      def missing_fields
        return [] if issuable?
        candidates.flat_map(&:missing).uniq
      end

      # @return [Hash]
      def to_h
        {
          group: group,
          selected_locale: selected_locale,
          issuable: issuable?,
          version: version,
          cache_hit: cache_hit?,
          candidates: candidates.map(&:to_h),
          missing_by_locale: missing_by_locale,
          fields: fields.transform_values(&:to_h)
        }
      end
    end
  end
end
