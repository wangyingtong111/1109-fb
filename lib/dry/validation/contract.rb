# frozen_string_literal: true

require "concurrent/map"

require "dry/initializer"
require "dry/validation/constants"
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

      # Sentinel used to distinguish an omitted baseline from an explicit nil
      #
      # @api private
      UNDEFINED_BASELINE = ::Object.new.tap(&:freeze)
      private_constant :UNDEFINED_BASELINE

      # Sentinel used to distinguish keyword input from an omitted input
      #
      # @api private
      UNDEFINED_INPUT = ::Object.new.tap(&:freeze)
      private_constant :UNDEFINED_INPUT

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

      # Apply the contract to an input
      #
      # @param [Hash] input The input to validate
      # @param [Hash] context Initial context for rules
      # @param [Hash, nil] baseline The existing data to validate the input against
      #
      # @return [Result]
      #
      # @api public
      # rubocop: disable Metrics/AbcSize
      def call(input = UNDEFINED_INPUT, context = EMPTY_HASH, *args, **options)
        baseline = extract_baseline(context, args, options)
        baseline = normalize_baseline(baseline)
        input = input_from_options(options) if input.equal?(UNDEFINED_INPUT)

        validate_input_type(input)

        context_map = ::Concurrent::Map.new.tap do |map|
          default_context.each { |key, value| map[key] = value }
          context.each { |key, value| map[key] = value }
        end

        validation_input = baseline.equal?(UNDEFINED_BASELINE) ? input : merge_baseline(baseline, input)
        schema_result = schema.(validation_input)

        result_options = unless baseline.equal?(UNDEFINED_BASELINE)
                           {
                             baseline: deep_dup(baseline || EMPTY_HASH),
                             changes: extract_changes(input, schema_result.to_h)
                           }.freeze
                         else
                           EMPTY_HASH
                         end

        unless baseline.equal?(UNDEFINED_BASELINE)
          context_map[:baseline] ||= result_options[:baseline]
          context_map[:changes] ||= result_options[:changes]
        end

        Result.new(schema_result, context_map, result_options) do |result|
          rules.each do |rule|
            next if rule.keys.any? { |key| error?(result, key) }

            rule_result = rule.(self, result)

            rule_result.failures.each do |failure|
              result.add_error(message_resolver.(**failure))
            end
          end
        end
      end
      # rubocop: enable Metrics/AbcSize

      # Return a nice string representation
      #
      # @return [String]
      #
      # @api public
      def inspect
        %(#<#{self.class} schema=#{schema.inspect} rules=#{rules.inspect}>)
      end

      private

      # Build the effective input for a partial update
      #
      # @api private
      def merge_baseline(baseline, input)
        return deep_dup(input) if baseline.nil?
        return deep_dup(input) unless baseline.is_a?(::Hash)

        deep_merge(deep_dup(baseline), input)
      end

      # Normalize values-like baselines into a hash
      #
      # @api private
      def normalize_baseline(baseline)
        return baseline if baseline.equal?(UNDEFINED_BASELINE)
        return baseline if baseline.nil? || baseline.is_a?(::Hash)
        return baseline.to_h if baseline.respond_to?(:to_h)

        raise ::ArgumentError, "Baseline must be a Hash. #{baseline.class} was given."
      end

      # Recursively merge input into baseline without mutating either argument
      #
      # @api private
      def deep_merge(baseline, input)
        baseline.dup.tap do |merged|
          input.each do |key, value|
            existing_key = matching_key(merged, key)

            merged[existing_key || key] =
              if existing_key && merged[existing_key].is_a?(::Hash) && value.is_a?(::Hash)
                deep_merge(merged[existing_key], value)
              else
                deep_dup(value)
              end
          end
        end
      end

      # Extract only the values that were actually submitted in the input
      #
      # @api private
      def extract_changes(input, values)
        input.each_with_object({}) do |(key, value), changes|
          value_key = matching_key(values, key)

          changes[value_key || key] =
            if value_key && value.is_a?(::Hash) && values[value_key].is_a?(::Hash)
              extract_changes(value, values[value_key])
            elsif value_key
              deep_dup(values[value_key])
            else
              deep_dup(value)
            end
        end
      end

      # Find a matching key, allowing string/symbol key equivalence
      #
      # @api private
      def matching_key(hash, key)
        return key if hash.key?(key)

        alternative = key.is_a?(::Symbol) ? key.to_s : (key.is_a?(::String) ? key.to_sym : nil)
        alternative if alternative && hash.key?(alternative)
      end

      # Deep duplicate hashes, arrays and strings
      #
      # @api private
      def deep_dup(value)
        case value
        when ::Hash
          value.each_with_object({}) { |(key, item), copy| copy[key] = deep_dup(item) }
        when ::Array
          value.map { |item| deep_dup(item) }
        when ::String
          value.dup
        else
          value
        end
      end

      # Read the baseline from the supported call signatures
      #
      # @api private
      def extract_baseline(context, args, options)
        if options.key?(:baseline)
          options[:baseline]
        elsif options.key?(:original)
          options[:original]
        elsif !args.empty?
          args[0]
        elsif context.is_a?(::Hash) && context.key?(:baseline)
          context[:baseline]
        elsif context.is_a?(::Hash) && context.key?(:original)
          context[:original]
        else
          UNDEFINED_BASELINE
        end
      end

      # Build input from keyword arguments when no positional input was given
      #
      # @api private
      def input_from_options(options)
        if options.key?(:baseline) || options.key?(:original)
          options.reject { |key, _| key == :baseline || key == :original }
        elsif options.empty?
          raise ::ArgumentError, "wrong number of arguments (given 0, expected 1+)"
        else
          options
        end
      end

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
