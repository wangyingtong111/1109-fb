# frozen_string_literal: true

module AfterCommitEverywhere
  # Value object describing a single transactional boundary observed by
  # {AfterCommitEverywhere.after_transaction}.
  #
  # The same callback may receive more than one event over its lifetime: a
  # {SCOPE_SAVEPOINT} event is fired as soon as the savepoint (nested
  # +requires_new+ transaction) in which the callback was registered rolls
  # back, while a single {SCOPE_TRANSACTION} event is always fired when the
  # outermost transaction reaches its final commit or rollback boundary.
  class TransactionEvent
    # The event describes a savepoint (nested transaction) that has just been
    # rolled back. The outermost transaction is still open.
    SCOPE_SAVEPOINT = :savepoint
    # The event describes the outermost transaction reaching its final state.
    SCOPE_TRANSACTION = :transaction

    # The outermost transaction has been successfully committed.
    OUTCOME_COMMIT = :commit
    # A transaction or savepoint has been rolled back.
    OUTCOME_ROLLBACK = :rollback

    # @return [Symbol] One of {SCOPE_SAVEPOINT} or {SCOPE_TRANSACTION}
    attr_reader :scope
    # @return [Symbol] One of {OUTCOME_COMMIT} or {OUTCOME_ROLLBACK}
    attr_reader :outcome

    def initialize(scope:, outcome:)
      @scope = scope
      @outcome = outcome
    end

    # @return [Boolean] +true+ when a savepoint has been rolled back while the
    #   outermost transaction remains open
    def savepoint_rollback?
      scope == SCOPE_SAVEPOINT && outcome == OUTCOME_ROLLBACK
    end

    # @return [Boolean] +true+ when the outermost transaction has committed
    def transaction_commit?
      scope == SCOPE_TRANSACTION && outcome == OUTCOME_COMMIT
    end

    # @return [Boolean] +true+ when the outermost transaction has rolled back
    def transaction_rollback?
      scope == SCOPE_TRANSACTION && outcome == OUTCOME_ROLLBACK
    end
  end
end
