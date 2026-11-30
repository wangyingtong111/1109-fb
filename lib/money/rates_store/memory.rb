# frozen_string_literal: true

require "monitor"

class Money
  module RatesStore
    # Class for thread-safe storage of exchange rate pairs.
    # Used by instances of +Money::Bank::VariableExchange+.
    #
    # @example
    #   store = Money::RatesStore::Memory.new
    #   store.add_rate 'USD', 'CAD', 0.98
    #   store.get_rate 'USD', 'CAD' # => 0.98
    #   # iterates rates
    #   store.each_rate {|iso_from, iso_to, rate| puts "#{from} -> #{to}: #{rate}" }
    class Memory
      INDEX_KEY_SEPARATOR = "_TO_"

      # Raised when a rate update was prepared from an older store version.
      class ConcurrentModification < StandardError; end

      # An immutable view of all rates and the version they belong to.
      class Snapshot
        attr_reader :rates, :version

        def initialize(rates, version)
          @rates = rates.freeze
          @version = version
          freeze
        end

        # Retrieve a rate from this immutable snapshot.
        def get_rate(currency_iso_from, currency_iso_to)
          @rates[rate_key_for(currency_iso_from, currency_iso_to)]
        end

        # Iterate over the rate tuples in this immutable snapshot.
        def each_rate(&)
          return to_enum(:each_rate) unless block_given?

          @rates.each do |key, rate|
            iso_from, iso_to = key.split(INDEX_KEY_SEPARATOR)
            yield iso_from, iso_to, rate
          end
        end

        def to_h
          @rates.dup
        end

        private

        def rate_key_for(currency_iso_from, currency_iso_to)
          [currency_iso_from, currency_iso_to].join(INDEX_KEY_SEPARATOR).upcase
        end
      end

      # Initializes a new +Money::RatesStore::Memory+ object.
      #
      # @param [Hash] opts Optional store options.
      # @option opts [Boolean] :without_mutex disables the usage of a mutex
      # @param [Hash] rates Optional initial exchange rate data.
      def initialize(opts = {}, rates = {})
        @rates = rates.transform_keys { |key| key.to_s.upcase }
        @version = 0
        @options = opts
        @guard = Monitor.new
      end

      # Registers a conversion rate and returns it. Uses +Mutex+ to synchronize data access.
      #
      # @param [String] currency_iso_from Currency to exchange from.
      # @param [String] currency_iso_to Currency to exchange to.
      # @param [Numeric] rate Rate to use when exchanging currencies.
      #
      # @return [Numeric]
      #
      # @example
      #   store = Money::RatesStore::Memory.new
      #   store.add_rate("USD", "CAD", 1.24515)
      #   store.add_rate("CAD", "USD", 0.803115)
      def add_rate(currency_iso_from, currency_iso_to, rate)
        guard.synchronize do
          publish(
            rates.merge(rate_key_for(currency_iso_from, currency_iso_to) => rate)
          )
          rate
        end
      end

      # Replace a set of rates as one atomic update.
      #
      # When +expected_version+ is supplied, the update is rejected if any other
      # write has changed the store since that version was observed. This makes
      # stale bulk imports safe: they cannot overwrite newer single-rate writes.
      #
      # @return [Integer] the newly published version.
      def apply_rates(updates, expected_version: nil)
        transaction do
          ensure_current!(expected_version)

          updated_rates = rates.dup
          updates.each do |currency_iso_from, currency_iso_to, rate|
            updated_rates[rate_key_for(currency_iso_from, currency_iso_to)] = rate
          end

          publish(updated_rates)
        end
      end

      # Replace the complete rate table as one atomic update.
      #
      # @return [Integer] the newly published version.
      def replace_rates(new_rates, expected_version: nil)
        transaction do
          ensure_current!(expected_version)

          publish(new_rates.transform_keys { |key| key.to_s.upcase })
        end
      end

      # Return the current version of the rate table.
      def version
        guard.synchronize { @version }
      end

      alias rate_version version

      # Retrieve the rate for the given currencies. Uses +Mutex+ to synchronize data access.
      # Delegates to +Money::RatesStore::Memory+
      #
      # @param [String] currency_iso_from Currency to exchange from.
      # @param [String] currency_iso_to Currency to exchange to.
      #
      # @return [Numeric]
      #
      # @example
      #   store = Money::RatesStore::Memory.new
      #   store.add_rate("USD", "CAD", 1.24515)
      #
      #   store.get_rate("USD", "CAD") #=> 1.24515
      def get_rate(currency_iso_from, currency_iso_to)
        guard.synchronize do
          rates[rate_key_for(currency_iso_from, currency_iso_to)]
        end
      end

      # Return an immutable, internally consistent view of rates and version.
      def snapshot
        guard.synchronize { Snapshot.new(rates.dup, @version) }
      end

      def marshal_dump
        guard.synchronize do
          return [self.class, options, rates.dup]
        end
      end

      # Wraps block execution in a thread-safe transaction
      def transaction(&)
        guard.synchronize(&)
      end

      # Iterate over rate tuples (iso_from, iso_to, rate)
      #
      # @yieldparam iso_from [String] Currency ISO string.
      # @yieldparam iso_to [String] Currency ISO string.
      # @yieldparam rate [Numeric] Exchange rate.
      #
      # @return [Enumerator]
      #
      # @example
      #   store.each_rate do |iso_from, iso_to, rate|
      #     puts [iso_from, iso_to, rate].join
      #   end
      def each_rate(&)
        return to_enum(:each_rate) unless block_given?

        guard.synchronize do
          rates.each do |key, rate|
            iso_from, iso_to = key.split(INDEX_KEY_SEPARATOR)
            yield iso_from, iso_to, rate
          end
        end
      end

      private

      attr_reader :rates, :options, :guard

      def ensure_current!(expected_version)
        return if expected_version.nil? || expected_version == @version

        raise ConcurrentModification,
              "rates changed since version #{expected_version}; current version is #{@version}"
      end

      def publish(new_rates)
        @rates = new_rates.freeze
        @version += 1
      end

      # Return the rate hashkey for the given currencies.
      #
      # @param [String] currency_iso_from The currency to exchange from.
      # @param [String] currency_iso_to The currency to exchange to.
      #
      # @return [String]
      #
      # @example
      #   rate_key_for("USD", "CAD") #=> "USD_TO_CAD"
      def rate_key_for(currency_iso_from, currency_iso_to)
        [currency_iso_from, currency_iso_to].join(INDEX_KEY_SEPARATOR).upcase
      end
    end
  end
end
