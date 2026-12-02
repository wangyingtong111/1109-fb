# frozen_string_literal: true

module ISO3166
  module Historical
    # One confirmed readback. It stores both the literal code exactly as it
    # appeared on the original material and the normalized identity resolved at
    # confirmation time, so later protocol releases cannot rewrite history.
    class ReplayRecord
      attr_reader :literal, :canonical_code, :region, :protocol, :adopted_year, :date, :resolution

      # @param resolution [Resolution]
      # @param protocol [String] the protocol identifier actually used
      # @param adopted_year [Integer, String, nil] adoption year declared on the material
      def initialize(resolution:, protocol:, adopted_year: nil)
        @resolution = resolution
        @literal = resolution.literal
        @region = resolution.region
        @canonical_code = region&.canonical_code
        @protocol = protocol
        @adopted_year = adopted_year
        @date = resolution.date
        freeze
      end

      def resolved?
        !region.nil?
      end

      # @return [Boolean] whether the confirmed region still has catalog info
      def directory?
        region&.directory? || false
      end

      # @return [Hash, nil] the directory snapshot captured at confirmation time
      def directory
        region&.directory
      end

      # @return [Boolean] whether the region remains usable in the current view
      def editable?
        region ? region.current? : false
      end

      # Raises when a confirmed region has left the current view.
      #
      # @raise [RetiredRegionError]
      # @raise [UnresolvedMappingError]
      def assert_editable!
        raise UnresolvedMappingError, resolution.message unless resolved?

        region.assert_editable!
      end

      def to_h
        {
          literal: literal,
          canonical_code: canonical_code,
          protocol: protocol,
          adopted_year: adopted_year,
          date: date,
          region: region&.to_h
        }
      end
    end
  end
end
