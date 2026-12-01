# frozen_string_literal: true

module Mobility
  class Error < StandardError; end unless const_defined?(:Error, false)

=begin

Explicit locale aliases used when reading and writing translations.

Mobility never assumes that two locale tags are equivalent just because they
look similar (for example, +fr-CA+ and +fr_CA+). An application must declare
the equivalence explicitly:

  Mobility.locale_aliases = { "fr-CA" => ["fr_CA"] }

The key (or first locale in an array entry) is the canonical locale for new
writes. Records which already contain an alias are left untouched; the alias is
only used as a fallback when the canonical value is read.

=end
  module LocaleAliases
    RESERVED_KEYS = [
      :aliases, :alias, :conflict, :conflicts, :on_conflict, :policy,
      :locale_conflict, :locale_conflicts, :on_locale_conflict,
      :locale_alias_conflict, :canonical, :canonical_locale,
      :canonical_locales
    ].freeze

    CONFLICT_POLICIES = [
      :raise, :defer, :coalesce, :canonical, :ignore, :incoming, :replace,
      :first, :last
    ].freeze

    COALESCE_POLICIES = [
      :coalesce, :equivalent, :merge, :same_value, :allow_equal,
      :keep_sources, :deduplicate
    ].freeze

    POLICY_ALIASES = {
      defer_conflict: :defer,
      prefer_canonical: :canonical,
      keep_canonical: :canonical,
      prefer_incoming: :incoming,
      prefer_first: :first,
      keep_first: :first,
      prefer_last: :last,
      keep_last: :last
    }.freeze

    class Conflict < Mobility::Error
      attr_reader :locale, :canonical_locale, :sources

      def initialize(locale, sources)
        @locale = locale
        @canonical_locale = locale
        @sources = sources.dup.freeze
        details = @sources.map { |tag, value| "#{tag.inspect}=#{value.inspect}" }.join(", ")
        super("Conflicting translations for locale #{locale.inspect}: #{details}")
      end

      def locales
        sources.keys
      end

      def values
        sources.values
      end

      alias source_values values
      alias raw_locales locales
      alias original_locales locales
      alias source_locales locales

      def source_tags
        locales.map(&:to_s)
      end

      alias raw_source_tags source_tags

      def to_h
        {
          locale: locale,
          canonical_locale: canonical_locale,
          sources: sources,
          locales: locales,
          values: values
        }
      end
    end

    class Map
      Group = Struct.new(:canonical, :tags, keyword_init: true)

      attr_reader :config, :conflict_policy

      def initialize(config = nil, conflict: nil)
        @config = config
        @groups_by_tag = {}
        @groups = []
        default_conflict = Mobility.respond_to?(:locale_alias_conflict) ?
          Mobility.locale_alias_conflict :
          :raise
        @conflict_policy = normalize_conflict_policy(
          conflict || extract_conflict(config) || default_conflict
        )
        parse(config)
      end

      def configured?
        !@groups.empty?
      end

      def empty?
        !configured?
      end

      def canonical(locale)
        group = group_for(locale)
        group ? group.canonical : locale
      end

      alias canonical_locale canonical
      alias resolve_locale canonical
      alias normalize_locale canonical
      alias normalize canonical

      def canonical?(locale)
        configured? && canonical(locale).to_s == locale.to_s
      end

      def declared?(locale)
        configured? && !group_for(locale).nil?
      end

      alias aliased? declared?

      def tags_for(locale)
        group = group_for(locale)
        group ? group.tags.dup : [locale]
      end

      alias locales_for tags_for
      alias sources_for tags_for
      alias aliases_for tags_for

      def equivalent?(one, other)
        return true if one.to_s == other.to_s
        group = group_for(one)
        !!(group && group_for(other).equal?(group))
      end

      private

      def parse(config)
        case config
        when nil, false, true
          nil
        when Hash
          parse_hash(config)
        when Array
          parse_array(config)
        when String, Symbol
          add_group(config, [], canonical: config)
        else
          raise ArgumentError, "locale aliases must be a Hash, Array, String, Symbol or nil"
        end
      end

      def parse_hash(config)
        if (aliases = config[:aliases] || config[:alias])
          parse(aliases)
          return
        end

        config.each do |key, value|
          next if RESERVED_KEYS.include?(key)

          case value
          when Array
            add_group(key, value, canonical: explicit_canonical(config) || key)
          when Hash
            aliases = value[:aliases] || value[:alias] || value[:locales] || []
            aliases = [aliases] unless aliases.is_a?(Array)
            canonical = value[:canonical] || value[:canonical_locale] ||
              explicit_canonical(config) || key
            add_group(key, aliases, canonical: canonical)
          when nil, false
            add_group(key, [], canonical: explicit_canonical(config) || key)
          else
            canonical = explicit_canonical(config) || canonical_from_pair(key, value)
            aliases = canonical.to_s == key.to_s ? [value] : [key, value]
            add_group(canonical, aliases, canonical: canonical)
          end
        end
      end

      def parse_array(config)
        if config.all? { |entry| [String, Symbol].include?(entry.class) }
          add_group(config.first, config.drop(1), canonical: config.first) unless config.empty?
          return
        end

        config.each do |entry|
          case entry
          when Array
            entries = entry.compact
            add_group(entries.first, entries.drop(1), canonical: entries.first) unless entries.empty?
          when Hash
            parse_hash(entry)
          when String, Symbol
            add_group(entry, [], canonical: entry)
          else
            raise ArgumentError, "invalid locale alias entry: #{entry.inspect}"
          end
        end
      end

      def add_group(tag, aliases, canonical:)
        canonical = canonical.to_sym if String === canonical
        aliases = Array(aliases).compact
        aliases = aliases.map { |locale| String === locale ? locale.to_sym : locale }

        tags = [canonical, tag] + aliases
        tags.each do |tag|
          validate_tag!(tag)
          if (existing = @groups_by_tag[tag.to_s]) && !existing.canonical.to_s.eql?(canonical.to_s)
            raise ArgumentError,
              "locale #{tag.inspect} is already declared in the alias group for #{existing.canonical.inspect}"
          end
        end

        group = @groups_by_tag[canonical.to_s]
        unless group
          group = Group.new(canonical: canonical, tags: [])
          @groups_by_tag[canonical.to_s] = group
          @groups << group
        end

        tags.each do |tag|
          @groups_by_tag[tag.to_s] ||= group
          group.tags << tag unless group.tags.any? { |existing| existing.to_s == tag.to_s }
        end
      end

      def group_for(locale)
        configured? && @groups_by_tag[locale.to_s]
      end

      def explicit_canonical(config)
        config[:canonical] || config[:canonical_locale] ||
          Array(config[:canonical_locales]).first
      end

      def canonical_from_pair(key, value)
        key_s = key.to_s
        value_s = value.to_s
        if key_s.include?("-") && !value_s.include?("-")
          key
        elsif value_s.include?("-") && !key_s.include?("-")
          value
        else
          value
        end
      end

      def extract_conflict(config)
        return unless config.is_a?(Hash)
        direct = config[:conflict] || config[:conflicts] || config[:on_conflict] ||
          config[:policy] || config[:locale_conflict] ||
          config[:locale_conflicts] || config[:on_locale_conflict] ||
          config[:locale_alias_conflict]
        return direct if direct

        config.each_value do |value|
          next unless value.is_a?(Hash)
          nested = value[:conflict] || value[:on_conflict] ||
            value[:policy] || value[:locale_conflict]
          return nested if nested
        end
        nil
      end

      def validate_tag!(tag)
        unless [String, Symbol].include?(tag.class) && !tag.to_s.strip.empty?
          raise ArgumentError, "locale aliases must contain non-empty Strings or Symbols"
        end
      end

      def normalize_conflict_policy(policy)
        return :raise if policy.nil?
        return :raise if policy == true
        return :defer if policy == false
        policy = policy.to_sym if policy.is_a?(String)
        policy = POLICY_ALIASES.fetch(policy, policy)
        return policy if CONFLICT_POLICIES.include?(policy) || COALESCE_POLICIES.include?(policy)
        raise ArgumentError, "unknown locale conflict policy: #{policy.inspect}"
      end
    end

    class << self
      def build(config = nil, conflict: nil)
        Map.new(config, conflict: conflict)
      end

      def validate!(config = nil, conflict: nil)
        build(config, conflict: conflict)
        true
      end
    end
  end

  LocaleConflict = LocaleAliases::Conflict
  LocaleAliasConflict = LocaleAliases::Conflict
end
