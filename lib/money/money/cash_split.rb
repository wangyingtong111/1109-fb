# frozen_string_literal: true

class Money
  # Splits a receipt into booked amounts and cash-settled amounts.
  #
  # The booked amounts are produced by the ordinary +Money#allocate+ path and
  # therefore remain in the currency's smallest unit. The cash total is rounded
  # once for the whole receipt, then distributed in whole settlement units.
  class CashSplit
    class Error < ArgumentError; end

    # Raised when a supplied cash denomination cannot be used with the receipt's
    # currency or with the other supplied denominations.
    class IncompatibleDenomination < Error; end

    # Raised when no valid receipt can be produced from otherwise valid input.
    class UnrepresentableAmount < Error; end

    IncompatibleCurrency = IncompatibleDenomination
    IncompatibleDenominationError = IncompatibleDenomination

    ROUNDING_MODES = {
      nearest: nil,
      half_up: BigDecimal::ROUND_HALF_UP,
      half_even: BigDecimal::ROUND_HALF_EVEN,
      half_down: BigDecimal::ROUND_HALF_DOWN,
      up: BigDecimal::ROUND_UP,
      down: BigDecimal::ROUND_DOWN,
      away_from_zero: BigDecimal::ROUND_UP,
      toward_zero: BigDecimal::ROUND_DOWN,
      ceiling: BigDecimal::ROUND_CEILING,
      ceil: BigDecimal::ROUND_CEILING,
      floor: BigDecimal::ROUND_FLOOR,
    }.freeze

    # A single cash-settled receipt line.
    class Line
      attr_reader :id, :index, :book, :paid, :difference

      def initialize(id:, index:, book:, paid:)
        @id = id
        @index = index
        @book = book
        @paid = paid
        @difference = paid - book
        freeze
      end

      alias identity id
      alias book_amount book
      alias original book
      alias original_amount book
      alias booked book
      alias booked_amount book
      alias paid_amount paid
      alias actual paid
      alias actual_amount paid
      alias payment paid
      alias cash paid
      alias cash_amount paid
      alias adjustment difference
      alias delta difference
      alias rounding_difference difference

      def refund
        self.class.new(
          id: id,
          index: index,
          book: -book,
          paid: -paid,
        )
      end

      def to_h
        {
          id: id,
          book: book,
          paid: paid,
          difference: difference,
        }
      end
    end

    # The auditable result of a cash split. All line and total amounts are
    # independent Money instances; the source Money is never modified.
    class Receipt
      include Enumerable

      attr_reader :source, :lines, :rounding, :kind, :parent, :cash_target,
                  :book_total, :cash_total, :difference_total

      def initialize(attributes)
        @source = attributes.fetch(:source)
        @lines = attributes.fetch(:lines).freeze
        @cash_denominations = attributes.fetch(:cash_denominations).freeze
        @rounding = attributes.fetch(:rounding)
        @cash_target = attributes.fetch(:cash_target)
        @kind = attributes.fetch(:kind, :payment)
        @parent = attributes.fetch(:parent, nil)
        @book_total = money_for(sum_fractional(lines.map(&:book)))
        @cash_total = money_for(sum_fractional(lines.map(&:paid)))
        @difference_total = money_for(sum_fractional(lines.map(&:difference)))
        freeze
      end

      alias allocations lines
      alias shares lines
      alias entries lines

      def each(&)
        lines.each(&)
      end

      def [](index)
        lines[index]
      end

      def size
        lines.size
      end

      def empty?
        lines.empty?
      end

      def book_amounts
        lines.map(&:book)
      end

      def paid_amounts
        lines.map(&:paid)
      end

      def differences
        lines.map(&:difference)
      end

      def line(id)
        lines.find { |candidate| candidate.id == id || candidate.index == id }
      end

      def currency
        source.currency
      end

      def denomination_values
        @cash_denominations
      end

      alias cash_denominations denomination_values

      def denominations
        @cash_denominations.map { |value| source.dup_with(fractional: value) }
      end

      def settlement_unit
        source.dup_with(fractional: @cash_denominations.first)
      end

      alias total_book book_total
      alias booked_total book_total

      alias total_cash cash_total
      alias paid_total cash_total
      alias payment_total cash_total
      alias settlement_total cash_total

      alias total_difference difference_total
      alias adjustment_total difference_total
      alias rounding_difference difference_total

      def totals
        {
          book: book_total,
          cash: cash_total,
          difference: difference_total,
        }
      end

      def reconciled?
        book_total == source &&
          cash_total == cash_target &&
          difference_total == cash_target - book_total &&
          line_totals_reconcile? &&
          paid_amounts_are_payable?
      end

      alias balanced? reconciled?
      alias valid? reconciled?
      alias verify reconciled?

      def reconciled!
        return self if reconciled?

        raise UnrepresentableAmount,
              "cash split does not reconcile: " \
              "book=#{book_total.fractional}, cash=#{cash_total.fractional}, " \
              "difference=#{difference_total.fractional}"
      end

      alias verify! reconciled!

      def refund
        self.class.new(
          source: -source,
          lines: lines.map(&:refund),
          cash_denominations: @cash_denominations,
          rounding: rounding,
          cash_target: -cash_target,
          kind: :refund,
          parent: self,
        )
      end

      alias refunded refund
      alias full_refund refund
      alias to_refund refund

      def refund?
        kind == :refund
      end

      def to_h
        {
          kind: kind,
          book_total: book_total,
          cash_total: cash_total,
          difference_total: difference_total,
          cash_denominations: denomination_values,
          lines: lines.map(&:to_h),
        }
      end

      private

      def money_for(fractional)
        source.dup_with(fractional: fractional)
      end

      def sum_fractional(amounts)
        amounts.sum(BigDecimal(0)) { |amount| decimal(amount.fractional) }
      end

      def decimal(value)
        Money::Allocation.convert_to_big_decimal(value)
      end

      def line_totals_reconcile?
        sum_fractional(lines.map(&:book)) == decimal(source.fractional) &&
          sum_fractional(lines.map(&:paid)) == decimal(cash_target.fractional) &&
          sum_fractional(lines.map(&:difference)) ==
            decimal(cash_target.fractional) - decimal(source.fractional)
      end

      def paid_amounts_are_payable?
        unit = @cash_denominations.first
        lines.all? do |line|
          decimal(line.paid.fractional).modulo(unit).zero?
        end
      end
    end

    attr_reader :money, :parts, :denominations, :rounding

    def self.call(money, parts = 1, denominations: nil, rounding: :nearest, currency: nil)
      new(
        money,
        parts,
        denominations: denominations,
        rounding: rounding,
        currency: currency,
      ).call
    end

    def self.split(money, parts = 1, denominations = nil, rounding = nil, **options)
      money = Money.new(money, options.delete(:currency)) unless money.is_a?(Money)
      money.cash_split(parts, denominations, rounding, **options)
    end

    class << self
      alias cash_split split
      alias cash_allocate split
      alias allocate_cash split
    end

    def initialize(money, parts = 1, denominations: nil, rounding: :nearest, currency: nil)
      @money = money.is_a?(Money) ? money : Money.new(money, currency)
      @parts = parts
      @denominations = normalize_denominations(denominations).freeze
      @rounding = rounding
    end

    def call
      booked = money.allocate(parts)
      paid = paid_amounts(booked)

      Receipt.new(
        source: money,
        lines: build_lines(booked, paid),
        cash_denominations: denominations,
        rounding: rounding,
        cash_target: money.dup_with(fractional: cash_total_fractional),
      )
    end

    alias to_receipt call

    private

    def normalize_denominations(input)
      input = money.currency.smallest_denomination if input.nil?
      if input.nil?
        raise IncompatibleDenomination,
              "cash denominations are required for #{money.currency}"
      end

      values = input.is_a?(Array) ? input : [input]
      raise IncompatibleDenomination, "cash denominations cannot be empty" if values.empty?

      normalized = values.map { |value| denomination_value(value) }.uniq.sort
      validate_currency_denominations!(normalized)
      normalized
    end

    def denomination_value(value)
      if value.is_a?(Money)
        unless value.currency == money.currency
          raise IncompatibleDenomination,
                "cash denomination #{value.currency} is incompatible with #{money.currency}"
        end

        value = value.fractional
      end

      decimal = decimal(value)
      unless decimal.finite? && decimal.positive? && decimal == decimal.to_i
        raise IncompatibleDenomination,
              "cash denomination #{value.inspect} must be a positive whole number of " \
              "#{money.currency} subunits"
      end

      decimal.to_i
    rescue ArgumentError, TypeError, NoMethodError
      raise IncompatibleDenomination,
            "cash denomination #{value.inspect} must be a positive whole number of " \
            "#{money.currency} subunits"
    end

    def validate_currency_denominations!(values)
      smallest = money.currency.smallest_denomination
      return if smallest.nil?

      values.each do |value|
        next if value >= smallest && (value % smallest).zero?

        raise IncompatibleDenomination,
              "cash denomination #{value} is incompatible with #{money.currency}: " \
              "it must be a multiple of the currency's smallest denomination (#{smallest})"
      end
    end

    def cash_total_fractional
      return 0 if decimal(money.fractional).zero?

      unit = denominations.first
      units = (decimal(money.fractional) / unit).round(0, rounding_mode)
      units.to_i * unit
    end

    def paid_amounts(booked_amounts)
      units = cash_total_fractional.abs / denominations.first
      sign = cash_total_fractional.negative? ? -1 : 1
      weights = booked_amounts.map { |amount| decimal(amount.fractional).abs }
      weights = Array.new(booked_amounts.length, 1) if weights.all?(&:zero?)

      split_units = Money::Allocation.generate(units, weights, true)
      split_units.map do |line_units|
        money.dup_with(fractional: sign * line_units * denominations.first)
      end
    end

    def build_lines(booked, paid)
      booked.each_with_index.map do |book, index|
        Line.new(id: index, index: index, book: book, paid: paid[index])
      end
    end

    def rounding_mode
      mode = ROUNDING_MODES.fetch(rounding) do
        return rounding if rounding.is_a?(Integer)

        raise ArgumentError, "unknown cash rounding rule: #{rounding.inspect}"
      end
      mode || Money.rounding_mode
    end

    def decimal(value)
      Money::Allocation.convert_to_big_decimal(value)
    end
  end

  CashAllocation = CashSplit

  module CashSplitMethods
    # Splits this receipt into booked amounts and cash-settled payments.
    #
    # The booked amounts use the ordinary +allocate+ behaviour and remain in
    # the currency's smallest unit. The whole receipt is rounded once to a
    # payable cash total, then that total is divided into whole settlement
    # units.
    #
    # @param [Array<Numeric>, Numeric] parts how the receipt should be divided
    # @param [Array<Money, Numeric>, Money, Numeric] cash_denominations payable
    #   cash denominations in the currency's subunits
    # @param [Symbol, Integer] rounding receipt-level cash rounding rule
    #
    # @return [Money::CashSplit::Receipt]
    #
    # @example
    #   receipt = Money.new(9, "CHF").cash_split(3, denominations: 5)
    #   receipt.book_total.fractional       #=> 9
    #   receipt.cash_total.fractional       #=> 10
    #   receipt.lines.map { |line| line.paid.fractional } #=> [5, 5, 0]
    #   receipt.lines.map { |line| line.difference.fractional } #=> [2, 2, -3]
    def cash_split(parts = 1, cash_denominations = nil, rounding = nil, **options)
      if parts.is_a?(Hash)
        options = parts.merge(options)
        parts = options.delete(:parts) || options.delete(:shares) || 1
      end

      if cash_denominations.is_a?(Hash)
        options = cash_denominations.merge(options)
        cash_denominations = nil
      end

      denominations =
        options.delete(:denominations) ||
        options.delete(:cash_denominations) ||
        options.delete(:denomination) ||
        options.delete(:cash_denomination) ||
        cash_denominations
      rounding = options.delete(:rounding) || options.delete(:rounding_mode) || rounding || :nearest

      CashSplit.new(
        self,
        parts,
        denominations: denominations,
        rounding: rounding,
      ).call
    end

    alias cash_allocate cash_split
    alias allocate_cash cash_split
    alias split_cash cash_split
  end

  module CashSplitClassMethods
    def cash_split(amount, parts = 1, cash_denominations = nil, rounding = nil, **options)
      currency = options.delete(:currency)
      money = amount.is_a?(Money) ? amount : new(amount, currency)
      money.cash_split(parts, cash_denominations, rounding, **options)
    end

    alias cash_allocate cash_split
    alias allocate_cash cash_split
    alias split_cash cash_split
  end
end

Money.include(Money::CashSplitMethods)
Money.extend(Money::CashSplitClassMethods)
