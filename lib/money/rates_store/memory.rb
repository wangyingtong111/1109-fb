# frozen_string_literal: true

require "monitor"
require "time"
require "date"

class Money
  module RatesStore
    # A rate together with the half-open interval in which it is effective.
    #
    # +effective_to+ is exclusive. A +nil+ bound means the interval is
    # unbounded on that side.
    class RateVersion
      attr_reader :rate, :effective_from, :effective_to

      alias valid_from effective_from
      alias valid_to effective_to
      alias valid_until effective_to
      alias starts_at effective_from
      alias ends_at effective_to
      alias from effective_from
      alias to effective_to

      def initialize(rate, effective_from, effective_to)
        @rate = rate
        @effective_from = effective_from
        @effective_to = effective_to
      end

      def covers?(instant)
        (effective_from.nil? || instant >= effective_from) &&
          (effective_to.nil? || instant < effective_to)
      end

      def to_h
        {
          rate: rate,
          effective_from: effective_from,
          effective_to: effective_to,
        }
      end
    end

    # Raised when an interval would overlap an incompatible existing rate
    # version. The offending pair and both intervals are exposed so callers
    # can identify exactly which data needs attention.
    class RateOverlapError < ArgumentError
      attr_reader :currency_iso_from, :currency_iso_to, :rate_version, :existing_rate_version

      alias from_currency currency_iso_from
      alias to_currency currency_iso_to

      def initialize(currency_iso_from, currency_iso_to, rate_version, existing_rate_version)
        @currency_iso_from = currency_iso_from
        @currency_iso_to = currency_iso_to
        @rate_version = rate_version
        @existing_rate_version = existing_rate_version

        super(
          "Overlapping rate interval for #{currency_iso_from} -> #{currency_iso_to}: " \
          "#{format_version(rate_version)} overlaps #{format_version(existing_rate_version)}",
        )
      end

      def currency_pair
        "#{currency_iso_from}_TO_#{currency_iso_to}"
      end

      alias pair currency_pair

      def effective_from
        rate_version.effective_from
      end

      def effective_to
        rate_version.effective_to
      end

      def existing_effective_from
        existing_rate_version.effective_from
      end

      def existing_effective_to
        existing_rate_version.effective_to
      end

      private

      def format_version(version)
        from = version.effective_from ? version.effective_from.iso8601(9) : "-infinity"
        to = version.effective_to ? version.effective_to.iso8601(9) : "+infinity"
        "[#{from}, #{to}) with rate #{version.rate.inspect}"
      end
    end

    RateOverlap = RateOverlapError
    OverlappingRateError = RateOverlapError
    Rate = RateVersion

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
      RateOverlapError = Money::RatesStore::RateOverlapError
      RateOverlap = RateOverlapError
      OverlappingRateError = RateOverlapError
      Rate = Money::RatesStore::RateVersion
      EFFECTIVE_FROM_KEYS = [
        :effective_from,
        :effective_at,
        :effective_on,
        :valid_from,
        :valid_since,
        :starts_at,
        :start_at,
        :starts_on,
        :start_date,
        :start_time,
        :start,
        :date,
        :time,
        :effective_time,
        :valuation_time,
        :replay_at,
        :from_date,
        :from_time,
        :from,
        :at,
        :as_of,
      ].freeze
      EFFECTIVE_TO_KEYS = [
        :effective_to,
        :effective_until,
        :valid_to,
        :valid_until,
        :ends_at,
        :ends_on,
        :end_at,
        :end_date,
        :end_time,
        :finish,
        :end,
        :to_time,
        :until,
        :through,
        :to,
      ].freeze
      PERIOD_KEYS = [
        :effective_period,
        :valid_period,
        :effective_range,
        :effective_between,
        :active_period,
        :validity,
        :period,
        :during,
        :range,
      ].freeze
      QUERY_TIME_KEYS = [
        :at,
        :effective_at,
        :effective_on,
        :effective_date,
        :as_of,
        :as_at,
        :at_time,
        :on,
        :on_date,
        :time,
        :valuation_time,
        :instant,
        :timestamp,
        :date,
      ].freeze

      # Initializes a new +Money::RatesStore::Memory+ object.
      #
      # @param [Hash] opts Optional store options.
      # @option opts [Boolean] :without_mutex disables the usage of a mutex
      # @param [Hash] rates Optional initial exchange rate data.
      # @param [Hash] effective_rates Optional initial rate versions.
      def initialize(opts = {}, rates = {}, effective_rates = {})
        @rates = rates
        @effective_rates = effective_rates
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
      def add_rate(currency_iso_from, currency_iso_to, rate, options = nil, **keywords)
        options = normalize_options(options, keywords)
        key = rate_key_for(currency_iso_from, currency_iso_to)

        if interval_options?(options)
          store_rate_version(currency_iso_from, currency_iso_to, key, rate, options)
        else
          guard.synchronize do
            rates[key] = rate
          end
        end
      end

      # Explicit alias for adding a versioned rate. The interval is half-open.
      def add_rate_version(currency_iso_from, currency_iso_to, rate, options = nil, **keywords)
        add_rate(currency_iso_from, currency_iso_to, rate, options, **keywords)
      end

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
      def get_rate(currency_iso_from, currency_iso_to, options = nil, **keywords)
        options = normalize_options(options, keywords)

        if query_time_option?(options)
          get_rate_at(currency_iso_from, currency_iso_to, option_value(options, QUERY_TIME_KEYS))
        else
          guard.synchronize do
            rates[rate_key_for(currency_iso_from, currency_iso_to)]
          end
        end
      end

      # Retrieve the rate effective at +instant+. Unlike +get_rate+ without an
      # instant, this never falls back to the current rate.
      def get_rate_at(currency_iso_from, currency_iso_to, instant)
        rate_version_at(currency_iso_from, currency_iso_to, instant)&.rate
      end

      alias rate_at get_rate_at
      alias get_rate_on get_rate_at
      alias rate_on get_rate_at
      alias get_rate_for get_rate
      alias rate_for get_rate

      # Retrieve the complete rate version effective at +instant+.
      def rate_version_at(currency_iso_from, currency_iso_to, instant)
        normalized_instant = normalize_instant(instant)
        key = rate_key_for(currency_iso_from, currency_iso_to)

        guard.synchronize do
          effective_rates.fetch(key, []).find { |version| version.covers?(normalized_instant) }
        end
      end

      alias get_rate_version rate_version_at

      # Iterate over all versions for a pair. This is useful for audit tools;
      # +each_rate+ continues to expose only the current rate for compatibility.
      def each_rate_version(currency_iso_from, currency_iso_to)
        return to_enum(:each_rate_version, currency_iso_from, currency_iso_to) unless block_given?

        key = rate_key_for(currency_iso_from, currency_iso_to)
        guard.synchronize do
          effective_rates.fetch(key, []).each { |version| yield version }
        end
      end

      def marshal_dump
        guard.synchronize do
          dump = [self.class, options, rates.dup]
          dump << deep_dup_effective_rates unless effective_rates.empty?
          return dump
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

      attr_reader :rates, :effective_rates, :options, :guard

      def store_rate_version(currency_iso_from, currency_iso_to, key, rate, options)
        effective_from, effective_to = interval_bounds(options)
        new_version = RateVersion.new(rate, effective_from, effective_to)

        guard.synchronize do
          existing_versions = effective_rates.fetch(key, [])
          duplicate = existing_versions.find { |version| same_interval?(version, new_version) }
          if duplicate
            return rate if duplicate.rate == rate

            raise RateOverlapError.new(currency_iso_from, currency_iso_to, new_version, duplicate)
          end

          overlapping = existing_versions.select { |version| intervals_overlap?(version, new_version) }

          unless overlapping.all? { |version| interval_contains?(version, new_version) }
            conflict = overlapping.find { |version| !interval_contains?(version, new_version) }
            raise RateOverlapError.new(currency_iso_from, currency_iso_to, new_version, conflict)
          end

          updated_versions = existing_versions - overlapping
          overlapping.each do |version|
            updated_versions.concat(split_interval(version, new_version))
          end
          updated_versions << new_version
          updated_versions.sort_by! { |version| [version.effective_from.nil? ? 0 : 1, version.effective_from] }

          assert_no_overlaps!(currency_iso_from, currency_iso_to, updated_versions)

          effective_rates[key] = updated_versions.freeze
          refresh_current_rate(key)
        end

        rate
      end

      def split_interval(version, replacement)
        intervals = []

        if version.effective_from.nil? || (replacement.effective_from && replacement.effective_from > version.effective_from)
          intervals << RateVersion.new(version.rate, version.effective_from, replacement.effective_from)
        end

        if replacement.effective_to &&
           (version.effective_to.nil? || replacement.effective_to < version.effective_to)
          intervals << RateVersion.new(version.rate, replacement.effective_to, version.effective_to)
        end

        intervals
      end

      def intervals_overlap?(left, right)
        starts_before_left_ends = left.effective_to.nil? ||
                                  right.effective_from.nil? ||
                                  right.effective_from < left.effective_to
        starts_before_right_ends = right.effective_to.nil? ||
                                   left.effective_from.nil? ||
                                   left.effective_from < right.effective_to

        starts_before_left_ends && starts_before_right_ends
      end

      def interval_contains?(container, candidate)
        starts_after_container_start = container.effective_from.nil? ||
                                       (candidate.effective_from && candidate.effective_from >= container.effective_from)
        ends_before_container_end = container.effective_to.nil? ||
                                    (candidate.effective_to && candidate.effective_to <= container.effective_to)

        starts_after_container_start && ends_before_container_end
      end

      def same_interval?(left, right)
        left.effective_from == right.effective_from && left.effective_to == right.effective_to
      end

      def assert_no_overlaps!(currency_iso_from, currency_iso_to, versions)
        versions.each_cons(2) do |left, right|
          next unless intervals_overlap?(left, right)

          raise RateOverlapError.new(currency_iso_from, currency_iso_to, right, left)
        end
      end

      def refresh_current_rate(key)
        latest = effective_rates.fetch(key, []).max_by do |version|
          [version.effective_from.nil? ? 0 : 1, version.effective_from]
        end

        rates[key] = latest.rate if latest
      end

      def interval_options?(options)
        (EFFECTIVE_FROM_KEYS + EFFECTIVE_TO_KEYS + PERIOD_KEYS).any? { |key| options.key?(key) }
      end

      def query_time_option?(options)
        QUERY_TIME_KEYS.any? { |key| options.key?(key) && !options[key].nil? }
      end

      def interval_bounds(options)
        period = option_value(options, PERIOD_KEYS)
        from = option_value(options, EFFECTIVE_FROM_KEYS)
        to = option_value(options, EFFECTIVE_TO_KEYS)

        if period
          unless period.respond_to?(:begin) && period.respond_to?(:end)
            raise ArgumentError, "effective period must respond to #begin and #end"
          end

          from = period.begin if from.nil?
          to = period.end if to.nil?
          to += 1e-9 if period.respond_to?(:exclude_end?) && !period.exclude_end? && !to.nil?
        end

        from = normalize_instant(from) unless from.nil?
        to = normalize_instant(to) unless to.nil?

        if from && to && from >= to
          raise ArgumentError, "effective_from must be earlier than effective_to"
        end

        [from, to]
      end

      def normalize_instant(value)
        case value
        when Time
          value
        when DateTime
          value.to_time
        when Date
          Time.utc(value.year, value.month, value.day)
        when Numeric
          Time.at(value)
        when String
          Time.parse(value)
        else
          return value.to_time if value.respond_to?(:to_time)

          raise ArgumentError, "cannot use #{value.inspect} as an effective-time instant"
        end
      end

      def option_value(options, keys)
        key = keys.find { |candidate| options.key?(candidate) }
        key ? options[key] : nil
      end

      def normalize_options(options, keywords)
        normalized = {}
        if options.is_a?(Hash)
          normalized.merge!(options)
        elsif !options.nil?
          normalized[:at] = options
        end
        normalized.merge!(keywords) unless keywords.empty?
        normalized
      end

      def deep_dup_effective_rates
        effective_rates.transform_values do |versions|
          versions.map { |version| RateVersion.new(version.rate, version.effective_from, version.effective_to) }
        end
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
