# frozen_string_literal: true

module Liquid
  class RangeSlice
    attr_reader :length

    def initialize(range, from, to, resource_limits)
      range_length = range.end - range.begin
      range_length += 1 unless range.exclude_end?
      range_length = 0 if range_length.negative?

      start = [from, 0].max
      finish = [to || range_length, range_length].min

      @first = range.begin + start
      @length = [finish - start, 0].max
      @direction = 1
      @resource_limits = resource_limits
    end

    def empty?
      @length.zero?
    end

    def each
      return enum_for(:each) unless block_given?

      value = @first
      @length.times do
        @resource_limits.increment_render_score(1)
        yield value
        value += @direction
      end
    end

    def reverse!
      unless empty?
        @first += @direction * (@length - 1)
        @direction = -@direction
      end
      self
    end

    # Returns a new RangeSlice with the first +count+ traversed items removed,
    # preserving the current traversal direction (set via #reverse!).
    def slice(count)
      count = 0 if count.negative?
      remaining = @length - count
      remaining = 0 if remaining.negative?

      RangeSlice.allocate.tap do |slice|
        slice.instance_variable_set(:@first, @first + @direction * [count, @length].min)
        slice.instance_variable_set(:@length, remaining)
        slice.instance_variable_set(:@direction, @direction)
        slice.instance_variable_set(:@resource_limits, @resource_limits)
      end
    end
  end
end
