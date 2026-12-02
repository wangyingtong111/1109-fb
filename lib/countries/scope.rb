# frozen_string_literal: true

require 'countries/missing_field_error'
require 'countries/scoped_country'
require 'countries/country_finder'

module ISO3166
  # An immutable, named view over the country directory that applies local
  # overrides without touching the global data used by {ISO3166::Country}.
  #
  # Every {#configure} call stores a new revision. Countries and lookups
  # resolved from a revision keep that revision's rule identity, so results
  # produced before an update remain re-checkable afterwards.
  class Scope
    attr_reader :name

    def initialize(name, overrides = {})
      @name = name
      @mutex = Mutex.new
      @revisions = []
      @snapshot_cache = []
      configure(overrides)
    end

    # Stores a new immutable revision of the override rules and returns it.
    #
    # @param overrides [Hash] alpha2 code => field overrides.
    # @return [Hash] the frozen revision descriptor.
    def configure(overrides = {})
      revision = build_revision(overrides)
      @mutex.synchronize do
        @revisions << revision
        @snapshot_cache << {}
      end
      revision
    end
    alias update configure

    # @return [Integer] the sequence number of the currently active revision.
    def revision
      current_revision[:revision]
    end

    # @return [String] the stable identity of the currently active rules.
    def rule_id
      current_revision[:rule_id]
    end

    # @return [Hash] the frozen override rules for the active revision.
    def overrides
      current_revision[:overrides]
    end

    # @return [Array<Hash>] every stored revision descriptor, oldest first.
    def revisions
      @mutex.synchronize { @revisions.dup }
    end

    # Resolves a country code (alpha2/alpha3) against the active revision.
    #
    # @return [ISO3166::ScopedCountry, nil]
    def [](query)
      country(query)
    end
    alias search []
    alias find_country []

    def country(query, at_revision: nil)
      revision_descriptor = revision_at(at_revision)
      alpha2 = resolve_alpha2(query, revision_descriptor)
      return nil unless alpha2

      build_country(alpha2, revision_descriptor)
    end

    # @return [Array<ISO3166::ScopedCountry>] every country in the active directory.
    def all
      revision_descriptor = current_revision
      codes_for(revision_descriptor).map { |alpha2| build_country(alpha2, revision_descriptor) }
    end

    def codes
      codes_for(current_revision)
    end

    # Attribute-based reverse lookup scoped to this directory.
    #
    # @return [Array<ISO3166::ScopedCountry>]
    def find_all_by(attribute, value)
      finder = CountryFinder.new(self, current_revision)
      finder.find_all_by(attribute, value)
    end
    alias find_by find_all_by

    # Dynamic finders mirroring {ISO3166::Country}:
    # +find_country_by_<attribute>+ returns the first match (or nil), while
    # +find_all_countries_by_<attribute>+ returns every match.
    FIND_BY_REGEX = /^find_(all_countries_by|country_by)_(.+)/

    def method_missing(method_name, *arguments)
      matches = method_name.to_s.match(FIND_BY_REGEX)
      return super unless matches

      results = find_all_by(matches[2], arguments.first)
      matches[1] == 'all_countries_by' ? results : results.first
    end

    def respond_to_missing?(method_name, include_private = false)
      method_name.to_s.match?(FIND_BY_REGEX) || super
    end

    # Reverse lookup by any known alias (unofficial names, translated names,
    # official names) within the active directory.
    #
    # @return [Array<ISO3166::ScopedCountry>]
    def find_by_alias(name)
      find_all_by(:any_name, name)
    end

    # Reverse lookup by subdivision code or subdivision name.
    #
    # @return [Array<ISO3166::ScopedCountry>]
    def find_by_subdivision(subdivision)
      finder = CountryFinder.new(self, current_revision)
      finder.find_by_subdivision(subdivision)
    end

    # @param alpha2 [String]
    # @return [Hash{String => ISO3166::Subdivision}] the subdivisions seen by the given revision.
    def subdivisions_for(alpha2, revision_number = nil)
      revision_descriptor = revision_at(revision_number)
      override = revision_descriptor[:overrides][alpha2]
      if override && override[:fields].key?('subdivisions')
        # A scoped subdivision set replaces the inherited one, matching the
        # whole-document semantics of ISO3166::Data.register.
        ISO3166::Data.create_subdivisions(stringify_keys(deep_dup(override[:fields]['subdivisions'])))
      else
        ISO3166::Data.subdivisions(alpha2)
      end
    end

    # Builds the effective, frozen country snapshot for a revision.
    #
    # @return [Hash, nil]
    def snapshot_for(alpha2, revision_descriptor)
      cache_index = revision_descriptor[:revision] - 1
      @mutex.synchronize do
        @snapshot_cache[cache_index][alpha2] ||= build_snapshot(alpha2, revision_descriptor)
      end
    end

    private

    def current_revision
      @mutex.synchronize { @revisions.last }
    end

    def revision_at(revision_number)
      return current_revision if revision_number.nil?

      descriptor = @mutex.synchronize { @revisions.find { |entry| entry[:revision] == revision_number } }
      raise ArgumentError, "unknown revision #{revision_number} for scope '#{name}'" unless descriptor

      descriptor
    end

    def codes_for(revision_descriptor)
      (ISO3166::Data.codes + revision_descriptor[:overrides].keys).uniq.sort
    end

    def resolve_alpha2(query, revision_descriptor)
      code = normalize_code(query)
      return code if revision_descriptor[:overrides].key?(code) || ISO3166::Data.codes.include?(code)

      codes_for(revision_descriptor).each do |alpha2|
        data = snapshot_for(alpha2, revision_descriptor)
        return alpha2 if data && data['alpha3'] == code
      end
      nil
    end

    def normalize_code(query)
      code = query.to_s
      code.match?(/[a-z]/) ? code.upcase : code
    end

    def build_country(alpha2, revision_descriptor)
      data = snapshot_for(alpha2, revision_descriptor)
      return nil unless data

      override = revision_descriptor[:overrides][alpha2] || {}
      ScopedCountry.new(
        data,
        scope: self,
        revision: revision_descriptor[:revision],
        rule_id: revision_descriptor[:rule_id],
        overridden_fields: override[:overridden_fields] || [],
        withdrawn_fields: override[:withdrawn_fields] || []
      )
    end

    def build_snapshot(alpha2, revision_descriptor)
      base = ISO3166::Data.new(alpha2).call
      override = revision_descriptor[:overrides][alpha2]
      return deep_dup(base).tap { |data| deep_freeze(data) } unless override

      merge_override(base, override[:fields])
    end

    # Applies overrides on top of a defensive copy of the base directory.
    # Explicit nil values mark withdrawn fields and are never back-filled.
    def merge_override(base, override_fields)
      data = deep_dup(base || {})
      override_fields.each do |field, value|
        if value.nil?
          data[field] = ScopedCountry::WITHDRAWN
        elsif value.is_a?(Hash) && data[field].is_a?(Hash)
          data[field] = data[field].merge(deep_dup(value))
        else
          data[field] = deep_dup(value)
        end
      end
      refresh_translated_names(data)
      deep_freeze(data)
      data
    end

    def refresh_translated_names(data)
      return unless data['translations'].is_a?(Hash)

      data['translated_names'] = data['translations'].values.compact.freeze
    end

    def build_revision(overrides)
      normalized = normalize_overrides(merged_overrides(overrides))
      revision_number = @mutex.synchronize { @revisions.size + 1 }
      {
        revision: revision_number,
        rule_id: "#{name}##{revision_number}",
        overrides: normalized
      }.freeze
    end

    # New rules build on the active revision so an update changes the affected
    # fields without erasing overrides that were already in force.
    def merged_overrides(overrides)
      previous = current_revision&.dig(:overrides) || {}
      previous.each_with_object({}) do |(alpha2, entry), merged|
        merged[alpha2] = deep_dup(entry[:fields])
      end.tap do |merged|
        overrides.each do |alpha2, fields|
          code = normalize_code(alpha2)
          merged[code] = (merged[code] || {}).merge(deep_dup(fields))
        end
      end
    end

    def normalize_overrides(overrides)
      overrides.each_with_object({}) do |(alpha2, fields), store|
        code = normalize_code(alpha2)
        normalized_fields = {}
        withdrawn = []
        overridden = []
        fields.each do |field, value|
          key = field.to_s
          overridden << key
          withdrawn << key if value.nil?
          normalized_fields[key] = deep_dup(value)
        end
        store[code] = {
          fields: normalized_fields,
          overridden_fields: overridden,
          withdrawn_fields: withdrawn
        }.freeze
      end.freeze
    end

    def deep_dup(value)
      case value
      when Hash
        value.each_with_object({}) { |(key, val), copy| copy[key] = deep_dup(val) }
      when Array
        value.map { |entry| deep_dup(entry) }
      when Translations
        value.dup
      else
        value
      end
    end

    def deep_freeze(value)
      case value
      when Hash
        value.each_value { |entry| deep_freeze(entry) }
        value.freeze
      when Array
        value.each { |entry| deep_freeze(entry) }
        value.freeze
      else
        value.freeze
      end
    end

    def stringify_keys(value)
      case value
      when Hash
        value.each_with_object({}) { |(key, val), copy| copy[key.to_s] = stringify_keys(val) }
      when Array
        value.map { |entry| stringify_keys(entry) }
      else
        value
      end
    end
  end
end
