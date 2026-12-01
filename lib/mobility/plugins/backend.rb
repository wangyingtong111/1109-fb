# frozen-string-literal: true
module Mobility
  module Plugins
=begin

Plugin for setting up a backend for a set of model attributes. All backend
plugins must depend on this.

Defines:
- instance method +mobility_backends+ which returns a hash whose keys are
  attribute names and values a backend for each attribute.
- class method +mobility_backend_class+ which takes an attribute name and
  returns the backend class for that name.

=end
    module Backend
      extend Plugin

      requires :attributes, include: :before

      # Backend class
      # @return [Class] Backend class
      attr_reader :backend_class

      # Backend
      # @return [Symbol,Class,Class] Name of backend, or backend class
      attr_reader :backend

      # Backend options
      # @return [Hash] Options for backend
      attr_reader :backend_options

      def initialize(*args, **original_options)
        super

        include InstanceMethods
      end

      # Setup backend class, include modules into model class, include/extend
      # shared modules and setup model with backend setup block (see
      # {Mobility::Backend::Setup#setup_model}).
      def included(klass)
        super

        klass.extend ClassMethods

        if backend
          @backend_class = backend.build_subclass(klass, **backend_options)

          backend_class.setup_model(klass, names)

          names = @names
          backend_class = @backend_class

          klass.class_eval do
            names.each { |name| mobility_backend_classes[name.to_sym] = backend_class }
          end

          backend_class
        end
      end

      # Include backend name in inspect string.
      # @return [String]
      def inspect
        "#<Translations (#{backend}) @names=#{names.join(", ")}>"
      end

      def load_backend(backend)
        Backends.load_backend(backend)
      rescue Backends::LoadError => e
        raise e, "could not find a #{backend} backend. Did you forget to include an ORM plugin like active_record or sequel?"
      end

      private

      # Override to extract backend options from options hash.
      def initialize_options(original_options)
        super

        case options[:backend]
        when String, Symbol, Class
          @backend, @backend_options = options[:backend], options.dup
        when Array
          @backend, @backend_options = options[:backend]
          @backend_options = @backend_options.merge(options)
        when NilClass
          @backend = @backend_options = nil
        else
          raise ArgumentError, "backend must be either a backend name, a backend class, or a two-element array"
        end

        @backend = load_backend(backend)
      end

      # Override default validation to exclude backend options, which may be
      # mixed in with plugin options.
      def validate_options(options)
        return super unless backend
        super(options.slice(*(options.keys - backend.valid_keys)))

        # Validate that the default backend from config has valid keys, or if
        # it is overridden by an array input that the array has valid keys.
        if options[:backend].is_a?(Array)
          name, backend_options = options[:backend]
          extra_keys = backend_options.keys - backend.valid_keys
          raise InvalidOptionKey, "These are not valid #{name} backend keys: #{extra_keys.join(', ')}." unless extra_keys.empty?
        end
      end

      # Override default argument-handling in DSL to store kwargs passed along
      # with plugin name.
      def self.configure_default(defaults, key, backend = nil, backend_options = {})
        defaults[key] = [backend, backend_options] if backend
      end

      class MobilityBackends < Hash
        def initialize(model)
          @model = model
          super()
        end

        def [](name)
          return fetch(name) if has_key?(name)
          return self[name.to_sym] if String === name
          self[name] = @model.class.mobility_backend_class(name).new(@model, name.to_s)
        end

        def marshal_dump
          @model
        end

        def marshal_load(model)
          @model = model
        end
      end

      module InstanceMethods
        # Return a new backend for an attribute name.
        # @return [Hash] Hash of attribute names and backend instances
        # @api private
        def mobility_backends
          @mobility_backends ||= MobilityBackends.new(self)
        end

        # Explicitly merge all raw locales in an alias group into the
        # canonical locale for a translated attribute.
        def merge_locales(attribute, locale = Mobility.locale, value = nil, **options)
          mobility_backends[attribute.to_sym].merge_locales(locale, value, **options)
        end

        alias merge_locale merge_locales
        alias merge_locales! merge_locales
        alias merge_locale! merge_locales

        # Return the raw locale tags backing a translated attribute's alias
        # group, without changing any stored records.
        def locale_sources(attribute, locale = Mobility.locale)
          mobility_backends[attribute.to_sym].locale_sources(locale)
        end

        alias source_locales locale_sources

        def locale_source_report(attribute, locale = Mobility.locale)
          mobility_backends[attribute.to_sym].locale_source_report(locale)
        end

        alias translation_sources locale_source_report

        def read_with_source(attribute, locale = Mobility.locale, **options)
          mobility_backends[attribute.to_sym].read_with_source(locale, **options)
        end

        alias read_with_locale read_with_source

        def locale_alias_conflicts(attribute = nil)
          if attribute
            mobility_backends[attribute.to_sym].locale_alias_conflicts
          else
            mobility_backends.each_value.flat_map(&:locale_alias_conflicts)
          end
        end

        alias deferred_locale_conflicts locale_alias_conflicts

        def clear_locale_alias_conflicts(attribute = nil)
          if attribute
            mobility_backends[attribute.to_sym].clear_locale_alias_conflicts
          else
            mobility_backends.each_value(&:clear_locale_alias_conflicts)
          end
        end

        def initialize_dup(other)
          @mobility_backends = nil
          super
        end
      end

      module ClassMethods
        # Return backend class for a given attribute name.
        # @param [Symbol,String] Name of attribute
        # @return [Class] Backend class
        def mobility_backend_class(name)
          mobility_backend_classes.fetch(name.to_sym)
        rescue KeyError
          raise KeyError, "No backend for: #{name}"
        end

        protected

        def mobility_backend_classes
          if @mobility_backend_classes
            @mobility_backend_classes
          else
            @mobility_backend_classes = {}
            parent_class = self.superclass
            while parent_class&.respond_to?(:mobility_backend_classes, true)
              # ensure backend classes are not modified after being inherited
              parent_class_classes = parent_class.mobility_backend_classes.freeze
              @mobility_backend_classes.merge!(parent_class_classes)
              parent_class = parent_class.superclass
            end
            @mobility_backend_classes
          end
        end
      end

      class InvalidOptionKey < Error; end
    end

    register_plugin(:backend, Backend)
  end
end
