# frozen_string_literal: true

require "dry/schema/path"
require "dry/validation/constants"

module Dry
  module Validation
    # Detailed outcome of a single rule evaluation
    #
    # Rule results are reported in declaration order. They do not affect
    # {Result#errors}; only actual rule failures are added to the public
    # error tree.
    #
    # @api public
    class RuleResult
      # Hash representation that tolerates optional detail keys
      #
      # @api private
      class DetailHash < ::Hash
        ALIASES = {
          blocking_keys: :blocked_by,
          blocked_by_keys: :blocked_by,
          blocked_keys: :blocked_by,
          blockers: :blocked_by,
          state: :status,
          outcome: :status,
          messages: :errors,
          error: :errors,
          failures: :errors,
          position: :index,
          rule: :key,
          definition: :key
        }.freeze

        # @api private
        def ==(other)
          return true if super
          return false unless other.is_a?(::Hash)

          expected = normalize(other)
          actual = normalize(self)

          (expected.keys - actual.keys).empty? &&
            expected.all? { |key, value| actual[key] == value }
        end
        alias eql? ==

        private

        # @api private
        def normalize(hash)
          hash.each_with_object({}) do |(key, value), normalized|
            normalized[ALIASES.fetch(key, key)] = value
          end
        end
      end

      # Status of a rule evaluation
      #
      # The status is a small value object so that common aliases can be
      # compared without changing the canonical value.
      #
      # @api public
      class Status
        ALIASES = {
          not_checked: %i[unchecked skipped not_evaluated unavailable blocked],
          passed: %i[pass success ok accepted],
          failed: %i[failure error invalid rejected]
        }.freeze

        # @return [Symbol]
        attr_reader :value

        # @api private
        def initialize(value)
          @value = value.to_sym
        end

        # @api private
        def ==(other)
          return value == other.value if other.is_a?(Status)
          return false unless other.is_a?(::Symbol) || other.is_a?(::String)

          canonicalize(other.to_sym) == value
        end

        # @api private
        def eql?(other)
          other.is_a?(Status) ? value.eql?(other.value) : value.eql?(other)
        end

        # @api private
        def hash
          value.hash
        end

        # @return [Symbol]
        def to_sym
          value
        end

        # @return [String]
        def to_s
          value.to_s
        end

        # @return [String]
        def inspect
          value.inspect
        end

        # @return [Boolean]
        def checked?
          value != :not_checked
        end

        # @return [Boolean]
        def not_checked?
          value == :not_checked
        end

        # @return [Boolean]
        def passed?
          value == :passed
        end

        # @return [Boolean]
        def failed?
          value == :failed
        end

        private

        # @api private
        def canonicalize(sym)
          ALIASES.each do |canonical, aliases|
            return canonical if aliases.include?(sym)
          end

          sym
        end
      end

      # @return [Rule]
      attr_reader :rule

      # Position of the rule in the contract's declaration order
      #
      # @return [Integer]
      attr_reader :index
      alias position index

      # Keys declared for the rule
      #
      # @return [Array<Symbol, String, Hash, Array>]
      attr_reader :keys

      # Rule status
      #
      # @return [Status]
      attr_reader :status
      alias state status
      alias outcome status

      # Keys that prevented the rule from being checked
      #
      # @return [Array<Symbol, String, Hash, Array>]
      attr_reader :blocked_by

      # Paths that prevented the rule from being checked
      #
      # @return [Array<Array>]
      attr_reader :blocking_paths

      # Raw failures returned by the rule
      #
      # @return [Array<Hash>]
      attr_reader :failures

      # Messages produced by the rule
      #
      # @return [Array<Message>]
      attr_reader :errors

      # @api private
      def initialize(
        rule:,
        index:,
        status:,
        blocked_by: EMPTY_ARRAY,
        blocking_paths: EMPTY_ARRAY,
        failures: EMPTY_ARRAY,
        errors: EMPTY_ARRAY
      )
        @rule = rule
        @index = index
        @keys = rule.keys
        @status = Status.new(status)
        @blocked_by = blocked_by
        @blocking_paths = blocking_paths
        @failures = failures
        @errors = errors
      end

      # Return the first key declared for the rule
      #
      # @return [Symbol, String, Hash, Array, nil]
      def key_name
        keys.first
      end
      alias key key_name
      alias name key_name
      alias rule_name key_name

      # Return the path for the first key declared for the rule
      #
      # @return [Array]
      def path
        key_name.nil? ? ROOT_PATH : Schema::Path[key_name].to_a
      end
      alias paths path

      # Check whether the rule was evaluated
      #
      # @return [Boolean]
      def checked?
        status.checked?
      end
      alias ran? checked?

      # Check whether the rule was not evaluated because a dependency failed
      #
      # @return [Boolean]
      def not_checked?
        status.not_checked?
      end
      alias unchecked? not_checked?
      alias skipped? not_checked?
      alias not_run? not_checked?

      # Check whether the rule was evaluated and passed
      #
      # @return [Boolean]
      def passed?
        status.passed?
      end
      alias success? passed?
      alias ok? passed?

      # Check whether the rule was evaluated and failed
      #
      # @return [Boolean]
      def failed?
        status.failed?
      end
      alias failure? failed?
      alias error? failed?

      # Check whether the rule was blocked from running
      #
      # @return [Boolean]
      def blocked?
        not_checked?
      end

      # Human-readable reason for a blocked rule
      #
      # @return [Symbol, nil]
      def reason
        :schema_error if blocked?
      end

      # Return the declared keys as the rule's dependencies
      #
      # @return [Array]
      def dependencies
        keys
      end

      # Return keys that blocked the rule
      #
      # @return [Array]
      def blocking_keys
        blocked_by
      end
      alias blocked_by_keys blocking_keys
      alias blocked_keys blocking_keys
      alias blockers blocking_keys

      # Return failure messages as strings
      #
      # @return [Array<String>]
      def error_messages
        errors.map do |error|
          error.respond_to?(:evaluate) ? error.evaluate.to_s : error.to_s
        end
      end
      alias messages error_messages

      # Check whether this result has the provided key
      #
      # @api private
      def matches_key?(other)
        return keys.empty? if other.nil?

        other_path = Schema::Path[other].to_a

        keys.any? do |key|
          key.equal?(other) || Schema::Path[key].to_a == other_path
        end
      end

      # Read a detail value using hash-like access
      #
      # @param key [Symbol, String]
      #
      # @return [Object, nil]
      #
      # @api public
      def [](key)
        key = key.to_sym if key.is_a?(::String)
        value = attribute_for(key)
        value.equal?(UNDEFINED) ? nil : value
      end

      # @api public
      def fetch(key, *args, &block)
        value = self[key]
        return value unless value.nil?
        return block.(key) if block
        return args.first unless args.empty?

        raise ::KeyError, "key not found: #{key.inspect}"
      end

      # @api public
      def key?(key)
        !self[key].nil?
      end
      alias has_key? key?

      # @return [Hash]
      def to_h
        hash = DetailHash.new
        hash[:index] = index
        hash[:key] = key_name
        hash[:path] = path
        hash[:keys] = keys
        hash[:dependencies] = dependencies
        hash[:status] = status
        hash[:checked] = checked?
        hash[:reason] = reason if blocked?
        hash[:blocked_by] = blocked_by unless blocked_by.empty?
        hash[:blocking_paths] = blocking_paths unless blocking_paths.empty?
        hash[:errors] = error_messages unless errors.empty?
        hash
      end
      alias to_hash to_h

      # @return [Array]
      def values
        to_h.values
      end

      # @return [Hash]
      def as_json(*)
        hash = DetailHash.new
        hash[:index] = index
        hash[:key] = key_name
        hash[:path] = path
        hash[:keys] = keys
        hash[:dependencies] = dependencies
        hash[:status] = status.value
        hash[:checked] = checked?
        hash[:reason] = reason if blocked?
        hash[:blocked_by] = blocked_by unless blocked_by.empty?
        hash[:blocking_paths] = blocking_paths unless blocking_paths.empty?
        hash[:errors] = error_messages unless errors.empty?
        hash
      end

      # @api private
      def ==(other)
        case other
        when RuleResult
          index == other.index &&
            keys == other.keys &&
            status == other.status &&
            blocked_by == other.blocked_by &&
            failures == other.failures
        when ::Hash
          matches_hash?(other)
        when ::Symbol, ::String
          status == other
        else
          false
        end
      end

      # @api private
      def inspect
        %(#<#{self.class} index=#{index} keys=#{keys.inspect} status=#{status.inspect}>)
      end

      private

      # @api private
      def matches_hash?(other)
        other.all? do |key, expected|
          actual = attribute_for(key)
          next false if actual.equal?(UNDEFINED)

          case key
          when :dependencies
            expected == keys || expected == blocked_by
          when :errors, :messages, :failures
            expected == errors || expected == error_messages || expected == failures
          else
          actual == expected
          end
        end
      end

      # @api private
      def attribute_for(key)
        case key
        when :rule, :definition then rule
        when :index, :position then index
        when :keys then keys
        when :key, :rule_name, :name then key_name
        when :path, :paths then path
        when :status, :state, :outcome then status
        when :blocked_by, :blocking_keys, :blocked_by_keys, :blocked_keys, :blockers
          blocked_by
        when :blocking_paths, :blocked_paths then blocking_paths
        when :dependencies then dependencies
        when :failures then failures
        when :errors then errors
        when :messages, :error_messages, :error then error_messages
        when :checked, :checked? then checked?
        when :passed, :passed?, :success, :success? then passed?
        when :failed, :failed?, :failure, :failure? then failed?
        when :blocked, :blocked? then blocked?
        when :reason then reason
        else UNDEFINED
        end
      end

      UNDEFINED = Object.new.freeze
    end
  end
end
