# frozen_string_literal: true

require "money/bank/base"

class Money
  module Bank
    # Base error for a bulk rate import that could not be published.
    class RateImportError < Error
      attr_reader :errors

      def initialize(message = nil, errors: [])
        @errors = errors.freeze
        super(message || "rate import is invalid")
      end

      alias issues errors

      def duplicates
        errors.select { |error| error.code == :duplicate_rate }.flat_map(&:entries)
      end
    end

    # Raised when a bulk rate import contains one or more invalid records.
    class InvalidRateError < RateImportError; end

    # Raised when a normalized currency pair occurs more than once in one import.
    class DuplicateRateError < RateImportError; end

    # Raised when the rates changed after a bulk import was prepared.
    class RateImportConflict < RateImportError; end

    # One normalized record from a rate import.
    RateEntry = Struct.new(:index, :key, :from, :to, :rate, keyword_init: true) do
      def position
        index + 1
      end

      alias source_index index
      alias source_key key
      alias original_key key
      alias original_rate rate

      def pair
        [from, to]
      end

      def normalized_key
        [from, to].compact.join("_TO_")
      end
    end

    # A validation issue tied to the source record(s) that caused it.
    class RateIssue
      attr_reader :code, :message, :entry, :entries

      def initialize(code:, message:, entry: nil, entries: nil)
        @code = code
        @message = message
        @entry = entry
        @entries = (entries || [entry].compact).freeze
        freeze
      end

      def index
        entry&.index
      end

      def position
        entry&.position
      end

      def key
        entry&.key
      end

      def rate
        entry&.rate
      end

      alias source_index index
      alias source_key key

      def pair
        entry&.pair || entries.first&.pair
      end

      def indexes
        entries.map(&:index)
      end

      def positions
        entries.map(&:position)
      end

      def keys
        entries.map(&:key)
      end
    end

    # Details about all source records that normalize to the same pair.
    class DuplicateRate
      attr_reader :from, :to, :entries

      def initialize(from:, to:, entries:)
        @from = from
        @to = to
        @entries = entries.freeze
        freeze
      end

      def pair
        [from, to]
      end

      def indexes
        entries.map(&:index)
      end

      def positions
        entries.map(&:position)
      end

      def keys
        entries.map(&:key)
      end
    end

    # A fully validated rate import that can be applied later.
    class RateImport
      include Enumerable

      attr_reader :entries, :errors, :duplicates, :expected_version

      alias normalized_entries entries
      alias duplicate_rates duplicates
      alias source_version expected_version

      def initialize(bank:, entries:, errors:, duplicates:, expected_version:)
        @bank = bank
        @entries = entries.freeze
        @errors = errors.freeze
        @duplicates = duplicates.freeze
        @expected_version = expected_version
        freeze
      end

      def valid?
        errors.empty?
      end

      def invalid?
        !valid?
      end

      def apply
        @bank.__send__(:publish_rate_import, self)
      end

      alias commit apply
      alias publish apply

      def validate!
        @bank.__send__(:raise_rate_import_error, self) unless valid?
        self
      end

      def each(&)
        return to_enum(:each) unless block_given?

        errors.each(&)
      end

      def empty?
        errors.empty?
      end

      def size
        errors.size
      end

      alias length size

      def normalized_rates
        entries.each_with_object({}) do |entry, hash|
          hash[entry.normalized_key] = entry.rate
        end
      end

      alias rates normalized_rates

      # Validates a deserialized rates document without publishing it.
      class Parser
        SERIALIZER_SEPARATOR = "_TO_"

        def initialize(bank:, document:, expected_version:)
          @bank = bank
          @document = document
          @expected_version = expected_version
        end

        def call
          unless document.is_a?(Hash)
            return invalid_import(:invalid_document, "rates document must contain a JSON object")
          end

          entries = []
          errors = []

          document.each_with_index do |(key, rate), index|
            entry, entry_errors = normalize_entry(index, key, rate)
            entries << entry
            errors.concat(entry_errors)
          end

          duplicates = find_duplicates(entries)
          errors.concat(duplicate_errors(duplicates))

          build_import(entries, errors, duplicates)
        end

        private

        attr_reader :bank, :document, :expected_version

        def normalize_entry(index, key, rate)
          entry = RateEntry.new(index: index, key: key.to_s)
          errors = []

          from, to = split_rate_key(key)
          if from.nil? || to.nil?
            errors << issue(
              :invalid_rate_key,
              "record #{index} (#{key.inspect}) must be a currency pair separated by #{SERIALIZER_SEPARATOR}",
              entry
            )
            return [entry.freeze, errors]
          end

          begin
            entry.from = Currency.wrap(from).iso_code
            entry.to = Currency.wrap(to).iso_code
          rescue Money::Currency::UnknownCurrency => e
            errors << issue(:unknown_currency, "record #{index} (#{key.inspect}): #{e.message}", entry)
          end

          entry.rate = rate
          unless valid_rate_value?(rate)
            errors << issue(
              :invalid_rate,
              "record #{index} (#{key.inspect}) must have a positive finite rate",
              entry
            )
          end

          [entry.freeze, errors]
        end

        def split_rate_key(key)
          parts = key.to_s.split(/#{Regexp.escape(SERIALIZER_SEPARATOR)}/i, 2)
          return if parts.length != 2 || parts.any?(&:empty?)

          parts
        end

        def valid_rate_value?(rate)
          # Legacy exports may contain opaque values; keep them readable while
          # enforcing the quote range for numeric rates.
          return true if rate.is_a?(Hash)
          return false unless rate.is_a?(Numeric)
          return false if rate.respond_to?(:finite?) && !rate.finite?

          rate.positive?
        end

        def find_duplicates(entries)
          grouped = entries.select(&:from).select(&:to).group_by { |entry| [entry.from, entry.to] }
          grouped.filter_map do |(from, to), matching_entries|
            next if matching_entries.length < 2

            DuplicateRate.new(from: from, to: to, entries: matching_entries)
          end
        end

        def duplicate_errors(duplicates)
          duplicates.map do |duplicate|
            locations = duplicate.entries.map do |entry|
              "record #{entry.index} (#{entry.key.inspect} => #{entry.rate.inspect})"
            end
            issue(
              :duplicate_rate,
              "duplicate normalized rate pair #{duplicate.pair.join(' -> ')}: #{locations.join(', ')}",
              duplicate.entries.first,
              entries: duplicate.entries
            )
          end
        end

        def issue(code, message, entry = nil, entries: nil)
          RateIssue.new(code: code, message: message, entry: entry, entries: entries)
        end

        def invalid_import(code, message)
          build_import([], [issue(code, message)], [])
        end

        def build_import(entries, errors, duplicates)
          RateImport.new(
            bank: bank,
            entries: entries,
            errors: errors,
            duplicates: duplicates,
            expected_version: expected_version
          )
        end
      end
    end
  end
end
