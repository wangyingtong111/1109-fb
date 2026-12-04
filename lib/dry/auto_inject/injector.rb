# frozen_string_literal: true

require "dry/auto_inject/strategies"

module Dry
  module AutoInject
    class Injector < ::BasicObject
      # @api private
      attr_reader :container

      # @api private
      attr_reader :strategy

      # @api private
      attr_reader :builder

      define_method(:respond_to?, ::Kernel.instance_method(:respond_to?))

      # @api private
      def initialize(container, strategy, builder:, isolated: false)
        @container = container
        @strategy = strategy
        @builder = builder
        @isolated = isolated
      end

      # Whether this injector's declarations use per-declaration isolation.
      #
      # @api private
      def isolated? = @isolated

      def [](*dependency_names)
        strategy.new(container, *dependency_names, isolated: @isolated)
      end

      # Return an injector for the same strategy whose declarations use
      # per-declaration isolation.
      #
      # @return [Injector]
      #
      # @api public
      def isolated
        Injector.new(container, strategy, builder: builder, isolated: true)
      end
      alias_method :isolation, :isolated
      alias_method :isolate, :isolated

      def respond_to_missing?(name, _ = false) = builder.respond_to?(name)

      private

      def method_missing(name, *) = builder.__send__(name)
    end
  end
end
