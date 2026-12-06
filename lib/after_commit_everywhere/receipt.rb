# frozen_string_literal: true

module AfterCommitEverywhere
  # Outcome of a single commit round registered via
  # {AfterCommitEverywhere.collecting_after_commit}.
  #
  # The receipt is returned immediately and gets fulfilled once the
  # transaction is sealed: it becomes committed (even if some actions
  # failed) or rolled back. Failed actions stay in the receipt and can be
  # retried later with {#retry_failed}; reading the same receipt again
  # always reflects the latest attempt.
  class Receipt
    # A single registered action together with its latest attempt outcome.
    class Entry
      attr_reader :name, :attempts, :error

      def initialize(name, callback)
        @name = name
        @callback = callback
        @attempts = 0
        @error = nil
        @executed = false
      end

      # @api private
      def run
        @executed = true
        @attempts += 1
        @callback.call
        @error = nil
      rescue StandardError => e
        @error = e
      end

      def pending?
        !@executed
      end

      def success?
        @executed && @error.nil?
      end

      def failed?
        @executed && !@error.nil?
      end
    end

    attr_reader :entries

    def initialize(entries)
      @entries = entries
      @state = :pending
    end

    def pending?
      @state == :pending
    end

    def committed?
      @state == :committed
    end

    def rolled_back?
      @state == :rolled_back
    end

    def success?
      committed? && failures.empty?
    end

    def failures
      @entries.select(&:failed?)
    end

    # Finds an action registered in _this_ commit round by its name.
    def entry(name)
      @entries.find { |item| item.name == name }
    end
    alias_method :[], :entry

    # Re-runs actions that failed during this commit round, in their
    # registration order. Actions are executed immediately, outside of any
    # transaction, so no second database commit is performed. Actions that
    # fail again stay in {#failures} with their latest error.
    #
    # @return [Receipt] itself
    def retry_failed
      raise "Cannot retry: transaction hasn't been committed yet" if pending?

      failures.each(&:run)
      self
    end

    # @api private
    def mark_committed
      @state = :committed
    end

    # @api private
    def mark_rolled_back
      @state = :rolled_back
    end
  end
end
