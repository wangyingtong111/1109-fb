# frozen_string_literal: true

module ISO3166
  module Historical
    # A replay session for one material bound to one published protocol. Two
    # sessions for two materials can live in the same process without sharing
    # readback state.
    class Replay
      attr_reader :protocol, :adopted_year, :records

      # @param registry [Registry]
      # @param protocol [Protocol]
      # @param adopted_year [Integer, String, nil] adoption year of the material
      def initialize(registry:, protocol:, adopted_year: nil)
        @registry = registry
        @protocol = protocol
        @adopted_year = adopted_year
        @records = {}
      end

      # @return [String]
      def protocol_identifier
        protocol.identifier
      end

      # Reads one line of the material. The protocol bound to this session is
      # always the one used for interpretation, regardless of later releases.
      #
      # @param literal [String, Symbol] code as it appeared on the material
      # @param date [Date, String, nil] real document date
      # @param confirm [Boolean] store an immutable readback when resolvable
      # @return [Resolution]
      def read(literal, date: nil, confirm: true)
        resolution = @registry.resolve(literal, protocol: protocol_identifier, date: date)
        store_readback(literal, resolution) if confirm
        resolution
      end

      # Reads and demands a single region.
      #
      # @return [HistoricalRegion]
      def read!(literal, date: nil, confirm: true)
        read(literal, date: date, confirm: confirm).resolve!
      end

      # @param literal [String, Symbol]
      # @return [ReplayRecord, nil] the stored readback for this literal
      def record(literal)
        @records[literal.to_s]
      end

      # @return [Array<ReplayRecord>]
      def readbacks
        @records.values
      end

      # The region identity confirmed when this material was first read.
      #
      # @param literal [String, Symbol]
      # @return [HistoricalRegion, nil]
      def confirmed_region(literal)
        record(literal)&.region
      end

      # The original literal and the normalized code, separately.
      #
      # @return [Array<Array(String, String)>]
      def code_pairs
        readbacks.map { |entry| [entry.literal, entry.canonical_code] }
      end

      # Refuses editing when the confirmed region has left the current view.
      #
      # @raise [RetiredRegionError]
      # @raise [UnresolvedMappingError]
      def assert_editable!(literal)
        entry = record(literal)
        raise UnresolvedMappingError, "no confirmed readback for #{literal.inspect}" unless entry

        entry.assert_editable!
      end

      private

      def store_readback(literal, resolution)
        @records[literal.to_s] = ReplayRecord.new(
          resolution: resolution,
          protocol: protocol_identifier,
          adopted_year: adopted_year
        )
      end
    end
  end
end
