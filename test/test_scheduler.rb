# frozen_string_literal: true

require 'tsort'
require 'tsort/scheduler'
require 'test/unit'

class SchedulerGraph < Hash # :nodoc:
  include TSort
  alias tsort_each_node each_key
  def tsort_each_child(node, &block)
    fetch(node).each(&block)
  end
end

def dep_graph(hash) # :nodoc:
  SchedulerGraph.new.merge!(hash)
end

class TSortSchedulerTest < Test::Unit::TestCase # :nodoc:
  # A produces an input of B (so B depends on A); C is independent.
  def abc_graph
    # node => its dependencies (TSort children).
    dep_graph(:a => [], :b => [:a], :c => [])
  end

  def test_first_round_releases_independent_and_root_only
    sched = TSort::Scheduler.new(abc_graph, quotas: { default: 2 })

    assert_equal([:a, :c], sched.ready_nodes.sort)
    started = sched.dispatch

    assert_equal([:a, :c], started.sort)
    assert_equal(:running, sched.status(:a))
    assert_equal(:running, sched.status(:c))
    # B must not be released: its only input (A) has not truly completed.
    assert_equal(:pending, sched.status(:b))
    assert_not_send([sched, :ready?, :b])
    assert_equal([], sched.ready_nodes)
  end

  def test_dependent_waits_for_real_completion_even_with_a_free_slot
    sched = TSort::Scheduler.new(abc_graph, quotas: { default: 2 })
    sched.dispatch # starts A and C

    # Nothing is ready while both inputs are merely running.
    assert_equal([], sched.dispatch)
    assert_equal(0, sched.events.count { |e| e[:node] == :b && e[:type] == :start })

    sched.complete(:a, 'a-result')

    # A truly finished: B is now ready and takes the remaining slot even
    # though C is still running.
    assert_equal([:b], sched.ready_nodes)
    assert_equal([:b], sched.dispatch)
    assert_equal(:running, sched.status(:c))
    assert_equal(:running, sched.status(:b))
    assert_equal('a-result', sched.result(:a))
  end

  def test_readiness_query_has_no_side_effects
    sched = TSort::Scheduler.new(abc_graph, quotas: { default: 2 })

    3.times { assert_equal([:a, :c], sched.ready_nodes.sort) }
    assert_equal(:pending, sched.status(:a))
    assert_equal(:pending, sched.status(:b))
    assert_equal(:pending, sched.status(:c))
    assert_equal([], sched.events)
    assert_equal(0, sched.now)
    assert(sched.ready?(:a))
    assert_equal(false, sched.ready?(:b))
    assert_equal([], sched.events)
  end

  def test_naming_or_running_never_confirms_completion
    sched = TSort::Scheduler.new(abc_graph, quotas: { default: 2 })
    sched.dispatch

    # A was started (its name appears in a start event) but never reported a
    # result; B must remain pending, not finished.
    assert_equal(:running, sched.status(:a))
    assert_equal(:pending, sched.status(:b))
    assert_nil(sched.result(:a))
    assert_nil(sched.completed_at(:a))
    assert_raise(TSort::Scheduler::Error) { sched.complete(:b) }
  end

  def test_failure_blocks_dependents_but_keeps_unrelated_work_running
    sched = TSort::Scheduler.new(abc_graph, quotas: { default: 2 })
    sched.dispatch # A and C running

    sched.fail(:a, RuntimeError.new('boom'))

    assert_equal(:failed, sched.status(:a))
    assert_equal(:blocked, sched.status(:b))
    assert_equal(:a, sched.blocked_by(:b))
    # C is unrelated and keeps running; its completion still works.
    assert_equal(:running, sched.status(:c))
    sched.complete(:c, 'c-result')
    assert_equal(:succeeded, sched.status(:c))

    assert_equal([:b], sched.blocked_nodes)
    assert_equal([:a], sched.failed_nodes)
    assert_equal([:c], sched.succeeded_nodes)
    assert(sched.done?)
    assert_equal([], sched.ready_nodes)
  end

  def test_blocking_propagates_through_a_chain
    graph = dep_graph(:a => [], :b => [:a], :c => [:b])
    sched = TSort::Scheduler.new(graph, quotas: { default: 1 })
    sched.dispatch
    sched.fail(:a)

    assert_equal(:failed, sched.status(:a))
    assert_equal(:blocked, sched.status(:b))
    # C depends transitively on A; it becomes blocked (possibly after B is
    # observed, the propagation is order-independent).
    assert_equal(:blocked, sched.status(:c))
    assert_equal(:a, sched.blocked_by(:c))
  end

  def test_resource_groups_never_borrow_each_others_slots
    # Two groups, each with its own quota.
    sched = TSort::Scheduler.new(
      abc_graph,
      quotas: { g1: 1, g2: 1 },
      groups: { a: :g1, b: :g1, c: :g2 }
    )

    started = sched.dispatch
    assert_equal([:a, :c], started.sort)
    # Both groups are saturated: A holds the only g1 slot, C the only g2.
    assert_equal(0, sched.available_slots(:g1))
    assert_equal(0, sched.available_slots(:g2))

    sched.complete(:c) # frees a g2 slot, not a g1 slot.
    assert_equal(1, sched.available_slots(:g2))
    assert_equal(0, sched.available_slots(:g1))
    # B is g1 and still cannot start because A (g1) is running.
    sched.complete(:a)
    assert_equal([:b], sched.dispatch)
    assert_equal(:g1, sched.group_of(:b))
  end

  def test_quota_caps_concurrency_within_one_group
    graph = dep_graph(a: [], b: [], c: [], d: [])
    sched = TSort::Scheduler.new(graph, quotas: { default: 2 })

    first = sched.dispatch
    assert_equal(2, first.size)
    assert_equal(2, sched.running_count)
    assert_equal({ default: 0 }, sched.available_slots)
    assert_equal([], sched.dispatch)

    sched.complete(first.first)
    assert_equal(1, sched.available_slots(:default))
    second = sched.dispatch
    assert_equal(1, second.size)
  end

  def test_dispatch_limit_and_explicit_nodes
    graph = dep_graph(a: [], b: [], c: [])
    sched = TSort::Scheduler.new(graph, quotas: { default: 3 })

    assert_equal([:a], sched.dispatch(limit: 1))
    assert_equal(:running, sched.status(:a))

    # Explicitly starting a not-yet-ready node is rejected.
    chain = dep_graph(x: [], y: [:x])
    chained = TSort::Scheduler.new(chain, quotas: { default: 1 })
    assert_raise(TSort::Scheduler::Error) { chained.dispatch(nodes: [:y]) }
    assert_equal([:x], chained.dispatch)
  end

  def test_events_reconcile_real_starts_and_finishes
    sched = TSort::Scheduler.new(abc_graph, quotas: { default: 2 })
    sched.dispatch
    sched.complete(:a, 42)
    sched.fail(:c, 'nope')

    types = sched.events.map { |e| [e[:type], e[:node]] }
    assert_include(types, [:start, :a])
    assert_include(types, [:start, :c])
    assert_include(types, [:finish, :a])
    assert_include(types, [:finish, :c])

    start_a = sched.events.find { |e| e[:type] == :start && e[:node] == :a }
    finish_a = sched.events.find { |e| e[:type] == :finish && e[:node] == :a }
    assert(finish_a[:at] > start_a[:at])
    assert_equal(true, finish_a[:success])
    assert_equal(42, finish_a[:result])

    finish_c = sched.events.find { |e| e[:type] == :finish && e[:node] == :c }
    assert_equal(false, finish_c[:success])
    assert_equal('nope', finish_c[:error])

    # Every finished node has a matching start at or before its finish.
    sched.events.each do |event|
      if event[:type] == :finish
        start = sched.events.find { |e| e[:type] == :start && e[:node] == event[:node] }
        assert(start)
        assert(start[:at] <= event[:at])
      end
    end
    assert_equal(sched.now, sched.events.last[:at])
  end

  def test_status_report_covers_undelivered_nodes
    sched = TSort::Scheduler.new(abc_graph, quotas: { default: 2 })
    report = sched.status_report

    assert_equal({ a: :pending, b: :pending, c: :pending }, report)
    sched.dispatch
    assert_equal(:running, sched.status_report[:a])
    assert_equal(:pending, sched.status_report[:b])
  end

  def test_shared_dependency_only_releases_after_its_completion
    # Both B and D consume A's output.
    graph = dep_graph(a: [], b: [:a], d: [:a], c: [])
    sched = TSort::Scheduler.new(graph, quotas: { default: 4 })

    assert_equal([:a, :c].sort, sched.ready_nodes.sort)
    sched.dispatch
    assert_equal(:pending, sched.status(:b))
    assert_equal(:pending, sched.status(:d))

    sched.complete(:a)
    assert_equal([:b, :d].sort, sched.ready_nodes.sort)
    sched.dispatch
    assert_equal(:running, sched.status(:b))
    assert_equal(:running, sched.status(:d))
  end

  def test_invalid_transitions_are_rejected
    sched = TSort::Scheduler.new(abc_graph, quotas: { default: 2 })
    assert_raise(TSort::Scheduler::Error) { sched.complete(:a) }
    sched.dispatch
    sched.complete(:a)
    assert_raise(TSort::Scheduler::Error) { sched.complete(:a) }
    assert_raise(TSort::Scheduler::Error) { sched.fail(:a) }
    assert_raise(TSort::Scheduler::Error) { sched.status(:unknown) }
  end

  def test_works_with_explicit_callables
    graph = { a: [], b: [:a] }
    each_node = lambda { |&block| graph.each_key(&block) }
    each_child = lambda { |node, &block| graph[node].each(&block) }
    sched = TSort::Scheduler.new(each_node: each_node, each_child: each_child,
                                 quotas: { default: 1 })

    assert_equal([:a], sched.ready_nodes)
    sched.dispatch
    sched.complete(:a)
    assert_equal([:b], sched.ready_nodes)
  end

  def test_cyclic_graph_raises_at_construction
    graph = dep_graph(1 => [2], 2 => [1])
    assert_raise(TSort::Cyclic) do
      TSort::Scheduler.new(graph, quotas: { default: 1 })
    end
  end

  def test_serial_tsort_still_available_for_linear_callers
    graph = dep_graph(a: [], b: [:a], c: [:b])
    assert_equal([:a, :b, :c], graph.tsort)
    sched = TSort::Scheduler.new(graph, quotas: { default: 1 })
    assert_equal([:a, :b, :c], sched.tsort)
  end
end
