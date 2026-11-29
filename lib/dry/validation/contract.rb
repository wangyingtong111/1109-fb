# frozen_string_literal: true

require "concurrent/map"

require "dry/initializer"
require "dry/validation/constants"
require "dry/validation/rule_result"
require "dry/validation/schema_ext"

module Dry
  module Validation
    # Contract objects apply rules to input
    #
    # A contract consists of a schema and rules. The schema is applied to the
    # input before rules are applied, this way you can be sure that your rules
    # won't be applied to values that didn't pass schema checks.
    #
    # It's up to you how exactly you're going to separate schema checks from
    # your rules.
    #
    # @example
    #   class NewUserContract < Dry::Validation::Contract
    #     params do
    #       required(:email).filled(:string)
    #       required(:age).filled(:integer)
    #       optional(:login).maybe(:string, :filled?)
    #       optional(:password).maybe(:string, min_size?: 10)
    #       optional(:password_confirmation).maybe(:string)
    #     end
    #
    #     rule(:password) do
    #       key.failure('is required') if values[:login] && !values[:password]
    #     end
    #
    #     rule(:age) do
    #       key.failure('must be greater or equal 18') if values[:age] < 18
    #     end
    #   end
    #
    #   new_user_contract = NewUserContract.new
    #   new_user_contract.call(email: 'jane@doe.org', age: 21)
    #
    # @api public
    class Contract
      include ::Dry::Equalizer(:schema, :rules, :messages, inspect: false)

      extend ::Dry::Initializer
      extend ClassInterface

      # Keyword options that request detailed rule results
      #
      # @api private
      RULE_RESULT_OPTIONS = %i[
        rule_results
        rule_details
        rule_result_details
        details
        with_rule_results
        with_rule_details
        include_rule_results
        include_rule_details
        report_rule_results
        report_rules
      ].freeze

      # Sentinel used to distinguish omitted input from an empty hash
      #
      # @api private
      UNDEFINED_INPUT = Object.new.freeze

      config.messages.top_namespace = DEFAULT_ERRORS_NAMESPACE
      config.messages.load_paths << DEFAULT_ERRORS_PATH

      # @!attribute [r] config
      #   @return [Config] Contract's configuration object
      #   @api public
      option :config, default: -> { self.class.config }

      # @!attribute [r] macros
      #   @return [Macros::Container] Configured macros
      #   @see Macros::Container#register
      #   @api public
      option :macros, default: -> { config.macros }

      # @!attribute [r] default_context
      #   @return [Hash] Default context for rules
      #   @api public
      option :default_context, default: -> { EMPTY_HASH }

      # @!attribute [r] schema
      #   @return [Dry::Schema::Params, Dry::Schema::JSON, Dry::Schema::Processor]
      #   @api private
      option :schema, default: -> { self.class.__schema__ || raise(SchemaMissingError, self.class) }

      # @!attribute [r] rules
      #   @return [Hash]
      #   @api private
      option :rules, default: -> { self.class.rules }

      # @!attribute [r] message_resolver
      #   @return [Messages::Resolver]
      #   @api private
      option :message_resolver, default: -> { Messages::Resolver.new(messages) }

      # @!attribute [r] rule_results
      #   @return [Boolean] Whether detailed rule results were requested
      #   @api public
      option :rule_results, default: -> { false }

      # @!attribute [r] rule_details
      #   @return [Boolean] Whether detailed rule results were requested
      #   @api public
      option :rule_details, default: -> { false }

      # Apply the contract to an input
      #
      # @param [Hash] input The input to validate
      # @param [Hash] context Initial context for rules
      #
      # @return [Result]
      #
      # @api public
      # rubocop: disable Metrics/AbcSize
      def call(input = UNDEFINED_INPUT, context = EMPTY_HASH, **options)
        if input.equal?(UNDEFINED_INPUT)
          if options.empty?
            raise ArgumentError, "wrong number of arguments (given 0, expected 1..2)"
          end

          detail_options, input_options = partition_options(options)
          input = input_options.to_h
          options = detail_options.to_h
        end

        validate_input_type(input)

        context = prepare_context(context, options)

        context_map = ::Concurrent::Map.new.tap do |map|
          default_context.each { |key, value| map[key] = value }
          context.each { |key, value| map[key] = value }
        end

        Result.new(schema.(input), context_map) do |result|
          rules.each_with_index do |rule, index|
            blocked = rule_blockers(result, rule)

            unless blocked.empty?
              result.add_rule_result(
                RuleResult.new(
                  rule: rule,
                  index: index,
                  status: :not_checked,
                  blocked_by: blocked.map { |(key, _)| key },
                  blocking_paths: blocked.flat_map { |(_, paths)| paths }
                )
              )
              next
            end

            evaluator = rule.(self, result)
            failures = evaluator.failures
            messages = failures.map do |failure|
              message = message_resolver.(**failure)
              result.add_error(message)
              message
            end

            result.add_rule_result(
              RuleResult.new(
                rule: rule,
                index: index,
                status: messages.empty? ? :passed : :failed,
                failures: failures,
                errors: messages
              )
            )
          end
        end
      end
      # rubocop: enable Metrics/AbcSize

      # Apply the contract and return detailed rule results
      #
      # @see #call
      #
      # @api public
      def call_with_rule_results(input, context = EMPTY_HASH)
        call(input, context, rule_results: true)
      end
      alias call_with_details call_with_rule_results

      # Return a nice string representation
      #
      # @return [String]
      #
      # @api public
      def inspect
        %(#<#{self.class} schema=#{schema.inspect} rules=#{rules.inspect}>)
      end

      private

      # @api private
      def error?(result, spec)
        path = Schema::Path[spec]

        if path.multi_value?
          return path.expand.any? { |nested_path| error?(result, nested_path) }
        end

        return true if result.schema_error?(path)

        path
          .to_a[0..-2]
          .each_with_index
          .any? { |_key, index|
            curr_path = Schema::Path[path.keys[0..index]]

            return false unless result.schema_error?(curr_path)

            result.errors.any? { |err|
              (other = Schema::Path[err.path]).same_root?(curr_path) && other == curr_path
            }
          }
      end

      # Return the declared keys blocking a rule and their expanded paths
      #
      # @api private
      def rule_blockers(result, rule)
        rule.keys.filter_map do |key|
          next unless error?(result, key)

          path = Schema::Path[key]
          paths =
            if path.multi_value?
              expanded = path.expand.select { |candidate| error?(result, candidate) }
              expanded.empty? ? [path.to_a] : expanded.map(&:to_a)
            else
              [path.to_a]
            end

          [key, paths]
        end
      end

      # @api private
      def prepare_context(context, options)
        _detail, context_options = partition_options(options)
        context_options = context_options.to_h
        return context if context_options.empty?

        context.equal?(EMPTY_HASH) ? context_options : context.merge(context_options)
      end

      # @api private
      def partition_options(options)
        options.partition do |key, value|
          RULE_RESULT_OPTIONS.include?(key) && [true, false].include?(value)
        end
      end

      # Get a registered macro
      #
      # @return [Proc,#to_proc]
      #
      # @api private
      def macro(name, *args)
        (macros.key?(name) ? macros[name] : Macros[name]).with(args)
      end

      # Return configured messages backend
      #
      # @return [Dry::Schema::Messages::YAML, Dry::Schema::Messages::I18n]
      #
      # @api private
      def messages
        self.class.messages
      end

      def validate_input_type(input)
        return if input.is_a?(::Hash)

        raise ::ArgumentError, "Input must be a Hash. #{input.class} was given."
      end
    end
  end
end
