# frozen_string_literal: true

class Money
  class Allocation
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
    # @param bounds [Array, nil] Optional per-part integer limits, aligned with
    #   +parts+. Each element is +nil+ (unbounded), an Integer (the maximum for
    #   that part), or a +{ min:, max: }+ Hash (+nil+ means no such limit).
    #
    # @return [Array<Numeric>] An array containing the allocated amounts.
    # @raise [ArgumentError] If parts is empty or not provided.
    # @raise [ArgumentError] If bounds are given for a numeric number of parts.
    # @raise [RuntimeError] If the bounds cannot hold the full amount.
    def self.generate(amount, parts, decimal_cutoff = true, bounds: nil)
      parts =
        if parts.is_a?(Numeric)
          raise ArgumentError, "bounds require an array of parts" if bounds

          Array.new(parts, 1)
        elsif parts.all?(&:zero?)
          Array.new(parts.count, 1)
        else
          parts.dup
        end

      raise ArgumentError, "need at least one part" if parts.empty?

      if [amount, *parts].any? { |i| i.is_a?(BigDecimal) || i.is_a?(Float) || i.is_a?(Rational) }
        amount = convert_to_big_decimal(amount)
        parts.map! { |p| convert_to_big_decimal(p) }
      end

      return allocate_with_bounds(amount, parts, decimal_cutoff, bounds) if bounds

      proportional_split(amount, parts, decimal_cutoff)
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

    # Allocates +amount+ while honouring per-part minimum and maximum limits.
    #
    # Starts from the weight-based allocation, then pins any part that breaks a
    # limit to its floor or ceiling and rebalances the resulting overflow or
    # shortfall across the parts still free to move. Overflow therefore spills
    # into other parts with capacity; when none remains, the bounds cannot hold
    # the total.
    #
    # @return [Array<Numeric>]
    # @raise [RuntimeError] If the minimums exceed the amount or the maximums
    #   cannot hold the full amount.
    def self.allocate_with_bounds(amount, parts, decimal_cutoff, bounds)
      raise "negative amounts cannot be bounded" if amount.negative?

      minimums, maximums = normalize_bounds(bounds, parts.count)

      raise "minimum allocation exceeds amount" if minimums.compact.sum > amount
      total_capacity = maximums.include?(nil) ? nil : maximums.sum
      raise "insufficient capacity for allocation" if total_capacity && total_capacity < amount
      maximums.each_with_index do |maximum, index|
        if maximum && (minimums[index] || 0) > maximum
          raise "minimum allocation exceeds maximum"
        end
      end

      # Start from the unconstrained proportional allocation so the relative
      # weights stay intact wherever the limits do not interfere.
      result = proportional_split(amount, parts.dup, decimal_cutoff)
      fixed = Array.new(parts.count, false)

      # Pin parts that violate a hard limit and rebalance the imbalance across the
      # parts still free to move, repeating until every part satisfies its bounds.
      loop do
        violator = parts.each_index.find do |index|
          !fixed[index] && violates_bounds?(result[index], minimums[index], maximums[index])
        end

        break unless violator

        target_value = clamped_value(result[violator], minimums[violator], maximums[violator])
        imbalance = result[violator] - target_value
        result[violator] = target_value
        fixed[violator] = true

        redistribute!(result, parts, fixed, maximums, imbalance, decimal_cutoff)
      end

      result
    end

    # The original weight-based allocation, kept separate so the bounded flow can
    # reuse it once every part is free of limits.
    def self.proportional_split(amount, parts, decimal_cutoff)
      result = []
      remaining_amount = amount
      round_to_whole = decimal_cutoff.is_a?(TrueClass)
      round_to_precision = decimal_cutoff.is_a?(Integer)

      parts_sum = parts.sum

      until parts.empty?
        part = parts.pop

        current_split = 0
        if parts_sum > 0
          current_split = remaining_amount * part / parts_sum
          current_split =
            if round_to_whole
              current_split.truncate
            elsif round_to_precision
              current_split.round(decimal_cutoff)
            else
              current_split
            end
        end

        result.unshift current_split
        remaining_amount -= current_split
        parts_sum -= part
      end

      result
    end

    def self.normalize_bounds(bounds, count)
      minimums = Array.new(count)
      maximums = Array.new(count)

      bounds.each_with_index do |bound, index|
        next if index >= count

        if bound.is_a?(Hash)
          minimums[index] = bound[:min]
          maximums[index] = bound[:max]
        else
          maximums[index] = bound
        end
      end

      [minimums, maximums]
    end

    def self.violates_bounds?(value, minimum, maximum)
      (minimum && value < minimum) || (maximum && value > maximum)
    end

    def self.clamped_value(value, minimum, maximum)
      value = [value, minimum].max if minimum
      value = [value, maximum].min if maximum
      value
    end

    # Moves +imbalance+ units between the still-open parts. A positive imbalance
    # is overflow that must be absorbed by other parts; a negative one is a
    # shortfall that must be taken back from other parts.
    def self.redistribute!(result, parts, fixed, maximums, imbalance, decimal_cutoff)
      open = parts.each_index.reject do |index|
        fixed[index] || parts[index] <= 0 ||
          (imbalance.positive? && maximums[index] && result[index] >= maximums[index]) ||
          (imbalance.negative? && result[index] <= 0)
      end

      weight_sum = open.sum { |index| parts[index] }
      raise "insufficient capacity for allocation" if open.empty? || weight_sum.zero?

      moved = 0
      open.each do |index|
        share = apply_cutoff(imbalance.abs * parts[index] / weight_sum, decimal_cutoff)

        if imbalance.positive?
          room = maximums[index].nil? ? share : [share, maximums[index] - result[index]].min
          result[index] += room
          moved += room
        else
          take = [share, result[index]].min
          result[index] -= take
          moved -= take
        end
      end

      handle_remainder!(result, open, maximums, imbalance - moved, decimal_cutoff)
    end

    def self.handle_remainder!(result, open, maximums, leftover, decimal_cutoff)
      return if leftover.zero?

      unit = smallest_unit(decimal_cutoff)

      if leftover.positive?
        while leftover >= unit
          target = open.find { |index| maximums[index].nil? || result[index] + unit <= maximums[index] }
          raise "insufficient capacity for allocation" unless target

          result[target] += unit
          leftover -= unit
        end
      else
        outstanding = leftover.abs

        while outstanding >= unit
          target = open.find { |index| result[index] >= unit }
          raise "insufficient capacity for allocation" unless target

          result[target] -= unit
          outstanding -= unit
        end
      end
    end

    def self.smallest_unit(decimal_cutoff)
      decimal_cutoff.is_a?(Integer) ? 10**(-decimal_cutoff) : 1
    end

    def self.apply_cutoff(value, decimal_cutoff)
      if decimal_cutoff.is_a?(TrueClass)
        value.truncate
      elsif decimal_cutoff.is_a?(Integer)
        value.round(decimal_cutoff)
      else
        value
      end
    end

    private_class_method :proportional_split, :allocate_with_bounds, :normalize_bounds,
      :smallest_unit, :apply_cutoff, :violates_bounds?,
      :clamped_value, :redistribute!, :handle_remainder!
  end
end
