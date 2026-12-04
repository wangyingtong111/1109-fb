# frozen_string_literal: true

require "active_record"
require "active_support/core_ext/module/delegation"

require "after_commit_everywhere/version"
require "after_commit_everywhere/wrap"
require "after_commit_everywhere/transaction_event"

# Module allowing to use ActiveRecord transactional callbacks outside of
# ActiveRecord models, literally everywhere in your application.
#
# Include it to your classes (e.g. your base service object class or whatever)
module AfterCommitEverywhere
  class NotInTransaction < RuntimeError; end

  delegate :after_commit, :before_commit, :after_rollback, :after_transaction,
    to: AfterCommitEverywhere
  delegate :in_transaction?, :in_transaction, to: AfterCommitEverywhere

  # Causes {before_commit} and {after_commit} to raise an exception when
  # called outside a transaction.
  RAISE = :raise
  # Causes {before_commit} and {after_commit} to execute the given callback
  # immediately when called outside a transaction.
  EXECUTE = :execute
  # Causes {before_commit} and {after_commit} to log a warning before calling
  # the given callback immediately when called outside a transaction.
  WARN_AND_EXECUTE = :warn_and_execute

  class << self
    # Runs +callback+ after successful commit of outermost transaction for
    # database +connection+.
    #
    # @param connection [ActiveRecord::ConnectionAdapters::AbstractAdapter] Database connection to operate in. Defaults to +ActiveRecord::Base.connection+
    # @param without_tx [Symbol] Determines the behavior of this function when
    #   called without an open transaction.
    #
    #   Must be one of: {RAISE}, {EXECUTE}, or {WARN_AND_EXECUTE}.
    #
    # @param callback   [#call] Callback to be executed
    # @return           void
    def after_commit(
      connection: nil,
      without_tx: EXECUTE,
      &callback
    )
      register_callback(
        connection: connection,
        name: __method__,
        callback: callback,
        without_tx: without_tx,
      )
    end

    # Runs +callback+ before committing of outermost transaction for +connection+.
    #
    # Available only since Ruby on Rails 5.0. See https://github.com/rails/rails/pull/18936
    #
    # @param connection [ActiveRecord::ConnectionAdapters::AbstractAdapter] Database connection to operate in. Defaults to +ActiveRecord::Base.connection+
    # @param without_tx [Symbol] Determines the behavior of this function when
    #   called without an open transaction.
    #
    #   Must be one of: {RAISE}, {EXECUTE}, or {WARN_AND_EXECUTE}.
    #
    # @param callback   [#call] Callback to be executed
    # @return           void
    def before_commit(
      connection: nil,
      without_tx: WARN_AND_EXECUTE,
      &callback
    )
      if ActiveRecord::VERSION::MAJOR < 5
        raise NotImplementedError, "#{__method__} works only with Rails 5.0+"
      end

      register_callback(
        connection: connection,
        name: __method__,
        callback: callback,
        without_tx: without_tx,
      )
    end

    # Runs +callback+ after rolling back of transaction or savepoint (if declared
    # in nested transaction) for database +connection+.
    #
    # Caveat: do not raise +ActivRecord::Rollback+ in nested transaction block!
    # See http://api.rubyonrails.org/classes/ActiveRecord/Transactions/ClassMethods.html#module-ActiveRecord::Transactions::ClassMethods-label-Nested+transactions
    #
    # @param connection [ActiveRecord::ConnectionAdapters::AbstractAdapter] Database connection to operate in. Defaults to +ActiveRecord::Base.connection+
    # @param callback   [#call] Callback to be executed
    # @return           void
    # @raise            [NotInTransaction] if called outside transaction.
    def after_rollback(connection: nil, &callback)
      register_callback(
        connection: connection,
        name: __method__,
        callback: callback,
        without_tx: RAISE,
      )
    end

    # Observes both the local registration boundary and the final boundary of
    # the outermost transaction for database +connection+.
    #
    # Unlike {after_rollback}, which fires its single callback whenever the
    # transaction (or savepoint) it was registered on is rolled back, this
    # method reports every relevant boundary as a {TransactionEvent} passed to
    # the provided callback:
    #
    # - A {TransactionEvent} with +savepoint_rollback?+ equal to +true+ is fired
    #   immediately when the savepoint in which the observer was registered is
    #   rolled back, while the outermost transaction stays open. This is the
    #   point at which resources acquired within that savepoint (e.g. attachment
    #   quota) must be released.
    # - Exactly one event with +transaction_commit?+ or
    #   +transaction_rollback?+ equal to +true+ is fired when the outermost
    #   transaction reaches its final state. A savepoint rollback that has
    #   already been reported is never reported again as the outer rollback.
    #
    # @example
    #   after_transaction do |event|
    #     release_quota if event.savepoint_rollback?
    #     report_result(event.outcome) if event.scope == TransactionEvent::SCOPE_TRANSACTION
    #   end
    #
    # @param connection [ActiveRecord::ConnectionAdapters::AbstractAdapter] Database connection to operate in. Defaults to +ActiveRecord::Base.connection+
    # @param callback   [#call] Callback receiving a {TransactionEvent}
    # @return           void
    # @raise            [NotInTransaction] if called outside transaction.
    def after_transaction(connection: nil, &callback)
      raise ArgumentError, "Provide callback to #{__method__}" unless callback
      unless in_transaction?(connection)
        raise NotInTransaction, "#{__method__} is useless outside transaction"
      end

      connection ||= default_connection

      savepoint_event = TransactionEvent.new(
        scope: TransactionEvent::SCOPE_SAVEPOINT,
        outcome: TransactionEvent::OUTCOME_ROLLBACK,
      )
      commit_event = TransactionEvent.new(
        scope: TransactionEvent::SCOPE_TRANSACTION,
        outcome: TransactionEvent::OUTCOME_COMMIT,
      )
      rollback_event = TransactionEvent.new(
        scope: TransactionEvent::SCOPE_TRANSACTION,
        outcome: TransactionEvent::OUTCOME_ROLLBACK,
      )

      outermost_transaction = outermost_joinable_transaction(connection)

      if outermost_transaction == connection.current_transaction
        # Registered directly in the outermost transaction: the only boundary
        # that can be observed here is the final one.
        wrap = Wrap.new(
          connection: connection,
          on_commit: -> { callback.call(commit_event) },
          on_outer_rollback: -> { callback.call(rollback_event) },
        )
        connection.add_transaction_record(wrap)
      else
        # Registered inside a savepoint. A local wrap reports the immediate
        # savepoint rollback, while a boundary wrap attached straight to the
        # outermost transaction survives savepoint rollbacks and reports the
        # final outer commit/rollback exactly once.
        local_wrap = Wrap.new(
          connection: connection,
          on_savepoint_rollback: -> { callback.call(savepoint_event) },
        )
        connection.add_transaction_record(local_wrap)

        boundary_wrap = Wrap.new(
          connection: connection,
          on_commit: -> { callback.call(commit_event) },
          on_outer_rollback: -> { callback.call(rollback_event) },
        )
        outermost_transaction.add_record(boundary_wrap)
      end
    end

    # @api private
    def register_callback(connection: nil, name:, without_tx:, callback:)
      raise ArgumentError, "Provide callback to #{name}" unless callback

      unless in_transaction?(connection)
        case without_tx
        when WARN_AND_EXECUTE
          warn "#{name}: No transaction open. Executing callback immediately."
          return callback.call
        when EXECUTE
          return callback.call
        when RAISE
          raise NotInTransaction, "#{name} is useless outside transaction"
        else
          raise ArgumentError, "Invalid \"without_tx\": \"#{without_tx}\""
        end
      end

      connection ||= default_connection
      wrap = Wrap.new(connection: connection, "#{name}": callback)
      connection.add_transaction_record(wrap)
    end

    # Helper method to determine whether we're currently in transaction or not
    def in_transaction?(connection = nil)
      # Don't establish new connection if not connected: we apparently not in transaction
      return false unless connection || ActiveRecord::Base.connection_pool.active_connection?

      connection ||= default_connection
      # service transactions (tests and database_cleaner) are not joinable
      connection.transaction_open? && connection.current_transaction.joinable?
    end

    # Makes sure the provided block runs in a transaction. If we are not currently in a transaction, a new transaction is started.
    #
    # It mimics the ActiveRecord's +transaction+ method's API and actually uses it under the hood.
    #
    # However, the main difference is that it doesn't swallow +ActiveRecord::Rollback+ exception in case when there is no transaction open.
    #
    # @see https://api.rubyonrails.org/classes/ActiveRecord/ConnectionAdapters/DatabaseStatements.html#method-i-transaction
    #
    # @param connection [ActiveRecord::ConnectionAdapters::AbstractAdapter] Database connection to operate in. Defaults to +ActiveRecord::Base.connection+
    # @param requires_new [Boolean] Forces creation of new subtransaction (savepoint) even if transaction is already opened.
    # @param new_tx_options [Hash<Symbol, void>] Options to be passed to +connection.transaction+ on new transaction creation
    # @return           void
    def in_transaction(connection = default_connection, requires_new: false, **new_tx_options)
      if in_transaction?(connection) && !requires_new
        yield
      else
        connection.transaction(requires_new: requires_new, **new_tx_options) { yield }
      end
    end

    private

    def default_connection
      ActiveRecord::Base.connection
    end

    # Returns the outermost joinable transaction on the connection's stack,
    # i.e. the real database transaction whose commit or rollback marks the
    # final boundary visible to other DBMS clients.
    def outermost_joinable_transaction(connection)
      manager = connection.transaction_manager
      stack =
        if manager.respond_to?(:stack)
          manager.stack
        elsif manager.instance_variable_defined?(:@stack)
          manager.instance_variable_get(:@stack)
        end

      transactions = stack.is_a?(Array) ? stack : []
      transactions.find { |transaction| transaction.joinable? } || connection.current_transaction
    end
  end
end
