# frozen_string_literal: true

require 'i18n/backend/base'

module I18n
  module Backend
    # A simple backend that reads translations from YAML files and stores them in
    # an in-memory hash. Relies on the Base backend.
    #
    # The implementation is provided by a Implementation module allowing to easily
    # extend Simple backend's behavior by including modules. E.g.:
    #
    #     module I18n::Backend::Pluralization
    #       def pluralize(*args)
    #         # extended pluralization logic
    #         super
    #       end
    #     end
    #     
    #     I18n::Backend::Simple.include(I18n::Backend::Pluralization)
    class Simple
      module Implementation
        include Base
        
        # Mutex to ensure that concurrent translations loading will be thread-safe
        MUTEX = Mutex.new

        def initialized?
          @initialized ||= false
        end

        # Stores translations for the given locale in memory.
        # This uses a deep merge for the translations hash, so existing
        # translations will be overwritten by new ones only at the deepest
        # level of the hash.
        def store_translations(locale, data, options = EMPTY_HASH)
          store_translations_to(store_target, locale, data, options)
        end

        # Loads a whole set of translation files and atomically swaps the
        # resulting translations in, replacing whatever was stored before.
        #
        # Files are loaded and deep merged in the order given, so data from
        # later files (e.g. a service supplement package) overrides data
        # from earlier files (e.g. a base package) at the deepest level of
        # the hash, just like repeated calls to #store_translations.
        #
        # The current translations keep being served while the new set is
        # being loaded. If any file fails to load (e.g. invalid syntax),
        # the error is raised and the previous translations are left
        # untouched, so no locale disappears because of a broken file.
        def load_translations_atomic(*filenames)
          filenames = I18n.load_path if filenames.empty?
          staged = Concurrent::Hash.new
          begin
            @staged_translations = staged
            filenames.flatten.each do |filename|
              load_file(filename) do |locale, data, keys_symbolized|
                store_translations(locale, data, skip_symbolize_keys: keys_symbolized)
              end
            end
          ensure
            @staged_translations = nil
          end
          MUTEX.synchronize do
            @translations = staged
            @initialized = true
          end
          staged
        end

        # Get available locales from the translations hash
        def available_locales
          init_translations unless initialized?
          translations.inject([]) do |locales, (locale, data)|
            locales << locale unless data.size <= 1 && (data.empty? || data.has_key?(:i18n))
            locales
          end
        end

        # Clean up translations hash and set initialized to false on reload!
        def reload!
          @initialized = false
          @translations = nil
          super
        end

        def eager_load!
          init_translations unless initialized?
          super
        end

        def translations(do_init: false)
          # To avoid returning empty translations,
          # call `init_translations`
          init_translations if do_init && !initialized?

          @translations ||= Concurrent::Hash.new do |h, k|
            MUTEX.synchronize do
              h[k] = Concurrent::Hash.new
            end
          end
        end

      protected

        # The translations hash that #store_translations writes to. While
        # #load_translations_atomic is staging a new set of files this is
        # the staged hash, so that readers keep seeing the current
        # translations until the new set is swapped in.
        def store_target
          @staged_translations || translations
        end

        # Stores translations for the given locale into the given
        # translations hash. See #store_translations.
        def store_translations_to(target, locale, data, options = EMPTY_HASH)
          if I18n.enforce_available_locales &&
            I18n.available_locales_initialized? &&
            !I18n.locale_available?(locale)
            return data
          end
          locale = locale.to_sym
          target[locale] ||= Concurrent::Hash.new
          data = Utils.deep_symbolize_keys(data) unless options.fetch(:skip_symbolize_keys, false)
          MUTEX.synchronize { Utils.deep_merge!(target[locale], data) }
        end

        def init_translations
          load_translations
          @initialized = true
        end

        # Looks up a translation from the translations hash. Returns nil if
        # either key is nil, or locale, scope or key do not exist as a key in the
        # nested translations hash. Splits keys or scopes containing dots
        # into multiple keys, i.e. <tt>currency.format</tt> is regarded the same as
        # <tt>%w(currency format)</tt>.
        def lookup(locale, key, scope = [], options = EMPTY_HASH)
          init_translations unless initialized?
          keys = I18n.normalize_keys(locale, key, scope, options[:separator])

          keys.inject(translations) do |result, _key|
            return nil unless result.is_a?(Hash)
            unless result.has_key?(_key)
              _key = _key.to_s.to_sym
              return nil unless result.has_key?(_key)
            end
            result = result[_key]
            result = resolve_entry(locale, _key, result, Utils.except(options.merge(:scope => nil), :count)) if result.is_a?(Symbol)
            result
          end
        end
      end

      include Implementation
    end
  end
end
