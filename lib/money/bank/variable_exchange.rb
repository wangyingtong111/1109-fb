# frozen_string_literal: true

require "money/bank/base"
require "money/rates_store/memory"
require "json"
require "yaml"

class Money
  module Bank
    # Thrown when an unknown rate format is requested.
    class UnknownRateFormat < StandardError; end

    # Backwards-friendly names for the store's overlap error.
    RateOverlapError = Money::RatesStore::RateOverlapError
    RateOverlap = RateOverlapError
    OverlappingRateError = RateOverlapError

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
      def exchange_with(from, to_currency, options = nil, **keywords, &)
        options, keywords = normalize_rate_options(options, keywords)
        to_currency = Currency.wrap(to_currency)
        if from.currency == to_currency
          from
        elsif (rate = rate_for_exchange(from.currency, to_currency, options, keywords))
          fractional = calculate_fractional(from, to_currency)
          from.dup_with(
            fractional: exchange(fractional, rate, &),
            currency: to_currency,
            bank: self,
          )
        else
          raise UnknownRate, unknown_rate_message(from.currency, to_currency, options, keywords)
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
      def add_rate(from, to, rate, options = nil, **keywords)
        set_rate(from, to, rate, options, **keywords)
      end

      alias add_rate_version add_rate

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
      def set_rate(from, to, rate, options = nil, **keywords)
        options, keywords = normalize_rate_options(options, keywords)
        iso_from = Currency.wrap(from).iso_code
        iso_to = Currency.wrap(to).iso_code

        if !interval_options?(options.merge(keywords))
          store.add_rate(iso_from, iso_to, rate)
        else
          store.add_rate(iso_from, iso_to, rate, options, **keywords)
        end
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
      def get_rate(from, to, options = nil, **keywords)
        options, keywords = normalize_rate_options(options, keywords)
        iso_from = Currency.wrap(from).iso_code
        iso_to = Currency.wrap(to).iso_code

        if (instant = rate_instant(options, keywords))
          if store.respond_to?(:get_rate_at)
            store.get_rate_at(iso_from, iso_to, instant)
          else
            store.get_rate(iso_from, iso_to, options, **keywords)
          end
        else
          store.get_rate(iso_from, iso_to)
        end
      end

      # Retrieve the rate for a pair at an explicit instant. Returns +nil+ when
      # no version was effective at that instant.
      def get_rate_at(from, to, instant)
        get_rate(from, to, at: instant)
      end

      alias rate_at get_rate_at
      alias get_rate_on get_rate_at
      alias rate_on get_rate_at
      alias get_rate_for get_rate
      alias rate_for get_rate

      def get_rate_version(from, to, instant)
        store.rate_version_at(
          Currency.wrap(from).iso_code,
          Currency.wrap(to).iso_code,
          instant,
        )
      end

      def exchange_with_at(from, to_currency, instant, &)
        exchange_with(from, to_currency, at: instant, &)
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

      def rate_for_exchange(from, to, options, keywords)
        instant = rate_instant(options, keywords)
        if instant
          get_rate(from, to, at: instant)
        else
          get_rate(from, to)
        end
      end

      def interval_options?(options)
        keys = Money::RatesStore::Memory::EFFECTIVE_FROM_KEYS +
               Money::RatesStore::Memory::EFFECTIVE_TO_KEYS +
               Money::RatesStore::Memory::PERIOD_KEYS
        keys.any? { |key| options.key?(key) }
      end

      def rate_instant(options, keywords)
        keys = Money::RatesStore::Memory::QUERY_TIME_KEYS
        hash = options.merge(keywords)
        key = keys.find { |candidate| hash.key?(candidate) && !hash[candidate].nil? }
        key ? hash[key] : nil
      end

      def unknown_rate_message(from, to, options, keywords)
        instant = rate_instant(options, keywords)
        suffix = instant ? " at #{instant.inspect}" : ""
        "No conversion rate known for '#{from.iso_code}' -> '#{to}'#{suffix}"
      end

      def normalize_rate_options(options, keywords)
        options =
          case options
          when nil
            {}
          when Hash
            options
          when Time, Date, DateTime, Numeric, String
            { at: options }
          else
            raise ArgumentError, "options must be a Hash or an instant"
          end

        [options, keywords]
      end
    end
  end
end
