# frozen_string_literal: true

# Translation source tracking explains *where* a translation actually came
# from. This is useful when, for example, customer support needs to understand
# why a confirmation prompt rendered with a generic fallback string instead of
# an expected localized copy.
#
# The feature is opt-in and never changes the behavior of ordinary calls to
# +I18n.t+. Pass +:with_source => true+ to receive a
# +I18n::Backend::Translation::Result+ that pairs the fully interpolated
# translation with an +I18n::Backend::Translation::Source+ describing:
#
# * +entry_locale+  - the locale the lookup originally started from
# * +jumps+         - the chain of symbol links followed while resolving
# * +locale+        - the locale that ultimately provided the text
# * +default?+      - whether a literal +:default+ value was used because no
#                     translation candidate existed
#
# To enable it, include the module into your backend:
#
#   I18n::Backend::Simple.include(I18n::Backend::Source)
#
# Then:
#
#   result = I18n.t(:confirm, :locale => :"fr-CA", :with_source => true)
#   result.translation # => "Are you sure?"
#   result.source.locale     # => :en
#   result.source.jumps      # => [:"..."]
#
module I18n
  module Backend
    module Translation
      # Describes the provenance of a single resolved translation.
      class Source
        attr_reader :entry_locale, :jumps, :locale, :default

        def initialize(entry_locale:, locale:, jumps: [], default: false)
          @entry_locale = entry_locale
          @locale = locale
          @jumps = jumps
          @default = default
          freeze
        end

        def default?
          @default
        end

        def to_h
          {
            :entry_locale => entry_locale,
            :jumps => jumps,
            :locale => locale,
            :default => default?
          }
        end

        def ==(other)
          other.is_a?(self.class) && other.to_h == to_h
        end
        alias_method :eql?, :==

        def hash
          to_h.hash
        end
      end

      # Pairs the resolved translation with its Source. The object is frozen so
      # it is safe to share across cache stores.
      class Result
        attr_reader :translation, :source

        def initialize(translation, source)
          @translation = translation
          @source = source
          freeze
        end

        def to_a
          [translation, source]
        end

        def ==(other)
          other.is_a?(self.class) &&
            other.translation == translation &&
            other.source == source
        end
        alias_method :eql?, :==
      end

      # Mutable accumulator threaded through the recursive +translate+ calls of
      # a single top-level lookup. It is never exposed to callers.
      class Collector
        attr_reader :entry_locale, :jumps

        def initialize(entry_locale)
          @entry_locale = entry_locale
          @jumps = []
          @default = false
          # Backend +translate+ resolutions nest because symbol links restart a
          # full lookup. Each depth records the locale that concretely served
          # it. The deepest depth that ever produced a value is the
          # authoritative provider: an outer chain's on_fallback can fire after
          # a deeper symbol-link resolution already determined the source, so
          # shallower notifications must never overwrite the deeper one.
          @depth = 0
          @providers = {}
          @max_resolved_depth = -1
        end

        def add_jump(symbol)
          @jumps << symbol unless @jumps.last == symbol
        end

        def enter(_locale)
          @depth += 1
        end

        def leave
          @depth -= 1
        end

        # The Fallbacks backend reports the actual provider of the resolution
        # currently in progress.
        def resolve_at(locale)
          return if @depth < @max_resolved_depth

          @providers[@depth] = locale
          @max_resolved_depth = @depth
        end

        # A direct (non-fallback) hit at the current resolution depth.
        def serve_direct(locale)
          return if @depth < @max_resolved_depth

          @providers[@depth] ||= locale
          @max_resolved_depth = @depth
        end

        def locale
          @providers[@max_resolved_depth] || entry_locale
        end

        def mark_default!
          @default = true
        end

        def default?
          @default
        end

        def to_source
          Source.new(
            :entry_locale => entry_locale,
            :jumps => jumps.dup,
            :locale => locale,
            :default => default?
          )
        end
      end
    end

    module Source
      COLLECTOR_KEY = :translation_source_collector

      def translate(locale, key, options = EMPTY_HASH)
        collector = options[COLLECTOR_KEY]

        if options[:with_source] && collector.nil?
          collector = Translation::Collector.new(locale)
          options = options.merge(COLLECTOR_KEY => collector)
          collector.enter(locale)
          result = begin
            super(locale, key, options)
          ensure
            collector.leave
          end
          collector.serve_direct(locale) unless result.nil?
          return result if result.is_a?(Translation::Result)

          Translation::Result.new(result, collector.to_source)
        elsif collector
          # Nested calls (symbol links restart a full lookup through
          # I18n.translate) carry the same collector. Track them as a separate
          # resolution depth so their real provider wins over the locale
          # recorded by the enclosing fallback chain.
          collector.enter(locale)
          begin
            nested = super
            collector.serve_direct(locale) unless nested.nil?
            nested
          ensure
            collector.leave
          end
        else
          super
        end
      end

      protected

        # Records symbol links (entries whose stored value is itself a Symbol
        # pointing at another key) while the Base backend resolves them.
        def resolve_entry(locale, object, subject, options = EMPTY_HASH)
          collector = options[COLLECTOR_KEY]
          collector&.add_jump(subject) if subject.is_a?(Symbol)
          super
        end

        # Marks a literal default (String/Proc/Hash/... returned from the
        # +:default+ option) so the resulting Source can report +default?+.
        def default(locale, object, subject, options = EMPTY_HASH)
          collector = options[COLLECTOR_KEY]
          collector&.mark_default! if !subject.is_a?(Symbol) && !subject.is_a?(Array)
          super
        end
    end

    # When Fallbacks is present, record the locale in the chain that actually
    # served the translation. Defined with a guarded +super+ so it works
    # regardless of whether Source is included before or after Fallbacks.
    module Fallbacks
      def on_fallback(original_locale, fallback_locale, key, options)
        collector = options[I18n::Backend::Source::COLLECTOR_KEY]
        collector&.resolve_at(fallback_locale)
        defined?(super) ? super : nil
      end
    end
  end
end
