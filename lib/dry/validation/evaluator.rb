# frozen_string_literal: true

require "dry/initializer"
require "dry/validation/constants"

module Dry
  module Validation
    # Evaluator is the execution context for rules
    #
    # Evaluators expose an API for setting failure messages and forward
    # method calls to the contracts, so that you can use your contract
    # methods within rule blocks
    #
    # @api public
    class Evaluator
      extend Dry::Initializer
      extend Dry::Core::Deprecations[:"dry-validation"]

      deprecate :error?, :schema_error?

      # @!attribute [r] _contract
      #   @return [Contract]
      #   @api private
      param :_contract

      # @!attribute [r] result
      #   @return [Result]
      #   @api private
      option :result

      # @!attribute [r] keys
      #   @return [Array<String, Symbol, Hash>]
      #   @api private
      option :keys

      # @!attribute [r] macros
      #   @return [Array<Symbol>]
      #   @api private
      option :macros, optional: true, default: proc { EMPTY_ARRAY.dup }

      # @!attribute [r] _context
      #   @return [Concurrent::Map]
      #   @api private
      option :_context

      # @!attribute [r] path
      #   @return [Dry::Schema::Path]
      #   @api private
      option :path, default: proc { Dry::Schema::Path[(key = keys.first) ? key : ROOT_PATH] }

      # @!attribute [r] values
      #   @return [Object]
      #   @api private
      option :values

      # @!attribute [r] block_options
      #   @return [Hash<Symbol=>Symbol>]
      #   @api private
      option :block_options, default: proc { EMPTY_HASH }

      # @return [Hash]
      attr_reader :_options

      # Initialize a new evaluator
      #
      # @api private
      def initialize(contract, **options, &block)
        super(contract, **options)

        @_options = options

        if block
          exec_opts = block_options.transform_values { _options[_1] }
          instance_exec(**exec_opts, &block)
        end

        macros.each do |args|
          macro = macro(*args.flatten(1))
          instance_exec(**macro.extract_block_options(_options.merge(macro: macro)), &macro.block)
        end
      end

      # Get `Failures` object for the default or provided path
      #
      # @param [Symbol,String,Hash,Array<Symbol>] path
      #
      # @return [Failures]
      #
      # @see Failures#failure
      #
      # @api public
      def key(path = self.path)
        (@key ||= EMPTY_HASH.dup)[path] ||= Failures.new(path)
      end

      # Get `Failures` object for base errors
      #
      # @return [Failures]
      #
      # @see Failures#failure
      #
      # @api public
      def base
        @base ||= Failures.new
      end

      # Return aggregated failures
      #
      # @return [Array<Hash>]
      #
      # @api private
      def failures
        @failures ||= []
        @failures += @base.opts if defined?(@base)
        @failures.concat(@key.values.flat_map(&:opts)) if defined?(@key)
        @failures
      end

      # @api private
      def with(new_opts, &)
        self.class.new(_contract, **_options, **new_opts, &)
      end

      # Return default (first) key name
      #
      # @return [Symbol]
      #
      # @api public
      def key_name
        @key_name ||= keys.first
      end

      # Return the value found under the first specified key
      #
      # This is a convenient method that can be used in all the common cases
      # where a rule depends on just one key and you want a quick access to
      # the value
      #
      # @example
      #   rule(:age) do
      #     key.failure(:invalid) if value < 18
      #   end
      #
      # @return [Object]
      #
      # @api public
      def value
        values[key_name]
      end

      # Return if the value under the default key is available
      #
      # This is useful when dealing with rules for optional keys
      #
      # @example use the default key name
      #   rule(:age) do
      #     key.failure(:invalid) if key? && value < 18
      #   end
      #
      # @example specify the key name
      #   rule(:start_date, :end_date) do
      #     if key?(:start_date) && !key?(:end_date)
      #       key(:end_date).failure("must provide an end_date with start_date")
      #     end
      #   end
      #
      # @return [Boolean]
      #
      # @api public
      def key?(name = key_name)
        values.key?(name)
      end

      # Check if there are any errors on the schema under the provided path
      #
      # @param path [Symbol, String, Array] A Path-compatible spec
      #
      # @return [Boolean]
      #
      # @api public
      def schema_error?(path)
        result.schema_error?(path)
      end

      # Check if there are any errors on the current rule
      #
      # @param path [Symbol, String, Array] A Path-compatible spec
      #
      # @return [Boolean]
      #
      # @api public
      def rule_error?(path = nil)
        if path.nil?
          !key(self.path).empty?
        else
          result.rule_error?(path)
        end
      end

      # Check if there are any base rule errors
      #
      # @return [Boolean]
      #
      # @api public
      def base_rule_error?
        !base.empty? || result.base_rule_error?
      end

      # Validate a nested value using another contract
      #
      # The given contract is applied to the value found under the rule's
      # default key (or an explicitly provided input). All errors from the
      # nested contract are imported into the parent result under the full
      # path of the current rule, keeping their original messages, message
      # identifiers and meta data intact.
      #
      # The current context is passed to the nested contract as a copy, so
      # the nested validation can read the business context but any state
      # it writes won't leak back into the parent result or into sibling
      # validations using the same contract.
      #
      # When no explicit input is given, nothing happens if the rule's key
      # was not part of the input or its value is `nil`, which makes it
      # safe to use with optional keys.
      #
      # @example using the `contract` macro
      #   rule(:address).validate(contract: AddressContract)
      #
      # @example using a contract instance
      #   rule(:address) do
      #     validate_with(AddressContract.new)
      #   end
      #
      # @param [Dry::Validation::Contract, Class] contract The contract to
      #   apply, either as an instance or as a class to be instantiated
      # @param [Hash] input Custom input for the nested contract, defaults
      #   to the value under the rule's default key
      # @param [Symbol, String, Array, Hash] path Base path under which the
      #   nested errors are imported, defaults to the rule's path
      #
      # @return [Dry::Validation::Result, nil] The nested result, or nil
      #   when the validation was skipped
      #
      # @api public
      def validate_with(contract, input: Undefined, path: self.path)
        if input.equal?(Undefined)
          return unless key? && !value.nil?

          input = value
        end

        nested = contract.is_a?(::Class) ? contract.new : contract
        nested_result = nested.call(input, _context.each.to_h)
        base_path = Schema::Path[path].to_a.compact

        nested_result.errors.source_messages.each do |message|
          result.add_error(import_message(message, base_path)) unless hint?(message)
        end

        nested_result
      end

      # @api private
      def respond_to_missing?(meth, include_private = false)
        super || _contract.respond_to?(meth, true)
      end

      private

      # Re-path a message from a nested contract under the given base path
      #
      # @api private
      def import_message(message, base_path)
        Message[message.text, base_path + Array(message.path).compact, message.meta]
      end

      # Check if a nested message is a hint (when the hints extension is used)
      #
      # @api private
      def hint?(message)
        message.respond_to?(:hint?) && message.hint?
      end

      # Forward to the underlying contract
      #
      # @api private
      def method_missing(meth, ...)
        # yes, we do want to delegate to private methods too
        if _contract.respond_to?(meth, true)
          _contract.__send__(meth, ...)
        else
          super
        end
      end
    end
  end
end
