# frozen_string_literal: true

module AfterCommitEverywhere
  # Holds all +before_commit+ callbacks registered for a single database
  # connection while a transaction is open and orders them right before the
  # outermost transaction is committed.
  #
  # Callbacks are kept in their registration order until the transaction is
  # about to be committed, so callbacks declared in savepoints that are later
  # rolled back are simply {#discard}ed and never take part in the ordering.
  # Callbacks without an explicit ordering relation keep their relative
  # registration order; callbacks with dependencies are moved after the
  # callbacks they depend on.
  #
  # @api private
  class BeforeCommitPlan
    # A single registered +before_commit+ callback.
    #
    # @api private
    Entry = Struct.new(:name, :dependencies, :callback)

    def initialize
      @entries = []
      @executed = false
    end

    # Registers a callback to run before commit.
    #
    # @param name [#to_sym, nil] Optional name other callbacks can refer to
    #   in their +depends_on+ declarations.
    # @param depends_on [Array<#to_sym>] Names of callbacks that must run
    #   before this one.
    # @return [Entry]
    def register(name, depends_on, callback)
      entry = Entry.new(name && name.to_sym, Array(depends_on).map(&:to_sym), callback)
      @entries << entry
      entry
    end

    # Removes entries registered within a rolled back savepoint, so they can
    # neither run nor satisfy dependencies of surviving callbacks.
    #
    # @param entries [Array<Entry>] Entries that became invalid with the
    #   savepoint rollback.
    # @return [void]
    def discard(entries)
      @entries -= entries
    end

    # @return [Boolean] whether no effective registrations remain. Used to
    #   know when a savepoint rollback invalidated the whole plan.
    def empty?
      @entries.empty?
    end

    # Builds the ordering plan for the currently effective registrations and
    # runs their callbacks once, in order.
    #
    # Validation (missing dependencies and dependency cycles) happens before
    # any callback is invoked, so a failed verification never leaves partially
    # applied side effects behind.
    #
    # @raise [MissingDependencyError] if a declared dependency doesn't refer
    #   to an effective registration.
    # @raise [CircularDependencyError] if declared dependencies form a cycle.
    # @return [void]
    def run!
      return if @executed

      ordered = topological_order
      @executed = true
      ordered.each { |entry| entry.callback.call }
    end

    private

    # Stable topological sort (Kahn's algorithm). Entries without a relation
    # between them preserve their registration order because every queue is
    # processed in registration order.
    def topological_order
      detect_duplicate_names!
      detect_missing_dependencies!

      remaining = @entries.dup
      indegree = Hash.new(0)
      dependents = Hash.new { |hash, key| hash[key] = [] }

      remaining.each do |entry|
        entry.dependencies.each do |dependency|
          indegree[entry] += 1
          dependents[dependency] << entry
        end
      end

      ordered = []
      ready = remaining.select { |entry| indegree[entry].zero? }

      until ready.empty?
        entry = ready.shift
        ordered << entry
        remaining.delete(entry)

        dependents[entry.name].each do |dependent|
          indegree[dependent] -= 1
          ready << dependent if indegree[dependent].zero?
        end
      end

      unless remaining.empty?
        names = remaining.map { |entry| entry.name.inspect }.join(", ")
        raise CircularDependencyError,
          "before_commit callbacks form a dependency cycle: #{names}"
      end

      ordered
    end

    def detect_duplicate_names!
      named = @entries.map(&:name).compact
      duplicates = named.group_by(&:itself).select { |_, group| group.size > 1 }.keys
      return if duplicates.empty?

      raise ArgumentError,
        "Duplicate before_commit callback name: #{duplicates.map(&:inspect).join(", ")}"
    end

    def detect_missing_dependencies!
      names = @entries.map(&:name).compact
      missing = @entries.flat_map(&:dependencies).uniq.reject { |name| names.include?(name) }
      return if missing.empty?

      raise MissingDependencyError,
        "before_commit callback depends on unknown callback: #{missing.map(&:inspect).join(", ")}"
    end
  end
end
