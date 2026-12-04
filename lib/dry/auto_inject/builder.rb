# frozen_string_literal: true

module Dry
  module AutoInject
    class Builder
      # @api private
      attr_reader :container

      # @api private
      attr_reader :strategies

      # This clashes with the hash strategy
      undef hash

      def initialize(container, options = {})
        @container = container
        @strategies = options.fetch(:strategies) { Strategies }
        @isolated = isolated_option?(options)
      end

      # @api public
      def [](*dependency_names) = default[*dependency_names]

      def respond_to_missing?(name, _ = false) = strategies.key?(name)

      # Whether injections built by this builder use per-declaration isolation.
      #
      # @return [Boolean]
      #
      # @api public
      def isolated? = @isolated

      # Return a builder whose injections keep each declaration's dependencies
      # in slots private to that declaration, so a derived class may redeclare
      # an alias (for example `repo`) without overwriting the member an ancestor
      # declaration relies on.
      #
      # The default (non-isolated) inheritance semantics, where a derived
      # declaration intentionally overrides the parent's alias, are unchanged.
      #
      # @example
      #   Inject = Dry::AutoInject(container)
      #   class Child < Base
      #     include Inject.isolated[repo: :child_repo]
      #   end
      #
      # @return [Builder]
      #
      # @api public
      def isolated
        self.class.new(container, { strategies: strategies, isolated: true })
      end
      alias_method :isolation, :isolated
      alias_method :isolate, :isolated

      private

      def method_missing(name, *, &)
        if strategies.key?(name)
          Injector.new(container, strategies[name], builder: self, isolated: @isolated)
        else
          super
        end
      end

      def isolated_option?(options)
        [:isolated, :isolation, :isolate].any? { |key| options[key] == true }
      end
    end
  end
end
