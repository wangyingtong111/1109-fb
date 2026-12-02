# frozen_string_literal: true

module ISO3166
  module Historical
    # A published submission protocol with its own adoption date and a fully
    # independent mapping namespace. Reusing a literal or canonical code in
    # another protocol never rewrites data here.
    class Protocol
      attr_reader :identifier, :adopted_on

      # @param identifier [String, Symbol] stable protocol name (e.g. +"P1"+)
      # @param adopted_on [Date, String, nil] when the protocol was adopted
      def initialize(identifier:, adopted_on: nil)
        @identifier = identifier.to_s.dup.freeze
        @adopted_on = adopted_on.nil? ? nil : coerce_date(adopted_on)
        @mappings = Hash.new { |hash, key| hash[key] = [] }
        @regions = {}
      end

      # Registers that +literal+ pointed at +target+ during an interval.
      #
      # @param literal [String, Symbol] code as reported on the document
      # @param target [HistoricalRegion, String, Symbol] region or its canonical code
      # @param effective_on [Date, String, nil]
      # @param ineffective_on [Date, String, nil]
      # @param region_attrs [Hash] used when +target+ is a code (name, active, directory, ...)
      # @return [Mapping]
      def map(literal:, target:, effective_on: nil, ineffective_on: nil, **region_attrs)
        region = coerce_region(target, region_attrs)
        mapping = Mapping.new(
          literal: literal,
          region: region,
          interval: Interval.new(effective_on, ineffective_on)
        )
        @mappings[mapping.literal] << mapping
        mapping
      end

      # @return [Array<String>] the external literal codes known to this protocol
      def literals
        @mappings.keys
      end

      # @return [Array<HistoricalRegion>] every region identity declared here
      def regions
        @regions.values.uniq
      end

      # @param canonical_code [String, Symbol]
      # @return [HistoricalRegion, nil]
      def region(canonical_code)
        @regions[canonical_code.to_s]
      end

      # Marks a region as no longer available in the current view. Historical
      # mappings stay readable; editing attempts are rejected.
      #
      # @return [HistoricalRegion]
      def retire(canonical_code)
        region = fetch_region(canonical_code)
        region.retire!
        region
      end

      # @param literal [String, Symbol]
      # @param date [Date, nil] when +nil+, every mapping for the literal is returned
      # @return [Array<Mapping>]
      def mappings_for(literal, date = nil)
        mappings = @mappings[literal.to_s]
        return mappings if date.nil?

        date = coerce_date(date)
        mappings.select { |mapping| mapping.effective_on?(date) }
      end

      # Builds resolution candidates restricted to this protocol.
      #
      # @return [Array<Resolution::Candidate>]
      def candidates_for(literal, date = nil)
        mappings_for(literal, date).map do |mapping|
          Resolution::Candidate.new(protocol: identifier, mapping: mapping)
        end
      end

      # Reverse interpretation: every literal that ever pointed at a region.
      #
      # @param canonical_code [String, Symbol]
      # @return [Array<Mapping>]
      def reverse_lookup(canonical_code)
        code = canonical_code.to_s
        @mappings.values.flatten.select { |mapping| mapping.region.canonical_code == code }
      end

      # Same-literal mappings that coexist while pointing at different regions.
      #
      # @return [Array<Hash>]
      def ambiguities
        @mappings.values.flat_map do |mappings|
          mappings.combination(2).filter_map do |first, second|
            overlap = first.conflicting_interval(second)
            next unless overlap

            {
              literal: first.literal,
              interval: overlap,
              mappings: [first, second],
              regions: [first.region, second.region]
            }
          end
        end
      end

      private

      # :reek:ManualDispatch
      def coerce_region(target, region_attrs)
        return target if target.is_a?(HistoricalRegion)

        code = target.to_s
        @regions[code] ||= HistoricalRegion.new(canonical_code: code, **region_attrs)
      end

      def fetch_region(canonical_code)
        @regions.fetch(canonical_code.to_s) do
          raise KeyError, "unknown region #{canonical_code.inspect} in protocol #{identifier.inspect}"
        end
      end

      # :reek:UtilityFunction
      def coerce_date(value)
        return value if value.is_a?(Date)

        Date.parse(value.to_s)
      end
    end
  end
end
