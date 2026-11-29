# frozen_string_literal: true

require "dry/validation/constants"
require "dry/validation/rule_result"

module Dry
  module Validation
    # Collection of rule results
    #
    # @api public
    class RuleResults < ::Array
      # @api private
      def initialize(entries = EMPTY_ARRAY)
        super(entries)
      end

      # Read a result by index or key
      #
      # @param key [Integer, Range, Symbol, String, Hash, Array]
      #
      # @return [RuleResult, Array<RuleResult>, nil]
      def [](key, *rest)
        return super if rest.any? || key.is_a?(::Integer) || key.is_a?(::Range)

        find_by_key(key)
      end

      # Find the first result for a key path
      #
      # @api public
      def find_by_key(key)
        find { |result| result.matches_key?(key) }
      end
      alias for find_by_key

      # Find all results for a key path
      #
      # @api public
      def all_for_key(key)
        select { |result| result.matches_key?(key) }
      end

      # @return [Array<RuleResult>]
      def checked
        select(&:checked?)
      end

      # @return [Array<RuleResult>]
      def not_checked
        select(&:not_checked?)
      end
      alias unchecked not_checked
      alias skipped not_checked

      # @return [Array<RuleResult>]
      def passed
        select(&:passed?)
      end

      # @return [Array<RuleResult>]
      def failed
        select(&:failed?)
      end

      # Return rule key names
      #
      # @return [Array]
      def keys
        map(&:key_name)
      end

      # Return rule statuses
      #
      # @return [Array<RuleResult::Status>]
      def values
        map(&:status)
      end

      # Return statuses keyed by the first declared rule key
      #
      # @return [Hash]
      def statuses
        each_with_object({}) do |result, hash|
          hash[result.key_name] = result.status
        end
      end

      # Return detailed results as hashes
      #
      # @return [Array<Hash>]
      def to_h
        map(&:to_h)
      end

      # @return [Array<Hash>]
      def as_json(*)
        map(&:as_json)
      end
    end
  end
end
