# frozen_string_literal: true

class Money
  module Bank
    class VariableExchange < Base
      # A single quoted leg of an exchange +Route+.
      #
      # @!attribute from
      #   @return [String] ISO code of the source currency.
      # @!attribute to
      #   @return [String] ISO code of the destination currency.
      # @!attribute rate
      #   @return [Numeric] the directly quoted exchange rate.
      Step = Struct.new(:from, :to, :rate) do
        # @return [String] the quoted pair, e.g. "USD -> JPY".
        def to_s
          "#{from} -> #{to}"
        end
      end

      # Value object describing the ordered, directly quoted steps used to
      # exchange one currency into another. Every step corresponds to an
      # explicitly registered rate; no reverse rates or self loops are ever
      # inferred.
      class Route
        PATH_SEPARATOR = " -> "

        # @return [Class] the single-leg value object.
        Step = VariableExchange::Step

        # @param [Array<Step>] steps ordered, directly quoted exchange legs.
        def initialize(steps = [])
          @steps = steps.dup.freeze
          freeze
        end

        # @return [Array<Step>] the ordered exchange legs.
        attr_reader :steps

        # @return [Array<String>] ISO codes of every currency on the route.
        def currencies
          return [] if steps.empty?

          [steps.first.from, *steps.map(&:to)]
        end

        # @return [Boolean] whether the route consists of a single quoted leg.
        def direct?
          steps.size == 1
        end

        # @return [Boolean] whether the route contains no exchange legs.
        def empty?
          steps.empty?
        end

        # Product of the quoted rates, kept at full +BigDecimal+ precision so
        # that intermediate legs are never rounded.
        #
        # @return [BigDecimal, nil] the combined rate, or +nil+ for an empty
        #   route.
        def rate
          return nil if empty?

          steps.map { |step| BigDecimal(step.rate.to_s) }.reduce(:*)
        end

        # @return [String] human readable path, e.g. "USD -> JPY -> CAD".
        def path
          currencies.join(PATH_SEPARATOR)
        end

        alias to_s path
      end
    end
  end
end
