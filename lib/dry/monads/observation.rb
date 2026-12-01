# frozen_string_literal: true

module Dry
  module Monads
    # Local observation primitives for Do-notation work.
    #
    # This namespace adds an in-memory, savepoint-aware {Transaction} and an
    # {Observer} that can sit next to ordinary dry-monads code. It does not
    # change any existing Do behaviour or return values: a Do block still
    # short-circuits with its original {Dry::Monads::Result::Failure}, and a
    # genuine error such as +IOError+ still propagates to the application
    # under the old contract (optionally converted to a +Failure+ by the
    # caller, exactly as before).
    #
    # @example
    #   class Precheck
    #     include Dry::Monads::Do.for(:call)
    #     include Dry::Monads[:result]
    #
    #     def initialize(transaction)
    #       @transaction = transaction
    #     end
    #
    #     def call
    #       @transaction.register(:r7)
    #       yield Failure(:hold)
    #       @transaction.register(:r8) # never reached
    #       Success(:ok)
    #     end
    #   end
    #
    #   result, observer = Dry::Monads::Observation.transaction do |tx|
    #     Precheck.new(tx).call
    #   end
    #   result           # => Failure(:hold)
    #   observer.events   # business halt + rollback, no commit
    #
    module Observation
      # Build a fresh observer/transaction pair.
      #
      # @param observer [Observer, nil] reuse an existing observer
      # @param listeners [Array<#call>] callbacks for a new observer
      # @return [Array(Transaction, Observer)]
      def self.build(observer: nil, listeners: [])
        observer ||= Observer.new(listeners: listeners)
        transaction = Transaction.new(observer)
        [transaction, observer]
      end

      # Run a block inside a fully managed transaction.
      #
      # The block receives the {Transaction}. Whatever it returns is treated
      # as the work's outcome:
      #
      # * a {Dry::Monads::Result::Failure} (or any +#failure?+ object) rolls
      #   the transaction back and is returned unchanged;
      # * anything else commits the surviving entries and is returned.
      #
      # A genuine +Exception+ (e.g. +IOError+) is recorded and re-raised; the
      # transaction is rolled back first. It is never silently turned into a
      # +Failure+ here.
      #
      # @return [Array(Object, Observer)] +[outcome, observer]+
      def self.transaction(observer: nil, listeners: [])
        tx, observer_record = build(observer: observer, listeners: listeners)
        outcome = yield(tx)

        if failure?(outcome)
          tx.rollback(outcome.respond_to?(:failure) ? outcome.failure : outcome, business: outcome)
        else
          tx.commit
        end

        [outcome, observer_record]
      rescue Do::Halt => halt
        # Defensive: a bare `yield` outside a Do wrapper. Preserve the original
        # result rather than disguising the abort signal.
        result = halt.result
        if failure?(result) && !tx.finished?
          tx.rollback(result.respond_to?(:failure) ? result.failure : result, business: result)
        end
        [result, observer_record]
      rescue ::Exception => error # rubocop:disable Lint/RescueException
        observer_record.record_exception(error, origin: :outer)
        tx.rollback(Observation.exception_reason(error)) unless tx.finished?
        raise
      end

      # Observe a single Do-style unit of work inside an already open
      # savepoint.
      #
      # A nested {Transaction#savepoint} wraps the block so a business failure
      # only discards this unit's entries while the outer transaction stays
      # usable. The original result is returned untouched.
      #
      # @param tx [Transaction]
      # @return [Object] the block's own result
      def self.observe(tx)
        tx.savepoint { yield }
      end

      # Normalise an exception into a serialisable explanation.
      #
      # @param error [Exception]
      # @return [Hash]
      def self.exception_reason(error)
        {
          exception: error.class.name,
          message: error.message,
          backtrace: error.backtrace
        }
      end

      # @api private
      def self.failure?(value)
        value.respond_to?(:failure?) && value.failure?
      end

    end
  end
end
