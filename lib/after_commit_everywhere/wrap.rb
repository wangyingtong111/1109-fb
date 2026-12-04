# frozen_string_literal: true

module AfterCommitEverywhere
  # ActiveRecord model-like class to fake ActiveRecord to make it believe
  # that it calls transactional callbacks on real model objects.
  class Wrap
    def initialize(connection: ActiveRecord::Base.connection, **handlers)
      @connection = connection
      @handlers = handlers
    end

    # rubocop: disable Naming/PredicateName
    def has_transactional_callbacks?
      true
    end
    # rubocop: enable Naming/PredicateName

    def before_committed!(*)
      @handlers[:before_commit]&.call
    end

    def trigger_transactional_callbacks?
      true
    end

    def committed!(*)
      if @handlers.key?(:on_commit)
        transaction_committed!
      else
        @handlers[:after_commit]&.call
      end
    end

    # ActiveRecord calls this with positional arguments on Rails < 7 and with
    # keyword arguments on newer versions, so accept both shapes.
    def rolledback!(*arguments, **options)
      if options.empty?
        force_restore_state, should_run_callbacks = arguments
      else
        force_restore_state = options.fetch(:force_restore_state, false)
        should_run_callbacks = options.fetch(:should_run_callbacks, true)
      end
      return unless should_run_callbacks

      if @handlers.key?(:on_outer_rollback)
        # A boundary wrap lives on the outermost transaction, hence its
        # rollback is always the final outer rollback.
        transaction_rolledback!
      elsif @handlers.key?(:on_savepoint_rollback)
        # A local wrap only reports savepoint rollbacks. When the whole
        # outermost transaction is rolled back (+force_restore_state+) the
        # boundary wrap is solely responsible for reporting the final state.
        savepoint_rolledback! unless force_restore_state
      else
        @handlers[:after_rollback]&.call
      end
    end

    # Fires when the savepoint this wrap is registered on is rolled back while
    # the outermost transaction stays open.
    def savepoint_rolledback!
      @handlers[:on_savepoint_rollback]&.call
    end

    # Fires when the outermost transaction reaches its final boundary.
    def transaction_committed!
      @handlers[:on_commit]&.call
    end

    def transaction_rolledback!
      @handlers[:on_outer_rollback]&.call
    end

    # Required for +transaction(requires_new: true)+
    def add_to_transaction(*)
      @connection.add_transaction_record(self)
    end
  end
end
