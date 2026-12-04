# frozen_string_literal: true

module AfterCommitEverywhere
  # ActiveRecord model-like class to fake ActiveRecord to make it believe
  # that it calls transactional callbacks on real model objects.
  class Wrap
    def initialize(
      connection: ActiveRecord::Base.connection,
      plan: nil,
      plan_entry: nil,
      **handlers
    )
      @connection = connection
      @handlers = handlers
      @plan = plan
      @plan_entry = plan_entry
    end

    # rubocop: disable Naming/PredicateName
    def has_transactional_callbacks?
      true
    end
    # rubocop: enable Naming/PredicateName

    def before_committed!(*)
      if @plan
        # All before_commit callbacks of this transaction are ordered and run
        # together by the plan. Only the first surviving wrap reaches this
        # point effectively, subsequent ones become no-ops via the plan guard.
        @plan.run!
        AfterCommitEverywhere.release_before_commit_plan(@connection, @plan)
      else
        @handlers[:before_commit]&.call
      end
    end

    def trigger_transactional_callbacks?
      true
    end

    def committed!(*)
      @handlers[:after_commit]&.call
    end

    def rolledback!(*)
      if @plan_entry
        @plan.discard([@plan_entry])
        AfterCommitEverywhere.release_before_commit_plan(@connection, @plan) if @plan.empty?
      end
      @handlers[:after_rollback]&.call
    end

    # Required for +transaction(requires_new: true)+
    def add_to_transaction(*)
      @connection.add_transaction_record(self)
    end
  end
end
