# frozen_string_literal: true

module ISO3166
  module Historical
    # Holds every published protocol and replays literals against the mapping
    # that was actually in force at document time. It is deliberately separate
    # from {ISO3166::Data}: the current-version cache keeps serving the normal
    # country entries while historical reads go through here.
    class Registry
      def initialize
        @protocols = {}
        @mutex = Mutex.new
      end

      # Registers a new protocol version. Passing an existing identifier returns
      # the same protocol so repeated calls stay idempotent.
      #
      # @param identifier [String, Symbol]
      # @param adopted_on [Date, String, nil]
      # @return [Protocol]
      def register_protocol(identifier, adopted_on: nil)
        synchronized do
          @protocols[identifier.to_s] ||= Protocol.new(identifier: identifier, adopted_on: adopted_on)
        end
      end

      # @param identifier [String, Symbol]
      # @return [Protocol]
      # @raise [KeyError] when the protocol was never published
      def protocol(identifier)
        @protocols.fetch(identifier.to_s) do
          raise KeyError, "unknown historical protocol #{identifier.inspect}"
        end
      end

      # @return [Array<Protocol>] protocols in declaration order
      def protocols
        @protocols.values
      end

      # @return [Array<String>]
      def protocol_identifiers
        @protocols.keys
      end

      # Replays one reported literal. An explicit protocol always wins; without
      # one, only the document date is used to collect candidates — the newest
      # protocol is never assumed.
      #
      # @param literal [String, Symbol]
      # @param protocol [String, Symbol, nil] explicitly declared protocol
      # @param date [Date, String, nil] real document/observation date
      # @return [Resolution]
      def resolve(literal, protocol: nil, date: nil)
        date = coerce_date(date)
        candidates = collect_candidates(literal, protocol, date)
        Resolution.new(literal: literal, date: date, protocol: protocol&.to_s, candidates: candidates)
      end

      # Reverse interpretation across every published protocol: where did this
      # canonical code ever appear, and under which literal?
      #
      # @param canonical_code [String, Symbol]
      # @param protocol [String, Symbol, nil] restrict to one protocol
      # @return [Array<Hash>]
      def reverse_lookup(canonical_code, protocol: nil)
        entries = protocol ? [self.protocol(protocol)] : protocols
        entries.flat_map do |entry|
          entry.reverse_lookup(canonical_code).map do |mapping|
            { protocol: entry.identifier, mapping: mapping }
          end
        end
      end

      # Every same-period collision inside or across protocols. Published
      # protocols remain readable; collisions are reported rather than erased.
      #
      # @return [Array<Hash>]
      def ambiguities
        protocols.flat_map do |entry|
          entry.ambiguities.map { |issue| issue.merge(protocol: entry.identifier) }
        end
      end

      # Opens a replay session bound to one protocol. Each session keeps its own
      # readback state, so two business materials can be replayed side by side.
      #
      # @param protocol [String, Symbol, Protocol]
      # @param adopted_year [Integer, String, nil] adoption year recorded on the material
      # @return [Replay]
      def replay(protocol:, adopted_year: nil)
        entry = protocol.is_a?(Protocol) ? protocol : self.protocol(protocol)
        Replay.new(registry: self, protocol: entry, adopted_year: adopted_year)
      end

      # Builds an importer/previewer for a batch of mapping rows.
      #
      # @return [Import]
      def import(rows = [])
        Import.new(registry: self, rows: rows)
      end

      def reset
        synchronized do
          @protocols = {}
        end
      end

      private

      def collect_candidates(literal, protocol, date)
        return protocol(protocol).candidates_for(literal, date) if protocol
        return [] unless date

        protocols.flat_map { |entry| entry.candidates_for(literal, date) }
      end

      def synchronized(&)
        @mutex.synchronize(&)
      end

      # :reek:UtilityFunction
      def coerce_date(value)
        return nil if value.nil?
        return value if value.is_a?(Date)

        Date.parse(value.to_s)
      end
    end
  end
end
