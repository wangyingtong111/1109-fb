# frozen_string_literal: true

module ISO3166
  module Historical
    # The outcome of replaying one reported literal. Never guesses: when the
    # evidence is missing or contradictory it carries candidates and the
    # affected intervals instead of silently picking the newest mapping.
    class Resolution
      # One possible interpretation of the literal at the document date.
      Candidate = Struct.new(:protocol, :mapping, keyword_init: true) do
        def region
          mapping.region
        end

        def interval
          mapping.interval
        end
      end

      attr_reader :literal, :date, :protocol, :candidates

      # @param literal [String] the code as originally reported
      # @param date [Date, nil] the document/observation date, if known
      # @param protocol [String, Symbol, nil] the explicitly declared protocol
      # @param candidates [Array<Candidate>] mappings that fit the evidence
      def initialize(literal:, date: nil, protocol: nil, candidates: [])
        @literal = literal.to_s.dup.freeze
        @date = date
        @protocol = protocol
        @candidates = candidates.dup.freeze
        freeze
      end

      # @return [Symbol] +:resolved+, +:ambiguous+ or +:not_found+
      def status
        return :resolved if candidates.one?
        return :ambiguous if candidates.length > 1

        :not_found
      end

      def resolved?
        status == :resolved
      end

      def ambiguous?
        status == :ambiguous
      end

      def not_found?
        status == :not_found
      end

      # @return [HistoricalRegion, nil] the single region when the evidence is unique
      def region
        candidates.first&.region
      end

      # @return [Array<HistoricalRegion>] every region still compatible with the real evidence
      def candidate_regions
        candidates.map(&:region)
      end

      # @return [Array<Hash>] intervals where the same literal points at more than one region
      def ambiguous_intervals
        return [] unless ambiguous?

        candidates.combination(2).filter_map do |first, second|
          overlap = first.interval.intersection(second.interval)
          next unless overlap

          {
            interval: overlap,
            protocols: [first.protocol, second.protocol].uniq,
            regions: [first.region, second.region]
          }
        end
      end

      # @return [HistoricalRegion] the uniquely resolved region
      # @raise [AmbiguousMappingError] when several regions fit
      # @raise [UnresolvedMappingError] when no mapping fits
      def resolve!
        raise AmbiguousMappingError, message if ambiguous?
        raise UnresolvedMappingError, message if not_found?

        region
      end

      # Human-readable explanation used by previews and error messages.
      def message
        case status
        when :resolved
          "#{literal.inspect} resolves to #{region} via #{protocol_label(candidates.first.protocol)}"
        when :ambiguous
          "#{literal.inspect} is ambiguous on #{date || 'an unknown date'}: " \
            "#{candidate_regions.map(&:to_s).join(', ')}"
        else
          "#{literal.inspect} cannot be resolved on #{date || 'an unknown date'}; no mapping fits"
        end
      end

      private

      # :reek:UtilityFunction
      def protocol_label(identifier)
        identifier ? "protocol #{identifier}" : 'an undeclared protocol'
      end
    end

    # Raised when one literal points at multiple regions for the same date.
    class AmbiguousMappingError < StandardError; end

    # Raised when no historical mapping can explain the literal.
    class UnresolvedMappingError < StandardError; end
  end
end
