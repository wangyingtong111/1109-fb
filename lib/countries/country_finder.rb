# frozen_string_literal: true

require 'unaccent'

module ISO3166
  # Performs reverse lookups against a single {Scope} revision. Every returned
  # {ScopedCountry} keeps the provenance of the configuration it came from.
  class CountryFinder
    ANY_NAME_ATTRIBUTES = %w[iso_long_name iso_short_name unofficial_names translated_names].freeze
    SEARCH_TERM_FILTER_REGEX = /\(|\)|\[\]|,/

    def initialize(scope, revision_descriptor)
      @scope = scope
      @revision_descriptor = revision_descriptor
    end

    def find_all_by(attribute, value)
      attributes = attribute.to_s == 'any_name' ? ANY_NAME_ATTRIBUTES : [attribute.to_s]
      lookup_value = parse_value(value)

      scope_codes.filter_map do |alpha2|
        country = build_country(alpha2)
        next unless country

        country if attributes.any? { |attr| matches?(country, attr, lookup_value) }
      end
    end

    def find_by_subdivision(subdivision)
      needle = subdivision.to_s
      normalized_needle = needle.match?(/[a-z]/) ? needle.upcase : needle

      scope_codes.filter_map do |alpha2|
        country = build_country(alpha2)
        next unless country

        country if subdivision_match?(country, needle, normalized_needle)
      end
    end

    private

    def scope_codes
      @scope.send(:codes_for, @revision_descriptor)
    end

    def build_country(alpha2)
      @scope.send(:build_country, alpha2, @revision_descriptor)
    end

    def matches?(country, attribute, lookup_value)
      raw = country.data[attribute]
      values = raw.is_a?(Array) ? raw : [raw]
      values.compact.any? { |value| value != ScopedCountry::WITHDRAWN && lookup_value === parse_value(value) }
    end

    def subdivision_match?(country, needle, normalized_needle)
      country.subdivisions.any? do |code, subdivision|
        code == normalized_needle || subdivision.code == normalized_needle ||
          subdivision.name == needle ||
          subdivision.translations.values.include?(needle)
      end
    end

    def parse_value(value)
      value = value.gsub(SEARCH_TERM_FILTER_REGEX, '') if value.respond_to?(:gsub)
      Unaccent.unaccent(value.to_s).downcase
    end
  end
end
