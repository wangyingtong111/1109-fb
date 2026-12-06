# frozen_string_literal: true

require "after_commit_everywhere/wrap"

module AfterCommitEverywhere
  # Observes a sealed group of transactions (possibly belonging to different
  # database connections) and notifies exactly once when every registered
  # transaction is finalized, reporting which of them committed and which
  # of them rolled back.
  #
  # It does NOT provide any atomicity guarantees: every transaction commits
  # or rolls back on its own, the group only observes the outcomes.
  #
  # @example
  #   group = AfterCommitEverywhere.transaction_group
  #   group.register(transaction: ActiveRecord::Base.connection.current_transaction)
  #   group.register(transaction: AnotherDb.connection.current_transaction)
  #   group.seal # => [#<ActiveRecord::ConnectionAdapters::RealTransaction ...>, ...]
  #   group.after_complete do |result|
  #     result.committed   #=> array of committed transactions
  #     result.rolled_back #=> array of rolled back transactions
  #   end
  class TransactionGroup
    # Raised when trying to register a transaction in an already sealed group
    class AlreadySealed < RuntimeError; end

    # Outcome of a completed transaction group
    class Result
      # Real transactions that were committed (in registration order)
      attr_reader :committed
      # Real transactions that were rolled back (in registration order)
      attr_reader :rolled_back

      def initialize(committed:, rolled_back:)
        @committed = committed
        @rolled_back = rolled_back
      end

      # All observed transactions (committed first, then rolled back)
      def transactions
        committed + rolled_back
      end
    end

    # Single group member: a real transaction being observed.
    # Its state is updated only when the database actually finalizes
    # the transaction (i.e. from transactional callbacks).
    class Member
      attr_reader :transaction, :state

      def initialize(transaction)
        @transaction = transaction
        @state = :pending
      end

      def committed!
        @state = :committed
      end

      def rolled_back!
        @state = :rolled_back
      end

      def finished?
        @state != :pending
      end

      def committed?
        @state == :committed
      end

      def rolled_back?
        @state == :rolled_back
      end
    end

    def initialize
      @members = {} # real transaction => Member
      @sealed = false
      @result = nil
      @callback = nil
    end

    # Registers +transaction+ to be observed by the group.
    #
    # Accepts an internal ActiveRecord transaction object (e.g.
    # +connection.current_transaction+) or, on Rails versions providing it,
    # an +ActiveRecord::Transaction+ instance.
    #
    # If the given transaction is a savepoint (nested) transaction, its
    # outermost real transaction is registered instead: only the real
    # transaction's fate determines the member's outcome.
    #
    # Registering the same real transaction twice is a no-op.
    #
    # @param transaction [Object] Transaction to be observed
    # @return [Object] The real transaction that was registered
    # @raise [AlreadySealed] if the group is already sealed
    # @raise [NotInTransaction] if there is no open real transaction
    def register(transaction:)
      if sealed?
        raise AlreadySealed, "Cannot register transaction: the group is already sealed"
      end

      real = real_transaction_for(transaction)
      unless real && real_transaction?(real) && !real.state.finalized?
        raise NotInTransaction, "Cannot register transaction: no open real transaction found"
      end

      unless @members.key?(real)
        member = Member.new(real)
        attach(member)
        @members[real] = member
      end
      real
    end

    # Seals the group: no more transactions can be registered.
    #
    # @return [Array] The real transactions that were registered,
    #   in registration order
    # @raise [AlreadySealed] if the group is already sealed
    def seal
      raise AlreadySealed, "The group is already sealed" if sealed?

      @sealed = true
      maybe_complete
      transactions
    end

    def sealed?
      @sealed
    end

    # Real transactions registered in the group, in registration order
    def transactions
      @members.keys
    end

    # Whether every registered transaction is finalized and the group
    # outcome is known
    def completed?
      !@result.nil?
    end

    # Registers the callback to be called exactly once when every registered
    # transaction is finalized. Yields a {Result}.
    #
    # If the group is already completed, the callback is called immediately.
    #
    # @param callback [#call] Callback to be executed
    # @return           void
    def after_complete(&callback)
      raise ArgumentError, "Provide callback to after_complete" unless callback

      if completed?
        callback.call(@result)
      else
        @callback = callback
      end
      nil
    end

    private

    def attach(member)
      transaction = member.transaction
      wrap = Wrap.new(
        connection: transaction.connection,
        after_commit: -> { member_committed(member) },
        after_rollback: -> { member_rolled_back(member) },
      )
      transaction.add_record(wrap)
    end

    def member_committed(member)
      member.committed!
      maybe_complete
    end

    def member_rolled_back(member)
      member.rolled_back!
      maybe_complete
    end

    def maybe_complete
      return unless sealed?
      return if completed?
      return unless @members.each_value.all?(&:finished?)

      committed = []
      rolled_back = []
      @members.each_value do |member|
        (member.committed? ? committed : rolled_back) << member.transaction
      end
      @result = Result.new(committed: committed, rolled_back: rolled_back)
      @callback&.call(@result)
    end

    # Resolves the outermost real transaction for the given transaction
    # object, unwrapping public transaction wrappers and walking up
    # from savepoint (nested) transactions.
    def real_transaction_for(transaction)
      tx = unwrap(transaction)
      until tx.nil? || real_transaction?(tx)
        parent = parent_of(tx)
        break if parent.nil?

        tx = parent
      end
      tx
    end

    def unwrap(transaction)
      if defined?(ActiveRecord::Transaction) && transaction.is_a?(ActiveRecord::Transaction)
        transaction.instance_variable_get(:@internal_transaction)
      else
        transaction
      end
    end

    def real_transaction?(tx)
      tx.is_a?(ActiveRecord::ConnectionAdapters::RealTransaction)
    end

    def parent_of(tx)
      if tx.instance_variable_defined?(:@parent_transaction)
        tx.instance_variable_get(:@parent_transaction)
      elsif tx.instance_variable_defined?(:@parent)
        tx.instance_variable_get(:@parent)
      end
    end
  end
end
