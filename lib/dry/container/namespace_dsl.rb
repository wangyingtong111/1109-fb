# frozen_string_literal: true

require "delegate"

module Dry
  class Container
    # @api private
    class NamespaceDSL < ::SimpleDelegator
      # DSL for defining namespaces
      #
      # @param [Dry::Container::Mixin] container
      #   The container
      # @param [String] namespace
      #   The namespace (name)
      # @param [String] namespace_separator
      #   The namespace separator
      # @param [Array<String>, nil] path
      #   The explicit segment chain leading to this namespace
      # @yield
      #   The block to evaluate to define the namespace
      #
      # @return [Mixed]
      #
      # @api private
      def initialize(container, namespace, namespace_separator, path: nil, &block)
        @namespace = namespace
        @namespace_separator = namespace_separator
        @namespace_path = path || [namespace.to_s]

        super(container)

        if block.arity.zero?
          instance_eval(&block)
        else
          yield self
        end
      end

      def register(key, *args, &block)
        full_key = namespaced(key)
        result = super(full_key, *args, &block)

        record_hierarchical_declaration(full_key, key)

        result
      end

      def namespace(namespace, &block)
        child_path = @namespace_path + [namespace.to_s]
        child_namespace = child_path.join(@namespace_separator)

        NamespaceDSL.new(
          __getobj__,
          child_namespace,
          @namespace_separator,
          path: child_path,
          &block
        )

        self
      end

      def import(namespace)
        namespace(namespace.name, &namespace.block)

        self
      end

      def resolve(key)
        super(namespaced(key))
      end

      private

      def namespaced(key)
        [@namespace, key].join(@namespace_separator)
      end

      def record_hierarchical_declaration(full_key, leaf_key)
        container = __getobj__
        return unless container.respond_to?(:_record_declaration)

        segments = @namespace_path + [leaf_key.to_s]
        source = container.container_name if container.respond_to?(:container_name)

        container._record_declaration(
          full_key,
          Dry::Container::Declaration.hierarchical(
            full_key,
            segments,
            @namespace_separator,
            source: source
          )
        )
      end
    end
  end
end
