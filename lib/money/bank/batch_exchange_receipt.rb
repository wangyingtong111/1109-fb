# frozen_string_literal: true

class Money
  module Bank
    # Immutable record returned by
    # +Money::Bank::VariableExchange#exchange_batch+.
    #
    # A receipt makes a batch exchange auditable: every converted source line
    # keeps its original +Money+ object, the rate that was actually adopted
    # for its currency pair, the exact (unrounded) result in the target
    # currency's fractional unit, the rounded +Money+ amount and the
    # adjustment that was applied on top of the exact value.
    #
    # When the batch is +complete?+, the rounded line amounts always add up
    # to +total+, which is the batch's exact total rounded with the batch's
    # rounding rule. When at least one source line has no known rate, the
    # receipt is incomplete: +failures+ identifies the offending lines by
    # their position in the input and no batch totals are exposed.
    class BatchExchangeReceipt
      # A single converted source line of a batch exchange.
      class Line
        # Position of the source +Money+ in the batch input (zero-based).
        attr_reader :index

        # The original +Money+ object that was exchanged.
        attr_reader :source

        # The rate adopted for this line's currency pair. Every line of a
        # batch with the same currency pair shares the same adopted rate.
        attr_reader :rate

        # Exact converted amount in the target currency's fractional unit,
        # before rounding (BigDecimal).
        attr_reader :exact

        # The rounded +Money+ amount in the target currency, including any
        # adjustment distributed to keep the batch internally consistent.
        attr_reader :amount

        # Difference between +amount+ and +exact+ in the target currency's
        # fractional unit (BigDecimal). This is the rounding residue plus
        # any unit distributed to this line so that the line amounts add up
        # to the batch total.
        attr_reader :adjustment

        def initialize(index:, source:, rate:, exact:, amount:, adjustment:)
          @index = index
          @source = source
          @rate = rate
          @exact = exact
          @amount = amount
          @adjustment = adjustment
        end

        # Whether this line counts as a received positive payment. Lines
        # whose rounded amount is zero or negative are not received.
        #
        # @return [Boolean]
        def received?
          amount.fractional.positive?
        end
      end

      # A source line that could not be exchanged because its conversion
      # rate is unknown.
      class Failure
        # Position of the source +Money+ in the batch input (zero-based).
        attr_reader :index

        # The original +Money+ object that could not be exchanged.
        attr_reader :source

        def initialize(index:, source:)
          @index = index
          @source = source
        end

        # The currency a rate was missing for.
        #
        # @return [Money::Currency]
        def currency
          source.currency
        end
      end

      # The currency every line was exchanged to.
      attr_reader :to_currency

      # The rounding rule that was explicitly given for the batch.
      attr_reader :rounding_mode

      # Converted lines, in input order (+BatchExchangeReceipt::Line+).
      attr_reader :lines

      # Source lines without a known rate (+BatchExchangeReceipt::Failure+).
      attr_reader :failures

      # The rounded batch total as a +Money+ object, or +nil+ when the
      # receipt is incomplete.
      attr_reader :total

      # The exact batch total in the target currency's fractional unit
      # before rounding (BigDecimal), or +nil+ when the receipt is
      # incomplete.
      attr_reader :exact_total

      def initialize(to_currency:, rounding_mode:, lines:, failures:, total:, exact_total:)
        @to_currency = to_currency
        @rounding_mode = rounding_mode
        @lines = lines.freeze
        @failures = failures.freeze
        @total = total
        @exact_total = exact_total
      end

      # Whether every source line was exchanged. When +false+, +failures+
      # lists the source lines without a known rate and no batch totals are
      # available.
      #
      # @return [Boolean]
      def complete?
        failures.empty?
      end

      # Sum of the lines that count as received positive payments. Lines
      # with a zero or negative rounded amount are excluded.
      #
      # @return [Money, nil] +nil+ when the receipt is incomplete.
      def received_total
        return unless complete?

        fractional = lines.select(&:received?).sum { |line| line.amount.fractional }
        Money.new(fractional, to_currency)
      end
    end
  end
end
