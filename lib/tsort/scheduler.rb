# frozen_string_literal: true

require 'tsort'

module TSort
  #
  # TSort::Scheduler turns a TSort-style directed graph into a small
  # computation service that releases work in concurrent rounds instead of
  # a single serial order.
  #
  # The graph is interpreted exactly like TSort: a node's children are the
  # nodes that must finish before it can run. TSort.tsort therefore still
  # serves callers that only need a serial order; this class adds the
  # optional, stateful "what is ready now" interface.
  #
  # A node is only released when every dependency has reported a *real*
  # successful completion. Merely naming a node, or merely asking whether
  # it is ready, never confirms it. Completion is delivered explicitly with
  # #complete (success) or #fail (failure):
  #
  # * #ready_nodes is a pure query: it changes no state and never starts
  #   anything.
  # * #dispatch is the side-effecting call that starts a round. It starts as
  #   many currently-ready nodes as the remaining quota allows and records a
  #   real start event for each.
  # * #complete/#fail record a real end event. A failed node blocks every
  #   node that (transitively) depends on it; the rest of the graph keeps
  #   running.
  #
  # Nodes are partitioned into independent resource groups. Each group has
  # its own quota (the maximum number of its nodes that may run at once) and
  # groups never borrow each other's slots.
  #
  # Node equality follows TSort and is defined by eql?/hash.
  #
  class Scheduler
    #
    # Base class for scheduler protocol errors. These are raised for
    # impossible state transitions rather than for normal scheduling
    # outcomes (for example an undelivered node stays +:pending+, it does
    # not raise).
    #
    class Error < StandardError; end

  private

    # One tracked node and everything the scheduler knows about it.
    class Entry
      attr_accessor :state, :group, :result, :error, :blocked_by
      attr_reader :node, :deps, :started_at, :completed_at

      def initialize(node, deps, group)
        @node = node
        @deps = deps
        @group = group
        @state = :pending
        @result = nil
        @error = nil
        @blocked_by = nil
        @started_at = nil
        @completed_at = nil
      end

      def start!(at)
        @state = :running
        @started_at = at
      end

      def finish!(state, at, value, error)
        @state = state
        @completed_at = at
        if state == :succeeded
          @result = value
        else
          @error = error
        end
      end

      def block!(ancestor)
        return if @state != :pending
        @state = :blocked
        @blocked_by = ancestor
      end

      def ready?(entries)
        return false unless @state == :pending
        @deps.all? { |dep| entries[dep].state == :succeeded }
      end

      def inspect
        "#<TSort::Scheduler::Entry node=#{@node.inspect} state=#{@state}>"
      end
    end

  public

    # Builds a scheduler.
    #
    # The graph is supplied in one of two forms:
    #
    # 1. A TSort-duck-typed object responding to #tsort_each_node and
    #    #tsort_each_child.
    # 2. Explicit callables:
    #      Scheduler.new(each_node: -> (&b) { ... },
    #                    each_child: -> (node, &b) { ... })
    #
    # +quotas+ maps a resource group identifier to its maximum number of
    # concurrent nodes. Groups not present default to
    # <tt>quotas[:default]</tt>, then 1.
    #
    # +groups+ maps a node to its resource group; nodes without an entry use
    # +default_group+ (+:default+).
    #
    # Raises TSort::Cyclic if the graph contains a cycle.
    def initialize(graph = nil, quotas: nil, groups: nil, default_group: :default,
                   each_node: nil, each_child: nil)
      if graph
        @each_node = graph.method(:tsort_each_node)
        @each_child = graph.method(:tsort_each_child)
      else
        @each_node = each_node
        @each_child = each_child
      end
      unless @each_node.respond_to?(:call) && @each_child.respond_to?(:call)
        raise ArgumentError,
              'pass a TSort-like graph or both each_node: and each_child:'
      end

      @quotas = normalize_quotas(quotas || {})
      @group_of = groups || {}
      @default_group = default_group

      @entries = {}
      @running_count = Hash.new(0)
      @events = []
      @clock = 0

      build_graph
      build_reverse
    end

    # All nodes in a stable topological (dependency-first) order.
    attr_reader :tsort

    # The configured resource group identifiers.
    def groups
      @quotas.keys
    end

    # The concurrent limit configured for +group+.
    def quota(group = @default_group)
      @quotas.fetch(group, 1)
    end

    # Number of currently running nodes in +group+.
    def running_count(group = nil)
      if group.nil?
        total = 0
        @running_count.each_value { |count| total += count }
        return total
      end
      @running_count[group]
    end

    # Remaining slots available for +group+ right now.
    def available_slots(group = nil)
      if group.nil?
        report = {}
        groups.each { |g| report[g] = available_slots(g) }
        return report
      end
      quota(group) - running_count(group)
    end

    # Resource group the node belongs to.
    def group_of(node)
      @group_of.fetch(node, @default_group)
    end

    # Pure readiness query. Returns the pending nodes whose every dependency
    # has truly succeeded, in topological order. This method has no side
    # effects: calling it never starts, completes, or blocks anything.
    #
    # Without a block it returns an Array; with a block it yields each node
    # and returns nil.
    def ready_nodes(&block)
      ready = @tsort.select { |node| @entries[node].ready?(@entries) }
      return ready unless block_given?
      ready.each(&block)
      nil
    end

    # Whether +node+ could be released right now. Pure query, no side
    # effects.
    def ready?(node)
      entry!(node).ready?(@entries)
    end

    # Current lifecycle state of +node+:
    # :pending, :running, :succeeded, :failed or :blocked.
    def status(node)
      entry!(node).state
    end

    # The successfully delivered result of +node+ (nil unless it succeeded).
    def result(node)
      entry!(node).result
    end

    # The error delivered when +node+ failed (nil unless it failed).
    def error(node)
      entry!(node).error
    end

    # For a blocked node, the failed ancestor that makes it impossible.
    # Nil for nodes in any other state.
    def blocked_by(node)
      entry!(node).blocked_by
    end

    # Nodes currently in the given +state+ (defaults to every state), in
    # topological order.
    def nodes_by_state(state = nil)
      @tsort.select { |node| state.nil? || @entries[node].state == state }
    end

    def pending_nodes;   nodes_by_state(:pending);   end
    def running_nodes;   nodes_by_state(:running);   end
    def succeeded_nodes; nodes_by_state(:succeeded); end
    def failed_nodes;    nodes_by_state(:failed);    end
    def blocked_nodes;   nodes_by_state(:blocked);   end

    # Immutable snapshot of every node's lifecycle state, keyed by node.
    def status_report
      report = {}
      @tsort.each { |node| report[node] = status(node) }
      report
    end

    # Start one round. Selects currently-ready nodes up to each group's
    # remaining quota (groups are independent and never share slots), marks
    # them running and records a real +:start+ event for each. Returns the
    # started nodes in topological order.
    #
    # Pass +limit: n+ to cap how many nodes this call starts overall, or an
    # explicit list with +nodes:+ (only ready, pending nodes are accepted).
    def dispatch(limit: nil, nodes: nil)
      candidates =
        if nodes
          nodes.map { |node| entry!(node) }
        else
          ready_nodes.map { |node| @entries[node] }
        end

      started = []
      slots = remaining_slots
      candidates.each do |entry|
        break if limit && started.size >= limit
        unless entry.state == :pending
          raise Error, "node #{entry.node.inspect} is not pending (#{entry.state})"
        end
        unless entry.ready?(@entries)
          raise Error, "node #{entry.node.inspect} is not ready"
        end
        group = entry.group
        if slots[group] <= 0
          if nodes
            raise Error, "no quota left for group #{group.inspect}"
          end
          next
        end
        entry.start!(tick)
        @running_count[group] += 1
        slots[group] -= 1
        record_event(:start, entry.node, group)
        started << entry.node
      end
      started
    end

    # Records the successful completion of a running +node+, storing its
    # +result+. Frees the node's group slot and records a +:finish+ event.
    def complete(node, result = nil)
      entry = require_running!(node)
      entry.finish!(:succeeded, tick, result, nil)
      release_slot(entry)
      record_event(:finish, node, entry.group, true, result)
      node
    end

    # Records the failure of a running +node+. Frees its group slot, emits a
    # +:finish+ event, then marks every still-pending descendant (anything
    # that transitively depends on +node+) as blocked on +node+. Other,
    # unrelated work stays schedulable.
    def fail(node, error = nil)
      entry = require_running!(node)
      entry.finish!(:failed, tick, nil, error)
      release_slot(entry)
      record_event(:finish, node, entry.group, false, nil, error)
      propagate_block(entry)
      node
    end

    # Append-only audit trail. Each event is a Hash with at least:
    # +:seq+, +:type+ (+:start+ or +:finish+), +:node+, +:group+ and
    # +:at+. Finish events also carry +:success+, and either +:result+ or
    # +:error+. Real starts and finishes can therefore be reconciled
    # against this report.
    def events
      @events.dup
    end

    # Monotonic timestamp recorded on the most recent start/finish event.
    # Read-only inspection; it advances only when real transitions happen.
    def now
      @clock
    end

    # Time a node actually started (nil if never dispatched).
    def started_at(node)
      entry!(node).started_at
    end

    # Time a node actually finished (nil unless completed or failed).
    def completed_at(node)
      entry!(node).completed_at
    end

    # True when no node is running and none can still make progress: every
    # node has reached a terminal state.
    def done?
      running_count.zero? && pending_nodes.empty?
    end

    private

    def normalize_quotas(quotas)
      normalized = {}
      quotas.each { |group, value| normalized[group] = Integer(value) }
      normalized
    end

    def build_graph
      @each_node.call do |node|
        next if @entries.key?(node)
        deps = []
        @each_child.call(node) { |child| deps << child unless deps.include?(child) }
        @entries[node] = Entry.new(node, deps, group_of(node))
      end

      @tsort = TSort.tsort(@each_node, @each_child)
      @entries.each_value { |entry| entry.group = group_of(entry.node) }

      # Every observed group gets a quota; explicit quotas win, otherwise the
      # group is single-slot unless a :default quota was supplied.
      fallback = @quotas.fetch(@default_group, 1)
      @entries.each_value do |entry|
        @quotas[entry.group] = @quotas.fetch(entry.group, fallback)
      end

      # Validate the whole graph up front: an unknown dependency is a
      # construction error, not a runtime surprise.
      @entries.each_value do |entry|
        entry.deps.each do |dep|
          unless @entries.key?(dep)
            raise Error, "unknown dependency #{dep.inspect} of #{entry.node.inspect}"
          end
        end
      end
    end

    def remaining_slots
      @quotas.each_key.with_object({}) do |group, slots|
        slots[group] = quota(group) - @running_count[group]
      end
    end

    def require_running!(node)
      entry = entry!(node)
      unless entry.state == :running
        raise Error, "node #{node.inspect} is not running (#{entry.state})"
      end
      entry
    end

    def release_slot(entry)
      @running_count[entry.group] -= 1
      @running_count.delete(entry.group) if @running_count[entry.group].zero?
    end

    def propagate_block(failed_entry)
      failed = failed_entry.node
      # Every node that (transitively) depends on the failed node is blocked.
      # Reverse edges point from a dependency to the nodes that consume it, so
      # a reachability walk finds all such victims regardless of ordering.
      seen = {}
      frontier = [failed]
      until frontier.empty?
        node = frontier.pop
        @reverse[node].each do |dependent|
          next if seen[dependent]
          seen[dependent] = true
          @entries[dependent].block!(failed)
          frontier << dependent
        end
      end
    end

    def build_reverse
      @reverse = Hash.new { |hash, key| hash[key] = [] }
      @entries.each_value do |entry|
        entry.deps.each { |dep| @reverse[dep] << entry.node }
      end
    end

    def entry!(node)
      @entries.fetch(node) { raise Error, "unknown node #{node.inspect}" }
    end

    def tick
      @clock += 1
    end

    def record_event(type, node, group, success = nil, result = nil, error = nil)
      event = { seq: @events.size, type: type, node: node, group: group, at: @clock }
      event[:success] = success unless success.nil?
      event[:result] = result unless result.nil?
      event[:error] = error unless error.nil?
      @events << event
      event
    end
  end
end
