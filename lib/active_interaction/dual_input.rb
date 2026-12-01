# frozen_string_literal: true

module ActiveInteraction
  # Holds a simple (whole) input together with the grouped fragments that
  # target the same attribute. Both representations are retained so a filter
  # can tell compatible duplicates apart from contradictory inputs instead of
  # silently letting one overwrite the other.
  #
  # @private
  class DualInput
    include Comparable

    # @return [Object] the value submitted through the simple input.
    attr_reader :value

    # @return [GroupedInput] the values submitted through the grouped inputs.
    attr_reader :grouped_input

    # @param value [Object]
    # @param grouped_input [GroupedInput]
    def initialize(value, grouped_input)
      @value = value
      @grouped_input = grouped_input
    end

    # Delegates to the grouped input so individual fragments (for example
    # `"1"` for the year) stay easy to read.
    def [](key)
      @grouped_input[key]
    end

    def <=>(other)
      return nil unless other.is_a?(self.class)

      [value, grouped_input] <=> [other.value, other.grouped_input]
    end

    def ==(other)
      other.is_a?(self.class) &&
        value == other.value &&
        grouped_input == other.grouped_input
    end

    alias eql? ==

    def inspect
      "#<#{self.class} value=#{value.inspect} grouped_input=#{grouped_input.inspect}>"
    end
  end
end
