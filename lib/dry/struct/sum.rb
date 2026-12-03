# frozen_string_literal: true

require "dry/struct/contract"

module Dry
  class Struct
    # A sum type of two or more structs
    # As opposed to Dry::Types::Sum::Constrained
    # this type tries no to coerce data first.
    class Sum < Dry::Types::Sum::Constrained
      def call(input, &block)
        if Contract.policy_enabled?(self)
          if block
            result = Contract::Resolver.new(self).try(input)
            return result.value if result.success?

            return yield(result)
          end

          return Contract::Resolver.new(self).call(input)
        end

        left.try_struct(input) do
          right.try_struct(input) { super }
        end
      end

      # @param [Hash{Symbol => Object},Dry::Struct] input
      # @yieldparam [Dry::Types::Result::Failure] failure
      # @yieldreturn [Dry::Types::Result]
      # @return [Dry::Types::Result]
      def try(input)
        if Contract.policy_enabled?(self)
          result = Contract::Resolver.new(self).try(input)
          return result if result.success?
          return block_given? ? yield(result) : result
        end

        if input.is_a?(Struct)
          ::Dry::Types::Result::Success.new(try_struct(input) { return super })
        else
          super
        end
      end

      # @api private
      def call_unsafe(input)
        return super unless Contract.policy_enabled?(self)

        Contract::Resolver.new(self).call(input)
      end

      # @api private
      def call_safe(input, &block)
        return super unless Contract.policy_enabled?(self)

        result = Contract::Resolver.new(self).try(input)
        if result.success?
          result.value
        elsif block
          yield(result)
        else
          result
        end
      end

      # @return [Contract::Policy, nil]
      def contract_policy
        options[:contract_policy]
      end

      # Bind an explicit working business version to this sum. Passing
      # `mode: :convert` or `selection: false` restores the legacy,
      # selection-closed behavior.
      #
      # @param current [Class, Symbol, String, Integer]
      # @param policy_options [Hash]
      # @return [Dry::Struct::Sum]
      def with_selection(current = Contract::Policy::NOT_SET, **policy_options)
        policy_options[:current] = current unless current.equal?(Contract::Policy::NOT_SET)
        rebuild_with_policy(Contract::Policy.new(**policy_options))
      end
      alias_method :with_version, :with_selection
      alias_method :contract, :with_selection

      # @param input [Object]
      # @param path [Array<Symbol>]
      # @return [Contract::Resolution]
      def contract_resolution(input, path: [])
        Contract::Resolver.new(self).resolve(input, path: path)
      end

      # @param root [Dry::Struct]
      # @return [Array<Contract::LayerReport>]
      def contract_layers(root)
        Contract::Inspector.new(self).evaluate(root)
      end

      # @param root [Dry::Struct]
      # @param path [Array<Symbol>]
      # @return [Contract::LayerReport]
      def contract_layer(root, path)
        Contract::Inspector.new(self).resolve_path(root, path)
      end

      # Build a new sum type
      # @param [Dry::Types::Type] type
      # @return [Dry::Types::Sum]
      def |(type)
        if (type.is_a?(::Class) && type <= Struct) || type.is_a?(Sum)
          Sum.new(self, type)
        else
          super
        end
      end

      # @return [boolean]
      def ===(value) = left === value || right === value

      protected

      # @private
      def try_struct(input, &block)
        left.try_struct(input) do
          right.try_struct(input, &block)
        end
      end

      def rebuild_with_policy(policy)
        current_options = options.reject { |key, _| key == :contract_policy }
        self.class.new(left, right, **current_options, contract_policy: policy)
      end
    end
  end
end
