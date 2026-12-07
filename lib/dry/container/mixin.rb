# frozen_string_literal: true

require "concurrent/hash"

module Dry
  class Container
    # @api public
    class Config
      DEFAULT_NAMESPACE_SEPARATOR = "."
      DEFAULT_RESOLVER = Resolver.new
      DEFAULT_REGISTRY = Registry.new

      # @api public
      attr_accessor :namespace_separator

      # @api public
      attr_accessor :resolver

      # @api public
      attr_accessor :registry

      # @api private
      def initialize(
        namespace_separator: DEFAULT_NAMESPACE_SEPARATOR,
        resolver: DEFAULT_RESOLVER,
        registry: DEFAULT_REGISTRY
      )
        @namespace_separator = namespace_separator
        @resolver = resolver
        @registry = registry
      end
    end

    # @api public
    module Configuration
      # Use dry/configurable if it's available
      begin
        require "dry/configurable"

        # @api private
        def self.extended(klass)
          super
          klass.class_eval do
            extend Dry::Configurable

            setting :namespace_separator, default: Config::DEFAULT_NAMESPACE_SEPARATOR
            setting :resolver, default: Config::DEFAULT_RESOLVER
            setting :registry, default: Config::DEFAULT_REGISTRY
          end
        end
      rescue LoadError
        # @api private
        def config
          @config ||= Config.new
        end
      end

      # @api private
      def configure
        yield config
      end
    end

    PREFIX_NAMESPACE = lambda do |namespace, key, config|
      [namespace, key].join(config.namespace_separator)
    end

    EMPTY_HASH = {}.freeze

    # Mixin to expose Inversion of Control (IoC) container behaviour
    #
    # @example
    #
    #   class MyClass
    #     extend Dry::Container::Mixin
    #   end
    #
    #   MyClass.register(:item, 'item')
    #   MyClass.resolve(:item)
    #   => 'item'
    #
    #   class MyObject
    #     include Dry::Container::Mixin
    #   end
    #
    #   container = MyObject.new
    #   container.register(:item, 'item')
    #   container.resolve(:item)
    #   => 'item'
    #
    # @api public
    #
    # rubocop:disable Metrics/ModuleLength
    module Mixin
      # Optional human-readable label for this container. Used to attribute
      # merge conflicts to their originating plugin/source.
      #
      # @return [String, nil]
      #
      # @api public
      attr_accessor :container_name

      # @private
      def self.extended(base)
        hooks_mod = ::Module.new do
          def inherited(subclass)
            subclass.instance_variable_set(:@_container, @_container.dup)
            if instance_variable_defined?(:@_declarations)
              subclass.instance_variable_set(:@_declarations, @_declarations.dup)
            end
            super
          end
        end

        base.class_eval do
          extend Configuration
          extend hooks_mod

          @_container = ::Concurrent::Hash.new
        end
      end

      # @private
      module Initializer
        def initialize(*args, &block)
          @_container = ::Concurrent::Hash.new
          super
        end
      end

      # @private
      def self.included(base)
        base.class_eval do
          extend Configuration
          prepend Initializer

          def config
            self.class.config
          end
        end
      end

      # Register an item with the container to be resolved later
      #
      # @param [Mixed] key
      #   The key to register the container item with (used to resolve)
      # @param [Mixed] contents
      #   The item to register with the container (if no block given)
      # @param [Hash] options
      #   Options to pass to the registry when registering the item
      # @yield
      #   If a block is given, contents will be ignored and the block
      #   will be registered instead
      #
      # @return [Dry::Container::Mixin] self
      #
      # @api public
      def register(key, contents = nil, options = EMPTY_HASH, &block)
        if block_given?
          item = block
          options = contents if contents.is_a?(::Hash)
        else
          item = contents
        end

        config.registry.call(_container, key, item, options)

        _record_literal_declaration(key)

        self
      rescue FrozenError
        raise FrozenError,
              "can't modify frozen #{self.class} (when attempting to register '#{key}')"
      end

      # Record the default (opaque full-key) provenance for a direct
      # registration. Registrations made through {NamespaceDSL} overwrite this
      # with their hierarchical segment chain immediately afterwards.
      #
      # @api private
      def _record_literal_declaration(key)
        normalized_key = key.to_s
        _declarations[normalized_key] ||= Dry::Container::Declaration.literal(
          normalized_key,
          config.namespace_separator,
          source: container_label(self)
        )
      end

      # Resolve an item from the container
      #
      # @param [Mixed] key
      #   The key for the item you wish to resolve
      # @yield
      #   Fallback block to call when a key is missing. Its result will be returned
      # @yieldparam [Mixed] key Missing key
      #
      # @return [Mixed]
      #
      # @api public
      def resolve(key, &block)
        config.resolver.call(_container, key, &block)
      end

      # Resolve an item from the container
      #
      # @param [Mixed] key
      #   The key for the item you wish to resolve
      #
      # @return [Mixed]
      #
      # @api public
      # @see Dry::Container::Mixin#resolve
      def [](key)
        resolve(key)
      end

      # Merge in the items of the other container
      #
      # Keys declared through {#namespace} carry their explicit segment chain
      # (see {Dry::Container::Declaration}) and are re-projected onto this
      # container's `namespace_separator`. A source using one separator can
      # therefore be imported into a receiver using another: hierarchical
      # addresses follow the receiver's notation, while keys registered
      # directly as complete names are moved verbatim even when they contain
      # the source separator character.
      #
      # Registered items are copied as-is, preserving the same lazy `Item`
      # wrappers, factories and registration options; the merge never calls a
      # lazy factory.
      #
      # Collisions are resolved by the `on_conflict` policy or by a block.
      #
      # @example Reject collisions with source-attributed errors (default)
      #   target.merge(source)
      #
      # @example Keep the existing entry when keys collide
      #   target.merge(source, on_conflict: :keep)
      #
      # @example Custom conflict resolution (historical block API)
      #   target.merge(source) { |key, existing, incoming| existing }
      #
      # @param [Dry::Container] other
      #   The other container to merge in
      # @param [Symbol, String, nil] namespace
      #   Namespace to prefix every imported key with, joined with this
      #   container's separator (preserves the historical prefix habit)
      # @param [Symbol, nil] on_conflict
      #   Collision policy: `:raise` (default, raises
      #   {Dry::Container::MergeConflictError}), `:keep` (retain the existing
      #   entry) or `:overwrite` (take the incoming entry). The aliases
      #   `conflict:`/`strategy:` and `:reject`/`:skip`/`:preserve`/`:replace`
      #   are accepted.
      # @param [String, nil] source
      #   Label for `other` used in conflict diagnostics; defaults to
      #   `other.container_name` or its class name
      # @param [String, nil] source_separator
      #   Explicit source separator (defaults to
      #   `other.config.namespace_separator`)
      # @param [String, nil] target_separator
      #   Explicit target separator used when re-projecting hierarchical
      #   paths (defaults to this container's `config.namespace_separator`)
      # @param [Hash{String=>String}, nil] separator_map
      #   Optional map of source separator to target separator, e.g.
      #   `{ ":" => "-" }`
      # @yield [key, existing_item, incoming_item]
      #   Optional block invoked for each colliding key; its return value is
      #   stored. When given, it takes precedence over `on_conflict`.
      #
      # @return [Dry::Container::Mixin] self
      #
      # @raise [Dry::Container::MergeConflictError]
      #   When a collision is found and the effective policy is `:raise`
      #
      # @api public
      def merge(other, namespace: nil, on_conflict: nil, conflict: nil, strategy: nil,
                source: nil, source_separator: nil, target_separator: nil,
                separator_map: nil, &block)
        incoming_label = source || container_label(other)
        source_sep = source_separator || other.config.namespace_separator
        target_sep = resolve_target_separator(target_separator, separator_map, source_sep)

        entries = build_merge_entries(
          other,
          source_sep,
          target_sep,
          namespace,
          incoming_label
        )

        if block_given?
          merge_entries_with_block!(entries, &block)
        else
          policy = normalize_conflict_policy(on_conflict || conflict || strategy)
          apply_conflict_policy!(entries, policy)
        end

        self
      end

      # @api private
      def resolve_target_separator(target_separator, separator_map, source_sep)
        separator = target_separator || config.namespace_separator

        if separator_map.is_a?(::Hash) && !separator_map.empty?
          mapped = separator_map[source_sep] || separator_map.values.first
          separator = mapped if mapped
        end

        separator
      end

      # Build `{ key, item, declaration }` triples for every source entry.
      # Iterates the raw registry hash so lazy item factories are never called.
      #
      # @api private
      def build_merge_entries(other, source_sep, target_sep, namespace, incoming_label)
        other._container.map do |raw_key, item|
          declaration = other._declarations[raw_key] ||
            Dry::Container::Declaration.literal(raw_key, source_sep, source: container_label(other))

          projected_key = declaration.address(target_sep)
          key = if namespace
                  [namespace.to_s, projected_key].join(config.namespace_separator)
                else
                  projected_key
                end

          imported = declaration.reproject(key: key, separator: target_sep, source: incoming_label)

          { key: key, item: item, declaration: imported, original_key: raw_key }
        end
      end

      # @api private
      def apply_conflict_policy!(entries, policy)
        collisions = entries.select { |entry| _container.key?(entry[:key]) }

        case policy
        when :raise
          if collisions.any?
            raise Dry::Container::MergeConflictError,
                  collisions.map { |entry| conflict_detail(entry) }
          end

          install_merge_entries!(entries)
        when :keep
          install_merge_entries!(entries.reject { |entry| _container.key?(entry[:key]) })
        when :overwrite
          install_merge_entries!(entries)
        end
      end

      # @api private
      def merge_entries_with_block!(entries, &block)
        projected = entries.each_with_object(::Concurrent::Hash.new) do |entry, hash|
          hash[entry[:key]] = entry[:item]
        end

        _container.merge!(projected, &block)

        entries.each do |entry|
          next unless _container.key?(entry[:key])

          if _container[entry[:key]].equal?(entry[:item])
            _declarations[entry[:key]] = entry[:declaration]
          end
        end
      end

      # @api private
      def install_merge_entries!(entries)
        entries.each do |entry|
          _container[entry[:key]] = entry[:item]
          _declarations[entry[:key]] = entry[:declaration]
        end
      end

      # @api private
      def conflict_detail(entry)
        key = entry[:key]
        existing_declaration = _declarations[key] ||
          Dry::Container::Declaration.literal(
            key, config.namespace_separator, source: container_label(self)
          )

        {
          key: key,
          existing: declaration_side(existing_declaration),
          incoming: declaration_side(entry[:declaration])
        }
      end

      # @api private
      def declaration_side(declaration)
        {
          source: declaration.source || container_label(self),
          original_key: declaration.original_key,
          kind: declaration.kind,
          address: declaration.key,
          segments: declaration.segments
        }
      end

      # @api private
      def normalize_conflict_policy(policy)
        case policy
        when nil, :raise, :reject, :error
          :raise
        when :keep, :skip, :preserve, :ignore
          :keep
        when :overwrite, :replace, :update
          :overwrite
        else
          raise ::ArgumentError,
                "Unknown conflict policy #{policy.inspect}; use :raise, :keep, or :overwrite"
        end
      end

      # @api private
      def container_label(container)
        if container.respond_to?(:container_name) && !container.container_name.nil?
          container.container_name
        elsif container.is_a?(::Class)
          container.name || container.to_s
        else
          container.class.name || container.class.to_s
        end
      end

      # Check whether an item is registered under the given key
      #
      # @param [Mixed] key
      #   The key you wish to check for registration with
      #
      # @return [Bool]
      #
      # @api public
      def key?(key)
        config.resolver.key?(_container, key)
      end

      # An array of registered names for the container
      #
      # @return [Array<String>]
      #
      # @api public
      def keys
        config.resolver.keys(_container)
      end

      # Calls block once for each key in container, passing the key as a parameter.
      #
      # If no block is given, an enumerator is returned instead.
      #
      # @return [Dry::Container::Mixin] self
      #
      # @api public
      def each_key(&block)
        config.resolver.each_key(_container, &block)
        self
      end

      # Calls block once for each key/value pair in the container, passing the key and
      # the registered item parameters.
      #
      # If no block is given, an enumerator is returned instead.
      #
      # @return [Enumerator]
      #
      # @api public
      #
      # @note In discussions with other developers, it was felt that being able to iterate
      #       over not just the registered keys, but to see what was registered would be
      #       very helpful. This is a step toward doing that.
      def each(&block)
        config.resolver.each(_container, &block)
      end

      # Decorates an item from the container with specified decorator
      #
      # @return [Dry::Container::Mixin] self
      #
      # @api public
      def decorate(key, with: nil, &block)
        key = key.to_s
        original = _container.delete(key) do
          raise Error, "Nothing registered with the key #{key.inspect}"
        end

        if with.is_a?(Class)
          decorator = with.method(:new)
        elsif block.nil? && !with.respond_to?(:call)
          raise Error, "Decorator needs to be a Class, block, or respond to the `call` method"
        else
          decorator = with || block
        end

        _container[key] = original.map(decorator)
        self
      end

      # Evaluate block and register items in namespace
      #
      # @param [Mixed] namespace
      #   The namespace to register items in
      #
      # @return [Dry::Container::Mixin] self
      #
      # @api public
      def namespace(namespace, &block)
        ::Dry::Container::NamespaceDSL.new(
          self,
          namespace,
          config.namespace_separator,
          path: [namespace.to_s],
          &block
        )

        self
      end

      # Import a namespace
      #
      # @param [Dry::Container::Namespace] namespace
      #   The namespace to import
      #
      # @return [Dry::Container::Mixin] self
      #
      # @api public
      def import(namespace)
        namespace(namespace.name, &namespace.block)

        self
      end

      # Freeze the container. Nothing can be registered after freezing
      #
      # @api public
      def freeze
        super
        _container.freeze
        self
      end

      # @private no, really
      def _container
        @_container
      end

      # Provenance records for registered keys, keyed by their current address.
      #
      # @return [Concurrent::Hash{String => Dry::Container::Declaration}]
      #
      # @api private
      def _declarations
        @_declarations ||= ::Concurrent::Hash.new
      end

      # Record the declaration provenance for a key.
      #
      # @param [String] key
      # @param [Dry::Container::Declaration] declaration
      #
      # @return [Dry::Container::Declaration]
      #
      # @api private
      def _record_declaration(key, declaration)
        _declarations[key.to_s] = declaration
      end

      # A snapshot of all declaration provenance records, keyed by the
      # current registered address. Each record keeps the original declared
      # key and segment chain, which makes separator migrations and merge
      # conflicts traceable.
      #
      # @return [Hash{String => Dry::Container::Declaration}]
      #
      # @api public
      def declarations
        _declarations.each_with_object({}) { |(key, declaration), hash| hash[key] = declaration }
      end

      # Return the provenance record for a registered key, if any.
      #
      # @param [Mixed] key
      #
      # @return [Dry::Container::Declaration, nil]
      #
      # @api public
      def declaration_for(key)
        _declarations[key.to_s]
      end

      # @api public
      def dup
        copy = super
        copy.instance_variable_set(:@_container, _container.dup)
        if instance_variable_defined?(:@_declarations)
          copy.instance_variable_set(:@_declarations, _declarations.dup)
        end
        copy
      end

      # @api public
      def clone
        copy = super
        unless copy.frozen?
          copy.instance_variable_set(:@_container, _container.dup)
          if instance_variable_defined?(:@_declarations)
            copy.instance_variable_set(:@_declarations, _declarations.dup)
          end
        end
        copy
      end
    end
    # rubocop:enable Metrics/ModuleLength
  end
end
