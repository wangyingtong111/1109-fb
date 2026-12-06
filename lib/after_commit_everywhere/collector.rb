# frozen_string_literal: true

require "after_commit_everywhere/receipt"

module AfterCommitEverywhere
  # Collects callbacks of a single commit round registered via
  # {AfterCommitEverywhere.collecting_after_commit}.
  #
  # On commit all callbacks are executed in their registration order and
  # errors are collected into the receipt instead of being propagated, so
  # one failing action doesn't prevent the remaining ones from running.
  class Collector
    attr_reader :receipt

    def initialize
      @entries = []
      @receipt = Receipt.new(@entries)
    end

    def add(name = nil, &callback)
      raise ArgumentError, "Provide callback to add" unless callback

      @entries << Receipt::Entry.new(name, callback)
      self
    end

    # @api private
    def committed!
      @receipt.mark_committed
      @entries.each(&:run)
    end

    # @api private
    def rolledback!
      @receipt.mark_rolled_back
    end
  end
end
