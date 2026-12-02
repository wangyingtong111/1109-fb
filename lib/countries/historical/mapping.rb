# frozen_string_literal: true

module ISO3166
  module Historical
    # One historical entry: an external literal code that pointed at one real
    # region during an effective interval.
    class Mapping
      attr_reader :literal, :region, :interval

      # @param literal [String, Symbol] the code exactly as it was reported
      # @param region [HistoricalRegion] the region the literal resolved to
      # @param interval [Interval] when this mapping was in force
      def initialize(literal:, region:, interval: Interval.new)
        @literal = literal.to_s.dup.freeze
        @region = region
        @interval = interval
        freeze
      end

      # @param date [Date, nil]
      # @return [Boolean] whether the mapping was effective on the date
      def effective_on?(date)
        interval.cover?(date)
      end

      # @param other [Mapping]
      # @return [Boolean] whether two mappings of the same literal coexist
      def conflicts_with?(other)
        literal == other.literal &&
          region != other.region &&
          interval.overlap?(other.interval)
      end

      # @param other [Mapping]
      # @return [Interval, nil] the overlapping portion of two conflicting mappings
      def conflicting_interval(other)
        return nil unless conflicts_with?(other)

        interval.intersection(other.interval)
      end

      def ==(other)
        other.is_a?(self.class) &&
          literal == other.literal &&
          region == other.region &&
          interval == other.interval
      end
      alias eql? ==

      def hash
        [self.class, literal, region, interval].hash
      end
    end
  end
end
