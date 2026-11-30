# frozen_string_literal: true

require "money/money/allocation_result"

class Money
  class Allocation
    MODES = [:input_order, :largest_remainder].freeze
    MODE_ALIASES = {
      input_order: :input_order,
      sequential: :input_order,
      largest_remainder: :largest_remainder,
      largest_actual_remainder: :largest_remainder,
    }.freeze

    # Allocates a specified amount into parts based on their proportions or distributes
    # it evenly when the number of parts is specified numerically.
    #
    # The total of the allocated amounts will always equal the original amount.
    #
    # The parts can be specified as:
    #   Numeric — performs the split between a given number of parties evenly
    #   Array<Numeric> — allocates the amounts proportionally to the given array
    #
    # @param amount [Numeric] The total amount to be allocated.
    # @param parts [Numeric, Array<Numeric>] Number of parts to split into or an array (proportions for allocation)
    # @param decimal_cutoff [Boolean, Integer] Controls per-split precision:
    #   - When true, splits are truncated to whole amounts.
    #   - When an Integer N, splits are rounded to N decimal places.
    #   - When false or nil, no rounding/truncation is applied.
    #   Defaults to true (whole amounts).
    # @param mode [Symbol, String] The allocation mode:
    #   - +:input_order+ (default) applies the existing sequential remainder
    #     behavior, assigning leftovers according to the input order.
    #   - +:largest_remainder+ gives each row its exact proportional share,
    #     assigns whole units, then gives the remaining units to the largest
    #     exact fractional remainders. Ties retain the caller's input order.
    #   Zero-weight rows never receive a remainder adjustment.
    # @param with_receipt [Boolean] Return a {Money::Allocation::Result} with
    #   per-row audit records instead of an array of amounts.
    #
    # @return [Array<Numeric>] An array containing the allocated amounts.
    # @return [Money::Allocation::Result] When +with_receipt+ is true.
    # @raise [ArgumentError] If parts is empty or not provided.
    def self.generate(
      amount,
      parts,
      decimal_cutoff = true,
      allocation_mode = :input_order,
      mode: nil,
      with_receipt: false
    )
      if decimal_cutoff.is_a?(Symbol) || decimal_cutoff.is_a?(String)
        allocation_mode = decimal_cutoff
        decimal_cutoff = true
      end

      mode = normalize_mode(mode || allocation_mode)
      parts = normalize_parts(parts, mode)

      result =
        if mode == :largest_remainder
          generate_largest_remainder_result(amount, parts)
        else
          generate_input_order(amount, parts, decimal_cutoff)
        end

      with_receipt ? result : result.amounts
    end

    # Returns a receipt for the allocation. See {generate} for supported modes.
    def self.generate_with_receipt(amount, parts, decimal_cutoff = true, mode: :input_order)
      generate(amount, parts, decimal_cutoff, mode, with_receipt: true)
    end

    # Allocates using the largest exact fractional remainders.
    def self.generate_largest_remainder(amount, parts, decimal_cutoff = true, with_receipt: false)
      generate(amount, parts, decimal_cutoff, :largest_remainder, with_receipt: with_receipt)
    end

    def self.generate_input_order(amount, parts, decimal_cutoff)
      source_weights = parts.map { |part| exact_number(part) }
      amount, parts = convert_input_order_values(amount, parts)
      entries = input_order_entries(amount, parts, source_weights, decimal_cutoff)

      Result.new(amount: amount, weights: source_weights, mode: :input_order, entries: entries)
    end

    def self.input_order_entries(amount, parts, source_weights, decimal_cutoff)
      result = []
      remaining_amount = amount
      parts_sum = parts.sum

      parts.each_with_index.to_a.reverse_each do |part, index|
        current_split = 0
        exact_split = 0
        if parts_sum > 0
          current_split = round_input_order_split(remaining_amount * part / parts_sum, decimal_cutoff)
          exact_split = exact_number(remaining_amount) * source_weights[index] / exact_number(parts_sum)
        end

        exact_split = exact_number(exact_split)
        current_split_value = exact_number(current_split)
        result.unshift Entry.new(
          index: index,
          weight: source_weights[index],
          share: exact_split,
          base: current_split,
          remainder: exact_split - current_split_value,
          amount: current_split,
        )
        remaining_amount -= current_split
        parts_sum -= part
      end

      result
    end

    def self.generate_largest_remainder_result(amount, parts)
      exact_amount = exact_number(amount)
      unless exact_amount.denominator == 1
        raise ArgumentError, "largest remainder allocation requires a whole number of currency subunits"
      end

      weights = parts.map { |part| exact_number(part) }
      if weights.any?(&:negative?)
        raise ArgumentError, "allocation weights must be non-negative"
      end

      total_weight = weights.sum
      if total_weight.zero?
        if exact_amount.zero?
          return zero_weight_result(amount, weights)
        end

        raise ArgumentError, "at least one allocation weight must be positive"
      end

      total = exact_amount.abs.to_i
      rows = largest_remainder_rows(weights, total_weight, total)
      adjusted_indexes = adjusted_row_indexes(rows, total - rows.sum { |row| row[3] })
      sign = exact_amount.negative? ? -1 : 1
      entries = signed_entries(rows, adjusted_indexes, sign)

      Result.new(amount: amount, weights: weights, mode: :largest_remainder, entries: entries)
    end

    def self.largest_remainder_rows(weights, total_weight, total)
      weights.each_with_index.map do |weight, index|
        share = total * weight / total_weight
        base = share.floor
        [index, weight, share, base, share - base]
      end
    end

    def self.adjusted_row_indexes(rows, leftover)
      rows
        .select { |row| row[1].positive? }
        .sort_by { |row| [-row[4], row[0]] }
        .first(leftover)
        .to_h { |row| [row[0], true] }
    end

    def self.signed_entries(rows, adjusted_indexes, sign)
      rows.map do |index, weight, share, base, remainder|
        units = adjusted_indexes.key?(index) ? 1 : 0
        Entry.new(
          index: index,
          weight: weight,
          share: sign * share,
          base: sign * base,
          remainder: remainder,
          adjustment: sign * units,
          amount: sign * (base + units),
        )
      end
    end

    def self.zero_weight_result(amount, weights)
      entries = weights.each_with_index.map do |weight, index|
        Entry.new(index: index, weight: weight, share: 0, base: 0, remainder: 0, amount: 0)
      end

      Result.new(amount: amount, weights: weights, mode: :largest_remainder, entries: entries)
    end

    def self.convert_input_order_values(amount, parts)
      values = [amount, *parts]
      return [amount, parts] unless values.any? { |value| value.is_a?(BigDecimal) || value.is_a?(Float) || value.is_a?(Rational) }

      [convert_to_big_decimal(amount), parts.map { |part| convert_to_big_decimal(part) }]
    end

    def self.round_input_order_split(value, decimal_cutoff)
      if decimal_cutoff.is_a?(TrueClass)
        value.truncate
      elsif decimal_cutoff.is_a?(Integer)
        value.round(decimal_cutoff)
      else
        value
      end
    end

    def self.normalize_parts(parts, mode)
      if parts.is_a?(Numeric)
        unless parts.is_a?(Integer) && parts.positive?
          raise ArgumentError, "need at least one part"
        end

        Array.new(parts, 1)
      elsif parts.is_a?(Array)
        raise ArgumentError, "need at least one part" if parts.empty?

        if mode == :input_order && parts.all?(&:zero?)
          Array.new(parts.count, 1)
        else
          parts.dup
        end
      else
        raise ArgumentError, "parts must be a number or an array of numbers"
      end
    end

    def self.normalize_mode(mode)
      key = mode.respond_to?(:to_sym) ? mode.to_sym : mode
      MODE_ALIASES.fetch(key) do
        raise ArgumentError, "unknown allocation mode: #{mode.inspect}"
      end
    end

    def self.exact_number(number)
      case number
      when Rational
        number
      when Integer
        Rational(number, 1)
      when BigDecimal
        number.to_r
      when Float
        raise ArgumentError, "allocation values must be finite" unless number.finite?

        BigDecimal(number.to_s).to_r
      else
        unless number.is_a?(Numeric)
          raise ArgumentError, "allocation values must be numbers"
        end

        number.to_r
      end
    end

    # Converts a given number to BigDecimal.
    # This method supports inputs of BigDecimal, Rational, and other numeric types by ensuring they are all returned
    # as BigDecimal instances for consistent handling.
    #
    # @param number [Numeric, BigDecimal, Rational] The number to convert.
    # @return [BigDecimal] The converted number as a BigDecimal.
    def self.convert_to_big_decimal(number)
      if number.is_a? BigDecimal
        number
      elsif number.is_a? Rational
        number.to_d(Money.conversion_precision)
      else
        BigDecimal(number.to_s)
      end
    end

    private_class_method :generate_input_order,
                         :generate_largest_remainder_result,
                         :input_order_entries,
                         :largest_remainder_rows,
                         :adjusted_row_indexes,
                         :signed_entries,
                         :zero_weight_result,
                         :convert_input_order_values,
                         :round_input_order_split,
                         :normalize_parts,
                         :normalize_mode,
                         :exact_number
  end
end
