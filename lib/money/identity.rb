# frozen_string_literal: true

class Money
  # Amount identity rules for grouping, deduplication and Hash lookups.
  #
  # Unlike the global {Money.strict_eql_compare} switch, which changes how
  # {#eql?} behaves for every Money object at once, an identity strategy is an
  # explicit, immutable object. The keys produced by a strategy are frozen
  # value objects that keep referencing the same identity for their whole life,
  # so switching the rule for another aggregation never invalidates the keys an
  # earlier aggregation already built.
  #
  # @example Group a reconciliation by amount
  #   amounts = [Money.new(0, "USD"), Money.new(0, "EUR")]
  #
  #   Money.with_amount_identity(Money::Identity::LAX_ZERO) do
  #     amounts.group_by(&:identity_key)
  #     # => one group, because every zero shares one identity
  #   end
  #
  #   Money.with_amount_identity(Money::Identity::STRICT_CURRENCY) do
  #     amounts.group_by(&:identity_key)
  #     # => two groups, one per currency
  #   end
  module Identity
    # Immutable Hash key tying +eql?+ and +hash+ together.
    #
    # Instances are created by an identity strategy and carry plain values, so
    # their identity never depends on global configuration.
    class Key
      # @return [Object] the frozen amount component of the identity
      attr_reader :amount

      # @return [Money::Currency, nil] the currency component, or nil when the
      #   strategy ignores currency
      attr_reader :currency

      # @api private
      def initialize(amount, currency)
        @amount = amount
        @currency = currency
        freeze
      end

      # @param [Object] other value to compare with
      # @return [Boolean] whether both keys come from the same identity
      def eql?(other)
        other.is_a?(Key) &&
          amount.eql?(other.amount) &&
          currency == other.currency
      end

      # @return [Integer]
      def hash
        [amount, currency].hash
      end

      # @return [String]
      def inspect
        "#<#{self.class.name} amount:#{amount.inspect} " \
          "currency:#{currency.inspect}>"
      end
    end

    # Every currency keeps its own identity, including zero amounts.
    module StrictCurrency
      # @param [Money] money
      # @return [Key]
      def self.identity_key_for(money)
        Key.new(money.fractional, money.currency)
      end
    end

    # Zero amounts of every currency share one identity, matching the legacy
    # zero comparison behavior. Non-zero amounts keep amount and currency.
    module LaxZero
      # @param [Money] money
      # @return [Key]
      def self.identity_key_for(money)
        if money.fractional == 0
          Key.new(money.fractional, nil)
        else
          Key.new(money.fractional, money.currency)
        end
      end
    end

    # Strategy that always includes the currency in the identity.
    STRICT_CURRENCY = StrictCurrency

    # Strategy that collapses every zero amount into a single identity.
    LAX_ZERO = LaxZero

    class << self
      # Resolves a strategy name or object into a strategy.
      #
      # @param [Symbol, Module] strategy :strict_currency or :lax_zero, or any
      #   object responding to +identity_key_for+
      # @return [Module]
      # @raise [ArgumentError] when the name is unknown
      def strategy(strategy)
        case strategy
        when Module
          strategy
        when :strict_currency
          STRICT_CURRENCY
        when :lax_zero
          LAX_ZERO
        else
          raise ArgumentError,
                "unknown amount identity strategy: #{strategy.inspect}. " \
                "Use :strict_currency, :lax_zero or a strategy object"
        end
      end

      # @return [Module, nil] the strategy bound to the current thread, if any
      def current
        Thread.current[:money_amount_identity]
      end

      # Runs a block with one amount identity strategy fixed for the current
      # thread. The strategy cannot change inside the block and a previous
      # binding is restored afterwards, so nested aggregations stay isolated.
      #
      # @param [Symbol, Module] strategy
      # @yield block performing the aggregation
      # @return [Object] the block's return value
      def with_strategy(strategy)
        resolved = self.strategy(strategy)
        previous = Thread.current[:money_amount_identity]
        Thread.current[:money_amount_identity] = resolved
        yield
      ensure
        Thread.current[:money_amount_identity] = previous
      end
    end
  end

  # Returns an immutable key identifying this amount under the given strategy.
  #
  # The key pairs +eql?+ and +hash+ consistently and stores plain values, which
  # makes it safe for Hash lookups, Set deduplication and Enumerable#group_by.
  # Keys created before a strategy switch stay valid because they never read
  # global configuration again.
  #
  # @param [Symbol, Module, nil] strategy :strict_currency, :lax_zero or a
  #   strategy object. Defaults to the strategy bound by
  #   {Money.with_amount_identity}, or {Identity::STRICT_CURRENCY} otherwise.
  # @return [Identity::Key]
  #
  # @example
  #   Money.new(0, "USD").identity_key(:lax_zero).eql?(
  #     Money.new(0, "EUR").identity_key(:lax_zero)
  #   ) # => true
  def identity_key(strategy = nil)
    resolved =
      if strategy.nil?
        Money::Identity.current || Money::Identity::STRICT_CURRENCY
      else
        Money::Identity.strategy(strategy)
      end

    resolved.identity_key_for(self)
  end

  class << self
    # Runs a block with one amount identity strategy fixed for the current
    # thread. Inside the block, {#identity_key} without an argument uses that
    # strategy; another call with its own strategy is unaffected.
    #
    # @param [Symbol, Module] strategy :strict_currency, :lax_zero or a
    #   strategy object
    # @yield block performing the aggregation
    # @return [Object] the block's return value
    #
    # @example
    #   Money.with_amount_identity(:lax_zero) do
    #     amounts.group_by(&:identity_key)
    #   end
    def with_amount_identity(strategy)
      Money::Identity.with_strategy(strategy) { yield }
    end
  end
end
