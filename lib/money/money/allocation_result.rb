# frozen_string_literal: true

class Money
  class Allocation
    # A single row in an allocation result.
    #
    # +index+ is the row's position in the caller-provided input. +share+ is the
    # exact proportional share, +base+ is the whole-unit amount before the
    # largest-remainder adjustment, and +remainder+ is the exact fractional part
    # used to rank adjustments. For negative allocations, +base+ and
    # +adjustment+ are signed, while +remainder+ remains a positive magnitude.
    class Entry
      attr_reader :index, :weight, :share, :base, :remainder, :adjustment, :amount

      def initialize(index:, weight:, share: nil, base:, remainder: 0, adjustment: 0, amount: nil)
        @index = index
        @weight = weight
        @share = share
        @base = base
        @remainder = remainder
        @adjustment = adjustment
        @amount = amount.nil? ? base : amount
        freeze
      end

      alias exact_share share
      alias quota share
      alias base_amount base
      alias allocated amount
      alias position index
      alias input_index index
      alias units adjustment

      def fractional
        amount.respond_to?(:fractional) ? amount.fractional : amount
      end

      def adjusted?
        !adjustment.zero?
      end

      def remainder_numerator
        remainder.numerator
      end

      def remainder_denominator
        remainder.denominator
      end

      def to_h
        {
          index: index,
          weight: weight,
          share: share,
          base: base,
          remainder: remainder,
          adjustment: adjustment,
          amount: amount,
        }
      end
    end

    # The allocations plus the records needed to audit or reproduce them.
    class Result
      include Enumerable

      attr_reader :amount, :weights, :weight_total, :mode, :entries, :currency

      def initialize(amount:, weights:, mode:, entries:, currency: nil)
        @amount = amount
        @weights = weights.freeze
        @weight_total = weights.sum
        @mode = mode
        @entries = entries.freeze
        @currency = currency
        freeze
      end

      def amounts
        entries.map(&:amount)
      end

      alias allocations amounts
      alias parts amounts

      def each(&block)
        amounts.each(&block)
      end

      def [](*args)
        amounts[*args]
      end

      def size
        entries.size
      end

      alias length size

      def sum(initial = 0)
        amounts.sum(initial)
      end

      def total
        amounts.sum
      end

      def adjustments
        entries.select(&:adjusted?)
      end

      alias rounding_records adjustments
      alias rounding adjustments
      alias records entries

      def remainder_records
        entries.select { |entry| entry.remainder > 0 }
      end

      def receipt
        entries
      end

      def to_a
        amounts
      end
    end
  end
end
