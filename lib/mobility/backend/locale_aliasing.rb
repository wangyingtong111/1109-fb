# frozen-string-literal: true
require "mobility/locale_aliases"

module Mobility
  module Backend
    module LocaleAliasing
      INTERNAL_EXACT_KEY = :__mobility_locale_alias_exact

      def read(locale, options = nil, **kwargs)
        options = __mobility_locale_alias_options(options, kwargs)
        exact = options.delete(INTERNAL_EXACT_KEY)
        map = exact ? nil : __mobility_locale_alias_map
        return super(locale, **options) unless map&.configured?

        entries = __mobility_locale_alias_entries(map, locale, options)
        exact_entry = entries.find { |tag, _| tag.to_s == locale.to_s }

        if exact_entry && !map.canonical?(locale)
          exact_entry[1]
        elsif entries.empty?
          super(map.canonical(locale), **options)
        else
          __mobility_locale_alias_resolve_read(map, locale, entries, options)
        end
      end

      def write(locale, value, options = nil, **kwargs)
        options = __mobility_locale_alias_options(options, kwargs)
        exact = options.delete(INTERNAL_EXACT_KEY)
        map = exact ? nil : __mobility_locale_alias_map
        return super(locale, value, **options) unless map&.configured?

        if options.delete(:merge)
          return merge_locales(locale, value, **options)
        end

        source_locale = options.delete(:source_locale) || options.delete(:locale_source) ||
          options.delete(:original_locale) || locale
        policy = __mobility_locale_alias_policy(map, options)
        canonical = map.canonical(locale)
        entries = __mobility_locale_alias_entries(map, canonical, options)
        exact_entry = entries.find { |tag, _| tag.to_s == locale.to_s }
        recorded_sources = __mobility_locale_alias_recorded_sources[canonical.to_s] || []
        recorded_source = recorded_sources.any? { |tag| tag.to_s == locale.to_s }

        if recorded_source
          target = exact_entry ? exact_entry[0] : canonical
          return super(target, value, **options)
        elsif exact_entry && recorded_sources.empty?
          return super(exact_entry[0], value, **options)
        end

        if entries.empty?
          target = policy == :defer ? locale : canonical
          result = super(target, value, **options)
          __mobility_locale_alias_record_source(canonical, locale, source_locale)
          __mobility_locale_alias_clear_conflicts(canonical, value)
          return result
        end

        values = entries.map(&:last)
        same_value = values.all? { |existing| existing == value }

        case policy
        when :raise
          raise __mobility_locale_alias_conflict(canonical, entries, locale, value, recorded_sources)
        when :defer
          __mobility_locale_alias_preserve_existing_source(
            entries, canonical, locale, recorded_sources, options
          )
          result = super(locale, value, **options)
          __mobility_locale_alias_record_source(canonical, locale, source_locale)
          __mobility_locale_alias_record_conflict(
            canonical, entries, locale, value, recorded_sources
          )
          result
        when :canonical
          __mobility_locale_alias_record_source(canonical, locale, source_locale)
          canonical_entry = entries.find { |tag, _| tag.to_s == canonical.to_s }
          canonical_entry ? canonical_entry.last : entries.first.last
        when :ignore
          __mobility_locale_alias_record_source(canonical, locale, source_locale)
          entries.first.last
        when :first
          __mobility_locale_alias_record_source(canonical, locale, source_locale)
          entries.sort_by { |tag, _| tag.to_s }.first.last
        when :incoming, :replace, :last
          __mobility_locale_alias_clear_sources(entries, canonical, options)
          result = super(canonical, value, **options)
          __mobility_locale_alias_record_source(canonical, locale, source_locale)
          __mobility_locale_alias_clear_conflicts(canonical)
          result
        when *LocaleAliases::COALESCE_POLICIES
          if same_value
            __mobility_locale_alias_record_source(canonical, locale, source_locale)
            __mobility_locale_alias_clear_conflicts(canonical, value)
            entries.first.last
          else
            raise __mobility_locale_alias_conflict(canonical, entries, locale, value, recorded_sources)
          end
        else
          raise __mobility_locale_alias_conflict(canonical, entries, locale, value, recorded_sources)
        end
      end

      # Return raw locale tags which currently contain a value in the same
      # alias group as +locale+. Historical records are never rewritten by this
      # method.
      def locale_sources(locale = Mobility.locale)
        map = __mobility_locale_alias_map
        return __mobility_locale_alias_raw_locales unless map&.configured?

        recorded = __mobility_locale_alias_recorded_sources[map.canonical(locale).to_s] || []
        raw = __mobility_locale_alias_entries(map, locale, {}).map(&:first)
        (recorded + raw).uniq { |tag| tag.to_s }
      end

      alias source_locales locale_sources
      alias locale_alias_sources locale_sources

      # Return a report of every distinct raw source for a locale.
      def locale_source_report(locale = Mobility.locale)
        map = __mobility_locale_alias_map
        unless map&.configured?
          return __mobility_locale_alias_raw_locales.each_with_object({}) do |tag, report|
            report[tag] = read(tag)
          end
        end

        entries = __mobility_locale_alias_entries(map, locale, {})
        canonical = map.canonical(locale)
        recorded = __mobility_locale_alias_recorded_sources[canonical.to_s] || []
        report = entries.each_with_object({}) do |(tag, value), result|
          if tag.to_s == canonical.to_s && recorded.any?
            recorded.each { |source| result[source] = value }
            result[tag] = value
          else
            result[tag] = value
          end
        end
        report
      end

      alias translation_sources locale_source_report

      # Read a value together with the raw locale tag which supplied it.
      # @return [Array(Object, String, Symbol)]
      def read_with_source(locale = Mobility.locale, options = nil, **kwargs)
        options = __mobility_locale_alias_options(options, kwargs)
        map = __mobility_locale_alias_map
        return [read(locale, **options), locale] unless map&.configured?

        entries = __mobility_locale_alias_entries(map, locale, options)
        exact_entry = entries.find { |tag, _| tag.to_s == locale.to_s }
        return exact_entry if exact_entry && !map.canonical?(locale)
        if entries.empty?
          return [read(map.canonical(locale), **options), map.canonical(locale)]
        end

        recorded = __mobility_locale_alias_recorded_sources[map.canonical(locale).to_s] || []
        value = __mobility_locale_alias_resolve_read(map, locale, entries, options)
        entry = entries.find { |_, source_value| source_value == value } || entries.first
        source = entry.first.to_s == map.canonical(locale).to_s && recorded.any? ?
          recorded.first :
          entry.first
        [value, source]
      end

      alias read_with_locale read_with_source
      alias read_with_original_locale read_with_source

      def locale_alias_conflicts
        @__mobility_locale_alias_conflicts ||= []
      end

      alias deferred_locale_conflicts locale_alias_conflicts

      def clear_locale_alias_conflicts
        @__mobility_locale_alias_conflicts = []
      end

      # Explicitly collapse all raw entries in an alias group into the
      # canonical locale. If +value+ is omitted, all entries must already have
      # the same value.
      def merge_locales(locale, value = nil, options = nil, **kwargs)
        options = __mobility_locale_alias_options(options, kwargs)
        value = options.delete(:value) if value.nil? && options.key?(:value)
        map = __mobility_locale_alias_map
        return __mobility_locale_alias_exact_write(locale, value, options) unless map&.configured?

        canonical = map.canonical(locale)
        entries = __mobility_locale_alias_entries(map, canonical, options)
        values = entries.map(&:last).uniq

        if value.nil?
          if values.size > 1
            policy = __mobility_locale_alias_policy(map, options)
            value = case policy
            when :canonical
              canonical_entry = entries.find { |tag, _| tag.to_s == canonical.to_s }
              canonical_entry ? canonical_entry.last : entries.first.last
            when :first
              entries.sort_by { |tag, _| tag.to_s }.first.last
            when :last
              entries.sort_by { |tag, _| tag.to_s }.last.last
            else
              raise __mobility_locale_alias_conflict(canonical, entries)
            end
          else
            value = values.first
          end
        end

        __mobility_locale_alias_clear_sources(entries, canonical, options)
        if entries.empty? && value.nil?
          __mobility_locale_alias_clear_conflicts(canonical)
          return nil
        end

        result = __mobility_locale_alias_exact_write(canonical, value, options)
        __mobility_locale_alias_recorded_sources[canonical.to_s] = map.tags_for(canonical)
        __mobility_locale_alias_clear_conflicts(canonical)
        result
      end

      alias merge_locale merge_locales
      alias merge_locales! merge_locales
      alias merge_locale! merge_locales

      private

      def __mobility_locale_alias_options(options, kwargs)
        return kwargs unless options
        unless options.is_a?(Hash)
          raise ArgumentError, "backend options must be a Hash"
        end
        options.merge(kwargs)
      end

      def __mobility_locale_alias_map
        backend_options = respond_to?(:options) ? self.class.options : {}
        configured = backend_options[:locale_aliases] || backend_options[:locale_alias]

        if configured && configured != true
          conflict = __mobility_locale_alias_option(backend_options, :locale_conflict)
          cache_key = [configured.hash, conflict]
          if @__mobility_locale_alias_local_map_key != cache_key
            @__mobility_locale_alias_local_map_key = cache_key
            @__mobility_locale_alias_local_map = LocaleAliases.build(
              configured,
              conflict: conflict
            )
          end
          @__mobility_locale_alias_local_map
        else
          @__mobility_locale_alias_local_map = nil
          @__mobility_locale_alias_local_map_key = nil
          Mobility.locale_alias_registry
        end
      end

      def __mobility_locale_alias_policy(map, options)
        local = __mobility_locale_alias_option(options, :locale_conflict)
        local ||= __mobility_locale_alias_option(
          respond_to?(:options) ? self.class.options : {},
          :locale_conflict
        )
        local || map.conflict_policy
      end

      def __mobility_locale_alias_option(options, key)
        return unless options
        keys = if key == :locale_conflict
          [:locale_conflict, :locale_conflicts, :on_locale_conflict,
           :locale_alias_conflict, :conflict, :conflicts, :on_conflict,
           :policy, :conflict_strategy, :locale_policy]
        else
          [key]
        end
        found = keys.map { |candidate| options[candidate] }.compact.first
        found = found.to_sym if found.is_a?(String)
        found
      end

      def __mobility_locale_alias_entries(map, locale, options)
        raw_tags = __mobility_locale_alias_raw_locales

        raw_tags.each_with_object([]) do |tag, entries|
          next unless map.equivalent?(tag, locale)
          value = read(tag, **options.merge(INTERNAL_EXACT_KEY => true))
          entries << [tag, value] unless Util.blank?(value)
        end
      end

      def __mobility_locale_alias_raw_locales
        [].tap { |locales| each_locale { |locale| locales << locale } }
      end

      def __mobility_locale_alias_resolve_read(map, locale, entries, options)
        values = entries.map(&:last)
        return values.first if values.all? { |value| value == values.first }

        policy = __mobility_locale_alias_policy(map, options)
        case policy
        when :raise
          raise __mobility_locale_alias_conflict(map.canonical(locale), entries)
        when :defer
          conflict = __mobility_locale_alias_conflict(map.canonical(locale), entries)
          __mobility_locale_alias_record_conflict(conflict)
          canonical = map.canonical(locale)
          canonical_entry = entries.find { |tag, _| tag.to_s == canonical.to_s }
          (canonical_entry || entries.sort_by { |tag, _| tag.to_s }.first).last
        when :canonical
          canonical = map.canonical(locale)
          canonical_entry = entries.find { |tag, _| tag.to_s == canonical.to_s }
          canonical_entry ? canonical_entry.last : nil
        when :first
          entries.sort_by { |tag, _| tag.to_s }.first.last
        when :last
          entries.sort_by { |tag, _| tag.to_s }.last.last
        when :ignore
          entries.first.last
        when :incoming, :replace
          entries.last.last
        else
          raise __mobility_locale_alias_conflict(map.canonical(locale), entries)
        end
      end

      def __mobility_locale_alias_conflict(canonical, entries, incoming_locale = nil,
                                           incoming_value = nil, recorded_sources = [])
        sources = {}
        entries.each do |tag, value|
          if tag.to_s == canonical.to_s && recorded_sources.any?
            recorded_sources.each { |source| sources[source] = value }
          else
            sources[tag] = value
          end
        end
        sources[incoming_locale] = incoming_value unless incoming_locale.nil?
        LocaleAliases::Conflict.new(canonical, sources)
      end

      def __mobility_locale_alias_record_source(canonical, *tags)
        sources = __mobility_locale_alias_recorded_sources
        list = (sources[canonical.to_s] ||= [])
        tags.compact.each do |tag|
          list << tag unless list.any? { |existing| existing.to_s == tag.to_s }
        end
        sources[canonical.to_s] = list
      end

      def __mobility_locale_alias_recorded_sources
        @__mobility_locale_alias_sources ||= {}
      end

      def __mobility_locale_alias_record_conflict(canonical_or_conflict, entries = nil,
                                                  locale = nil, value = nil, recorded_sources = [])
        conflict = canonical_or_conflict.is_a?(LocaleAliases::Conflict) ?
          canonical_or_conflict :
          __mobility_locale_alias_conflict(canonical_or_conflict, entries, locale, value, recorded_sources)
        unless locale_alias_conflicts.any? { |existing| existing.to_h == conflict.to_h }
          locale_alias_conflicts << conflict
        end
        conflict
      end

      def __mobility_locale_alias_clear_conflicts(canonical, value = nil)
        locale_alias_conflicts.reject! do |conflict|
          same_locale = conflict.canonical_locale.to_s == canonical.to_s
          same_locale && (value.nil? || conflict.values.all? { |existing| existing == value })
        end
      end

      def __mobility_locale_alias_clear_sources(entries, canonical, options)
        entries.each do |tag, _|
          next if tag.to_s == canonical.to_s
          __mobility_locale_alias_exact_write(tag, nil, options)
          translations = send(:translations) if respond_to?(:translations, true)
          if translations.is_a?(Hash)
            translations.delete(tag)
            translations.delete(tag.to_s)
          end
        end
      end

      def __mobility_locale_alias_preserve_existing_source(entries, canonical, locale,
                                                           recorded_sources, options)
        incoming_entry = entries.find { |tag, _| tag.to_s == locale.to_s }
        return unless incoming_entry

        source_tag = recorded_sources.find do |tag|
          tag.to_s != locale.to_s &&
            entries.none? { |existing_tag, _| existing_tag.to_s == tag.to_s }
        end
        return unless source_tag

        __mobility_locale_alias_exact_write(source_tag, incoming_entry.last, options)
      end

      def __mobility_locale_alias_exact_write(locale, value, options)
        write(locale, value, **options.merge(INTERNAL_EXACT_KEY => true))
      end
    end
  end
end
