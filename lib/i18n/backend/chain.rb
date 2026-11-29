# frozen_string_literal: true

module I18n
  module Backend
    # Backend that chains multiple other backends and checks each of them when
    # a translation needs to be looked up. This is useful when you want to use
    # standard translations with a Simple backend but store custom application
    # translations in a database or other backends.
    #
    # To use the Chain backend instantiate it and set it to the I18n module.
    # You can add chained backends through the initializer or backends
    # accessor:
    #
    #   # preserves the existing Simple backend set to I18n.backend
    #   I18n.backend = I18n::Backend::Chain.new(I18n::Backend::ActiveRecord.new, I18n.backend)
    #
    # The implementation assumes that all backends added to the Chain implement
    # a lookup method with the same API as Simple backend does.
    #
    # Fallback translations using the :default option are only used by the last backend of a chain.
    #
    # By default a scalar value in an earlier backend does not seal deeper keys
    # in later backends:
    #
    #   first.store_translations(:en, queue: { detail: 'waiting' })
    #   second.store_translations(:en, queue: { detail: { title: 'base detail' } })
    #   chain = I18n::Backend::Chain.new(first, second)
    #   chain.translate(:en, :'queue.detail.title') # => 'base detail'
    #
    # If a scalar should consistently seal the same path in all later
    # backends, enable shadowing for the chain or for a single lookup:
    #
    #   chain = I18n::Backend::Chain.new(first, second, shadowing: true)
    #   chain.translate(:en, :'queue.detail.title') # => missing (shadowed)
    #
    #   I18n.t(:'queue.detail.title', shadowing: true) # => missing (shadowed)
    #
    # Shadowing only affects keys below a non-hash value. Sibling keys are
    # still collected from later backends, so +queue.title+ remains readable
    # in the example above. A non-nil scalar, including +false+, seals the
    # path; +nil+ keeps its legacy missing-value semantics.
    class Chain
      module Implementation
        include Base

        SHADOW_OPTION_KEYS = %i[
          shadowing shadow seal strict inherit override mode policy conflict
          consistent scalar_shadowing
        ].freeze

        SHADOW_POLICIES = %i[
          shadow shadowing seal sealed strict replace override consistent
        ].freeze

        INHERIT_POLICIES = %i[
          inherit inherited fallback legacy merge open
        ].freeze

        attr_accessor :backends

        def initialize(*backends, **options)
          options = backends.pop.merge(options) if backends.last.is_a?(Hash)
          self.shadowing = shadowing_option(options, false)
          self.backends = backends
        end

        def shadowing?
          !!@shadowing
        end
        alias :shadowing :shadowing?
        alias :shadow? :shadowing?
        alias :sealed? :shadowing?
        alias :strict? :shadowing?
        alias :shadow :shadowing?
        alias :seal :shadowing?
        alias :strict :shadowing?

        def shadowing=(value)
          @shadowing = normalize_shadow_policy(value)
        end
        alias :shadow= :shadowing=
        alias :seal= :shadowing=
        alias :strict= :shadowing=

        def inherit?
          !shadowing?
        end

        def inherit=(value)
          self.shadowing = !value
        end

        def initialized?
          backends.all? do |backend|
            backend.instance_eval do
              return false unless initialized?
            end
          end
          true
        end

        def reload!
          backends.each { |backend| backend.reload! }
        end

        def eager_load!
          backends.each { |backend| backend.eager_load! }
        end

        def store_translations(locale, data, options = EMPTY_HASH)
          backends.first.store_translations(locale, data, options)
        end

        def available_locales
          backends.map { |backend| backend.available_locales }.flatten.uniq
        end

        def translate(locale, key, default_options = EMPTY_HASH)
          shadowing = shadowing_for(default_options)
          source_options = Utils.except(default_options, *shadow_option_keys(default_options))
          options = Utils.except(source_options, :default)
          namespace = nil

          backends.each do |backend|
            backend_options = backend.equal?(backends.last) ? source_options : options
            caught = true
            translation = catch(:exception) do
              value = backend.translate(locale, key, backend_options)
              caught = false
              value
            end
            translation = nil if caught

            if namespace
              namespace = _deep_merge(translation, namespace) if translation.is_a?(Hash)
              next
            end

            if namespace_lookup?(translation, backend_options)
              namespace = _deep_merge(translation, {})
            elsif !translation.nil? || (backend_options.key?(:default) && backend_options[:default].nil?)
              return translation
            elsif shadowing && (shadowed_by = shadowed_lookup(backend, locale, key, backend_options))
              return default_or_shadow(locale, key, source_options, shadowed_by)
            end
          end

          return namespace if namespace
          throw(:exception, I18n::MissingTranslation.new(locale, key, source_options))
        end

        def exists?(locale, key, options = EMPTY_HASH)
          shadowing = shadowing_for(options)
          options = Utils.except(options, *shadow_option_keys(options))

          backends.each do |backend|
            return true if backend.exists?(locale, key, options)
            return false if shadowing && shadowed_lookup(backend, locale, key, options)
          end

          false
        end

        # Returns the normalized path of the earlier value that seals the
        # requested key, or nil when the key is not shadowed.
        def shadowed_by(locale, key, scope = [], options = EMPTY_HASH)
          return nil unless shadowing_for(options)

          options = Utils.except(options, *shadow_option_keys(options))
          options = options.merge(:scope => scope)
          backends.each do |backend|
            return nil if backend.exists?(locale, key, options)
            shadowed_by = shadowed_lookup(backend, locale, key, options)
            return shadowed_by if shadowed_by
          end

          nil
        end

        def shadowed?(locale, key, scope = [], options = EMPTY_HASH)
          !shadowed_by(locale, key, scope, options).nil?
        end

        def localize(locale, object, format = :default, options = EMPTY_HASH)
          backends.each do |backend|
            catch(:exception) do
              result = backend.localize(locale, object, format, options) and return result
            end
          end
          throw(:exception, I18n::MissingTranslation.new(locale, format, options))
        end

        protected
          def init_translations
            backends.each do |backend|
              backend.send(:init_translations)
            end
          end

          def translations
            backends.reverse.each_with_object({}) do |backend, memo|
              partial_translations = backend.instance_eval do
                init_translations unless initialized?
                translations
              end
              Utils.deep_merge!(memo, partial_translations) { |_, a, b| b.nil? ? a : b }
            end
          end

          def namespace_lookup?(result, options)
            result.is_a?(Hash) && !options.has_key?(:count)
          end

        private
          def shadowing_option(options, default, keys = shadow_option_keys(options))
            keys.each do |key|
              return !options[key] if key == :inherit
              return normalize_shadow_policy(options[key])
            end
            default
          end

          def shadowing_for(options)
            return shadowing? unless options

            shadowing_option(options, shadowing?)
          end

          def shadow_option_keys(options)
            SHADOW_OPTION_KEYS.select do |key|
              options.key?(key) && shadow_option?(key, options[key])
            end
          end

          def shadow_option?(key, value)
            return false unless SHADOW_OPTION_KEYS.include?(key)
            return value == true || value == false if key == :inherit
            return true if value.nil? || value == true || value == false

            return false unless value.is_a?(Symbol) || value.is_a?(String)

            policy = value.to_sym
            SHADOW_POLICIES.include?(policy) || INHERIT_POLICIES.include?(policy)
          end

          def normalize_shadow_policy(value)
            case value
            when true
              true
            when false, nil
              false
            when Symbol, String
              policy = value.to_sym
              return true if SHADOW_POLICIES.include?(policy)
              return false if INHERIT_POLICIES.include?(policy)
              false
            else
              !!value
            end
          end

          def shadowed_lookup(backend, locale, key, options)
            return nil if key.nil?
            return nil unless backend.respond_to?(:shadowed_by)

            backend.shadowed_by(locale, key, options[:scope], options)
          end

          def default_or_shadow(locale, key, options, shadowed_by)
            if options.key?(:default)
              entry = default(locale, key, options[:default], Utils.except(options, :default))
              return entry unless entry.nil?
              return nil if options[:default].nil?
            end

            throw(:exception, I18n::MissingTranslation.new(
              locale, key, options.merge(:reason => :shadowed, :shadowed_by => shadowed_by)
            ))
          end

          # This is approximately what gets used in ActiveSupport.
          # However since we are not guaranteed to run in an ActiveSupport context
          # it is wise to have our own copy. We underscore it
          # to not pollute the namespace of the including class.
          def _deep_merge(hash, other_hash)
            copy = hash.dup
            other_hash.each_pair do |k,v|
              value_from_other = hash[k]
              if value_from_other.is_a?(Hash) && v.is_a?(Hash)
                copy[k] = _deep_merge(value_from_other, v)
              elsif !v.nil?
                copy[k] = v
              end
            end
            copy
          end
      end

      include Implementation
    end
  end
end
