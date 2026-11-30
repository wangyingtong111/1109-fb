# frozen_string_literal: true

require "money/bank/base"
require "money/bank/batch_exchange_receipt"
require "money/rates_store/memory"
require "json"
require "yaml"

class Money
  module Bank
    # Thrown when an unknown rate format is requested.
    class UnknownRateFormat < StandardError; end

    # Class for aiding in exchanging money between different currencies. By
    # default, the +Money+ class uses an object of this class (accessible
    # through +Money#bank+) for performing currency exchanges.
    #
    # By default, +Money::Bank::VariableExchange+ has no knowledge about
    # conversion rates. One must manually specify them with +add_rate+, after
    # which one can perform exchanges with +#exchange_with+.
    #
    # Exchange rates are stored in memory using +Money::RatesStore::Memory+ by default.
    # Pass custom rates stores for other types of storage (file, database, etc)
    #
    # @example
    #   bank = Money::Bank::VariableExchange.new
    #   bank.add_rate("USD", "CAD", 1.24515)
    #   bank.add_rate("CAD", "USD", 0.803115)
    #
    #   c1 = Money.new(100_00, "USD")
    #   c2 = Money.new(100_00, "CAD")
    #
    #   # Exchange 100 USD to CAD:
    #   bank.exchange_with(c1, "CAD") #=> #<Money fractional:12451 currency:CAD>
    #
    #   # Exchange 100 CAD to USD:
    #   bank.exchange_with(c2, "USD") #=> #<Money fractional:8031 currency:USD>
    #
    #   # With custom exchange rates storage
    #   redis_store = MyCustomRedisStore.new(host: 'localhost:6379')
    #   bank = Money::Bank::VariableExchange.new(redis_store)
    #   # Store rates in redis
    #   bank.add_rate 'USD', 'CAD', 0.98
    #   # Get rate from redis
    #   bank.get_rate 'USD', 'CAD'
    class VariableExchange < Base
      attr_reader :mutex

      # Available formats for importing/exporting rates.
      RATE_FORMATS = [:json, :ruby, :yaml].freeze
      SERIALIZER_SEPARATOR = "_TO_"
      FORMAT_SERIALIZERS = { json: JSON, ruby: Marshal, yaml: YAML }.freeze

      # Initializes a new +Money::Bank::VariableExchange+ object.
      # It defaults to using an in-memory, thread safe store instance for
      # storing exchange rates.
      #
      # @param [RateStore] st An exchange rate store, used to persist exchange rate pairs.
      # @yield [n] Optional block to use when rounding after exchanging one
      #  currency for another. See +Money::bank::base+
      def initialize(store = Money::RatesStore::Memory.new, &)
        @store = store
        super(&)
      end

      def store
        @store.is_a?(String) ? Object.const_get(@store) : @store
      end

      def marshal_dump
        [store.marshal_dump, @rounding_method]
      end

      def marshal_load(arr)
        store_info = arr[0]
        @store = store_info.shift.new(*store_info)
        @rounding_method = arr[1]
      end

      # Exchanges the given +Money+ object to a new +Money+ object in
      # +to_currency+.
      #
      # @param  [Money] from
      #         The +Money+ object to exchange.
      # @param  [Currency, String, Symbol] to_currency
      #         The currency to exchange to.
      #
      # @yield [n] Optional block to use when rounding after exchanging one
      #  currency for another.
      # @yieldparam [Float] n The resulting float after exchanging one currency
      #  for another.
      # @yieldreturn [Integer]
      #
      # @return [Money]
      #
      # @raise +Money::Bank::UnknownRate+ if the conversion rate is unknown.
      #
      # @example
      #   bank = Money::Bank::VariableExchange.new
      #   bank.add_rate("USD", "CAD", 1.24515)
      #   bank.add_rate("CAD", "USD", 0.803115)
      #
      #   c1 = Money.new(100_00, "USD")
      #   c2 = Money.new(100_00, "CAD")
      #
      #   # Exchange 100 USD to CAD:
      #   bank.exchange_with(c1, "CAD") #=> #<Money fractional:12451 currency:CAD>
      #
      #   # Exchange 100 CAD to USD:
      #   bank.exchange_with(c2, "USD") #=> #<Money fractional:8031 currency:USD>
      def exchange_with(from, to_currency, &)
        to_currency = Currency.wrap(to_currency)
        if from.currency == to_currency
          from
        elsif (rate = get_rate(from.currency, to_currency))
          fractional = calculate_fractional(from, to_currency)
          from.dup_with(
            fractional: exchange(fractional, rate, &),
            currency: to_currency,
            bank: self,
          )
        else
          raise UnknownRate, "No conversion rate known for '#{from.currency.iso_code}' -> '#{to_currency}'"
        end
      end

      def calculate_fractional(from, to_currency)
        BigDecimal(from.fractional.to_s) / (
          BigDecimal(from.currency.subunit_to_unit.to_s) /
          BigDecimal(to_currency.subunit_to_unit.to_s)
        )
      end

      def exchange(fractional, rate, &)
        ex = fractional * BigDecimal(rate.to_s)
        if block_given?
          yield ex
        elsif @rounding_method
          @rounding_method.call(ex)
        else
          ex
        end
      end

      # Exchanges a batch of +Money+ objects to +to_currency+ and returns a
      # +Money::Bank::BatchExchangeReceipt+ with an auditable per-line
      # breakdown and a batch total.
      #
      # Unlike +#exchange_with+, the rounding rule is given explicitly for
      # the batch through +rounding_mode+; the bank's own rounding method is
      # not consulted. Within one batch, all lines of the same currency pair
      # reuse the rate that was adopted when the pair was first looked up,
      # even if the store starts returning a different rate afterwards.
      #
      # Each line is rounded with the batch rounding rule, then the rounding
      # residue needed to make the line amounts add up to the rounded exact
      # batch total is distributed one fractional unit at a time to the
      # lines with the largest remainders, breaking ties by input order.
      #
      # When at least one source line has no known rate, no error is raised:
      # the receipt is incomplete, its +failures+ identify the offending
      # source lines by their position in the input, and no batch totals are
      # exposed.
      #
      # @param [Array<Money>] monies
      #   The +Money+ objects to exchange.
      # @param [Currency, String, Symbol] to_currency
      #   The currency to exchange every line to.
      # @param [Symbol, #call] rounding_mode
      #   The rounding rule for the batch: a +BigDecimal+ rounding mode
      #   (e.g. +BigDecimal::ROUND_HALF_UP+) or a callable receiving the
      #   exact fractional value and returning an Integer.
      #
      # @return [Money::Bank::BatchExchangeReceipt]
      #
      # @example
      #   bank = Money::Bank::VariableExchange.new
      #   bank.add_rate("USD", "EUR", 0.4)
      #
      #   receipt = bank.exchange_batch(
      #     [Money.new(1, "USD"), Money.new(1, "USD"), Money.new(1, "USD")],
      #     "EUR",
      #     rounding_mode: BigDecimal::ROUND_HALF_UP,
      #   )
      #   receipt.complete?              #=> true
      #   receipt.total                  #=> #<Money fractional:1 currency:EUR>
      #   receipt.lines.map(&:amount)    #=> [EUR 0.01, EUR 0.00, EUR 0.00]
      #   receipt.lines.first.adjustment #=> 0.6
      def exchange_batch(monies, to_currency, rounding_mode: Money.rounding_mode)
        to_currency = Currency.wrap(to_currency)
        rounder = batch_rounder(rounding_mode)
        converted, failures = collect_batch_entries(monies, to_currency)

        exact_total = converted.sum(BigDecimal("0")) { |entry| entry[:exact] }
        rounded = converted.map { |entry| rounder.call(entry[:exact]).to_i }
        distribute_rounding_delta(converted, rounded, rounder.call(exact_total).to_i - rounded.sum)

        complete = failures.empty?
        BatchExchangeReceipt.new(
          to_currency: to_currency,
          rounding_mode: rounding_mode,
          lines: build_batch_lines(converted, rounded, to_currency),
          failures: failures,
          total: complete ? Money.new(rounded.sum, to_currency, bank: self) : nil,
          exact_total: complete ? exact_total : nil,
        )
      end

      # Registers a conversion rate and returns it (uses +#set_rate+).
      # Delegates to +Money::RatesStore::Memory+
      #
      # @param [Currency, String, Symbol] from Currency to exchange from.
      # @param [Currency, String, Symbol] to Currency to exchange to.
      # @param [Numeric] rate Rate to use when exchanging currencies.
      #
      # @return [Numeric]
      #
      # @example
      #   bank = Money::Bank::VariableExchange.new
      #   bank.add_rate("USD", "CAD", 1.24515)
      #   bank.add_rate("CAD", "USD", 0.803115)
      def add_rate(from, to, rate)
        set_rate(from, to, rate)
      end

      # Set the rate for the given currencies.
      # access.
      # Delegates to +Money::RatesStore::Memory+
      #
      # @param [Currency, String, Symbol] from Currency to exchange from.
      # @param [Currency, String, Symbol] to Currency to exchange to.
      # @param [Numeric] rate Rate to use when exchanging currencies.
      # @param [Hash] opts Options hash to set special parameters. Backwards compatibility only.
      #
      # @return [Numeric]
      #
      # @example
      #   bank = Money::Bank::VariableExchange.new
      #   bank.set_rate("USD", "CAD", 1.24515)
      #   bank.set_rate("CAD", "USD", 0.803115)
      def set_rate(from, to, rate, _opts = {})
        store.add_rate(Currency.wrap(from).iso_code, Currency.wrap(to).iso_code, rate)
      end

      # Retrieve the rate for the given currencies.
      # data access.
      # Delegates to +Money::RatesStore::Memory+
      #
      # @param [Currency, String, Symbol] from Currency to exchange from.
      # @param [Currency, String, Symbol] to Currency to exchange to.
      # @param [Hash] opts Options hash to set special parameters. Backwards compatibility only.
      #
      # @return [Numeric]
      #
      # @example
      #   bank = Money::Bank::VariableExchange.new
      #   bank.set_rate("USD", "CAD", 1.24515)
      #   bank.set_rate("CAD", "USD", 0.803115)
      #
      #   bank.get_rate("USD", "CAD") #=> 1.24515
      #   bank.get_rate("CAD", "USD") #=> 0.803115
      def get_rate(from, to, _opts = {})
        store.get_rate(Currency.wrap(from).iso_code, Currency.wrap(to).iso_code)
      end

      # Return the known rates as a string in the format specified. If +file+
      # is given will also write the string out to the file specified.
      # Available formats are +:json+, +:ruby+ and +:yaml+.
      #
      # @param [Symbol] format Request format for the resulting string.
      # @param [String] file Optional file location to write the rates to.
      # @param [Hash] opts Options hash to set special parameters. Backwards compatibility only.
      #
      # @return [String]
      #
      # @raise +Money::Bank::UnknownRateFormat+ if format is unknown.
      #
      # @example
      #   bank = Money::Bank::VariableExchange.new
      #   bank.set_rate("USD", "CAD", 1.24515)
      #   bank.set_rate("CAD", "USD", 0.803115)
      #
      #   s = bank.export_rates(:json)
      #   s #=> "{\"USD_TO_CAD\":1.24515,\"CAD_TO_USD\":0.803115}"
      def export_rates(format, file = nil, _opts = {})
        raise Money::Bank::UnknownRateFormat unless RATE_FORMATS.include?(format)

        store.transaction do
          s = FORMAT_SERIALIZERS[format].dump(rates)

          unless file.nil?
            File.write(file, s)
          end

          s
        end
      end

      # This should be deprecated.
      def rates
        store.each_rate.with_object({}) do |(from, to, rate), hash|
          hash[[from, to].join(SERIALIZER_SEPARATOR)] = rate
        end
      end

      # Loads rates provided in +string+ given the specified format. Available
      # formats are +:json+, +:ruby+ and +:yaml+.
      # Delegates to +Money::RatesStore::Memory+
      #
      # @param [Symbol] format The format of +string+.
      # @param [String] string The rates string.
      # @param [Hash] opts Options hash to set special parameters. Backwards compatibility only.
      #
      # @return [self]
      #
      # @raise +Money::Bank::UnknownRateFormat+ if format is unknown.
      #
      # @example
      #   string = "{\"USD_TO_CAD\":1.24515,\"CAD_TO_USD\":0.803115}"
      #   bank = Money::Bank::VariableExchange.new
      #   bank.import_rates(:json, string)
      #
      #   bank.get_rate("USD", "CAD") #=> 1.24515
      #   bank.get_rate("CAD", "USD") #=> 0.803115
      def import_rates(format, string, _opts = {})
        raise Money::Bank::UnknownRateFormat unless RATE_FORMATS.include?(format)

        if format == :ruby
          warn "[WARNING] Using :ruby format when importing rates is potentially unsafe and " \
               "might lead to remote code execution via Marshal.load deserializer. Consider using " \
               "safe alternatives such as :json and :yaml."
        end

        store.transaction do
          data = format == :json ? JSON.parse(string) : FORMAT_SERIALIZERS[format].load(string)

          data.each do |key, rate|
            from, to = key.split(SERIALIZER_SEPARATOR)
            store.add_rate from, to, rate
          end
        end

        self
      end

      private

      # Returns a callable rounding rule for a batch: +rounding_mode+ is
      # either a +BigDecimal+ rounding mode or already a callable.
      def batch_rounder(rounding_mode)
        return rounding_mode if rounding_mode.respond_to?(:call)

        ->(value) { value.round(0, rounding_mode) }
      end

      # Converts every source +Money+ to its exact fractional value in
      # +to_currency+, adopting one rate per currency pair for the whole
      # batch. Returns the converted entries and the lines without a known
      # rate.
      def collect_batch_entries(monies, to_currency)
        adopted_rates = {}
        converted = []
        failures = []

        monies.each_with_index do |money, index|
          rate = adopt_batch_rate(adopted_rates, money.currency, to_currency)
          if rate.nil?
            failures << BatchExchangeReceipt::Failure.new(index: index, source: money)
          else
            converted << {
              index: index,
              source: money,
              rate: rate,
              exact: calculate_fractional(money, to_currency) * BigDecimal(rate.to_s),
            }
          end
        end

        [converted, failures]
      end

      # Returns the rate for a currency pair, reusing the rate adopted when
      # the pair was first looked up within the batch.
      def adopt_batch_rate(adopted_rates, from_currency, to_currency)
        return 1 if from_currency == to_currency

        pair = [from_currency.iso_code, to_currency.iso_code]
        adopted_rates.fetch(pair) { adopted_rates[pair] = get_rate(from_currency, to_currency) }
      end

      # Builds the receipt lines from the converted entries and their final
      # rounded fractional values.
      def build_batch_lines(converted, rounded, to_currency)
        converted.each_with_index.map do |entry, position|
          fractional = rounded[position]
          BatchExchangeReceipt::Line.new(
            index: entry[:index],
            source: entry[:source],
            rate: entry[:rate],
            exact: entry[:exact],
            amount: entry[:source].dup_with(fractional: fractional, currency: to_currency, bank: self),
            adjustment: BigDecimal(fractional.to_s) - entry[:exact],
          )
        end
      end

      # Distributes +delta+ fractional units across the rounded batch values
      # so they add up to the rounded exact total. Units are applied one at
      # a time to the lines with the largest remainders (the lines a
      # positive delta shortchanged the most, or the lines a negative delta
      # overpaid the most), breaking ties by input order.
      def distribute_rounding_delta(converted, rounded, delta)
        return if delta.zero?

        step = delta.positive? ? 1 : -1
        order = converted.each_index.sort_by do |position|
          remainder = converted[position][:exact] - rounded[position]
          delta.positive? ? [-remainder, position] : [remainder, position]
        end

        remaining = delta.abs
        order.cycle do |position|
          break if remaining.zero?

          rounded[position] += step
          remaining -= 1
        end
      end
    end
  end
end
