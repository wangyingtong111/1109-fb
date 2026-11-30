# frozen_string_literal: true

require "dry/validation/constants"

module Dry
  module Validation
    # Rules capture configuration and evaluator blocks
    #
    # When a rule is applied, it creates an `Evaluator` using schema result and its
    # block will be evaluated in the context of the evaluator.
    #
    # @see Contract#rule
    #
    # @api public
    class Rule < Function
      include ::Dry::Equalizer(:keys, :block, inspect: false)

      # Keywords that can be used to declare field dependencies for `#each`
      #
      # @api private
      DEPENDENCY_KEYS = %i[
        deps dependencies depends depends_on dependency fields only paths requires using
      ].freeze

      # @!attribute [r] keys
      #   @return [Array<Symbol, String, Hash>]
      #   @api private
      option :keys

      # @!attribute [r] macros
      #   @return [Array<Symbol>]
      #   @api private
      option :macros, default: proc { EMPTY_ARRAY.dup }

      # @!attribute [r] deps
      #   @return [Array<Symbol, String, Hash, Array>]
      #   @api private
      option :deps, default: proc { EMPTY_ARRAY.dup }

      # @api private
      alias_method :dependencies, :deps

      # Evaluate the rule within the provided context
      #
      # @param [Contract] contract
      # @param [Result] result
      #
      # @api private
      def call(contract, result)
        Evaluator.new(
          contract,
          keys: keys,
          macros: macros,
          block_options: block_options,
          result: result,
          values: result.values,
          _context: result.context,
          &block
        )
      end

      # Define which macros should be executed
      #
      # @see Contract#rule
      # @return [Rule]
      #
      # @api public
      def validate(*macros, &block)
        @macros = parse_macros(*macros)
        @block = block if block
        self
      end

      # Define a validation function for each element of an array
      #
      # The function will be applied only if schema checks passed
      # for a given array item.
      #
      # Pass +deps:+ to limit that check to specific item fields. This allows
      # the rule to run when all declared dependencies were parsed, even if
      # other fields in the same item failed schema checks.
      #
      # @example
      #   rule(:nums).each do |index:|
      #     key([:number, index]).failure("must be greater than 0") if value < 0
      #   end
      #   rule(:nums).each(min: 3)
      #   rule(:items).each(deps: [:qty]) do |index:|
      #     key([:items, index, :qty]).failure("must be greater than 0") if value[:qty] < 0
      #   end
      #   rule(address: :city) do
      #      key.failure("oops") if value != 'Munich'
      #   end
      #
      # @return [Rule]
      #
      # @api public
      #
      # rubocop:disable Metrics/AbcSize
      def each(*macros, &block)
        root = keys[0]
        rule = self
        dependency_specs = extract_deps!(macros)
        macros = parse_macros(*macros)
        @keys = []
        @deps = dependency_specs

        @block = proc do
          unless result.base_error?(root) || !values.key?(root) || values[root].nil?
            values[root].each_with_index do |_, idx|
              path = [*Schema::Path[root].to_a, idx]

              next unless rule.dependencies_available?(result, path)

              evaluator = with(macros: macros, keys: [path], index: idx, &block)

              failures.concat(evaluator.failures)
            end
          end
        end

        @block_options = map_keywords(block) if block

        self
      end
      # rubocop:enable Metrics/AbcSize

      # Check if all declared dependencies are available for the current item
      #
      # When no dependencies are declared, the original behaviour is preserved:
      # an item is skipped when there is any schema error under its path.
      #
      # @api private
      def dependencies_available?(result, path)
        return !result.schema_error?(path) if deps.empty?

        available = dependency_paths(path).all? { |dep_path|
          dependency_available?(result, dep_path)
        }

        return available if available || !nested_dependency_list?

        dependency_available?(result, combined_dependency_path(path))
      end

      # @api private
      def dependency_available?(result, dep_path)
        !result.schema_error?(dep_path) && result.values.key?(dep_path)
      rescue ::NoMethodError, ::TypeError
        false
      end

      # A list of symbols can describe either a list of fields or a single
      # nested path. Keep both forms working.
      #
      # @api private
      def nested_dependency_list?
        deps.length > 1 && deps.all? { |dep| dep.is_a?(::Symbol) || dep.is_a?(::String) }
      end

      # @api private
      def combined_dependency_path(path)
        dep_keys = deps.flat_map { |dep| Schema::Path[dep].to_a }
        absolute_dependency_path(path, path[0..-2], dep_keys)
      end

      # Build absolute dependency paths for the current item
      #
      # @api private
      def dependency_paths(path)
        root_path = path[0..-2]

        dependency_specs.flat_map { |spec|
          dep_path = Schema::Path[spec]
          dep_paths = dep_path.multi_value? ? dep_path.expand : [dep_path]

          dep_paths.map { |dep|
            absolute_dependency_path(path, root_path, dep.to_a)
          }
        }
      end

      # An array of scalars may describe a single path (for example with an
      # array index). Arrays containing path specs are treated as a list.
      #
      # @api private
      def dependency_specs
        if deps.any? { |dep| dep.is_a?(::Array) || dep.is_a?(::Hash) }
          deps
        elsif deps.any? { |dep| !dep.is_a?(::Symbol) && !dep.is_a?(::String) }
          [deps]
        else
          deps
        end
      end

      # @api private
      def absolute_dependency_path(path, root_path, dep_keys)
        if dep_keys[0, path.length] == path
          dep_keys
        else
          if dep_keys[0, root_path.length] == root_path
            dep_keys = dep_keys.drop(root_path.length)
            dep_keys = dep_keys.drop(1) if dep_keys.first.is_a?(::Integer)
          end

          [*path, *dep_keys]
        end
      end

      # Extract dependency declarations, leaving macro arguments untouched
      #
      # @api private
      def extract_deps!(macros)
        deps = []

        macros.map! do |spec|
          next spec unless spec.is_a?(::Hash)

          spec = spec.dup
          DEPENDENCY_KEYS.each do |key|
            next unless spec.key?(key)

            value = spec.delete(key)
            deps.concat(value.is_a?(::Hash) ? [value] : Array(value))
          end
          spec
        end

        deps
      end

      # Return a nice string representation
      #
      # @return [String]
      #
      # @api public
      def inspect
        %(#<#{self.class} keys=#{keys.inspect}>)
      end

      # Parse function arguments into macros structure
      #
      # @return [Array]
      #
      # @api private
      def parse_macros(*args)
        args.each_with_object([]) do |spec, macros|
          case spec
          when Hash
            add_macro_from_hash(macros, spec)
          else
            macros << Array(spec)
          end
        end
      end

      def add_macro_from_hash(macros, spec)
        spec.each do |k, v|
          macros << [k, v.is_a?(::Array) ? v : [v]]
        end
      end
    end
  end
end
