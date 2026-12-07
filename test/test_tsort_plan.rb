# frozen_string_literal: true

require "tsort"
require "test/unit"

# A graph whose child accessor raises for nodes outside the current round.
# This proves a plan only follows edges leaving selected nodes.
class RestrictedGraph
  include TSort

  # node => children
  DEFAULT_EDGES = {
    a: [:x, :b],   # branch 1 reaches external :x through internal :b
    b: [:x],       # branch 2 reaches external :x directly
    c: [:y],       # branch blocked by a different external node
    p: [:q],       # internal cycle p <-> q
    q: [:p, :z],   # q also depends on a delivered external node
    f: [],         # healthy branch
    g: [:f],
  }

  def initialize(edges = DEFAULT_EDGES, external_nodes = [:x, :y, :z])
    @edges = edges
    @external_nodes = external_nodes
    @calls = []
  end

  attr_reader :calls

  def tsort_each_node(&block)
    @edges.each_key(&block)
  end

  def tsort_each_child(node, &block)
    if @external_nodes.include?(node)
      raise "tsort_each_child must not be called for external #{node.inspect}"
    end
    @calls << node
    @edges.fetch(node).each(&block)
  end
end

# An external state observation that counts how many times it is read.
class CountingObservation
  def initialize(states)
    @states = states
    @reads = 0
  end

  attr_reader :reads

  def each(&block)
    @states.each do |node, state|
      @reads += 1
      block.call(node, state)
    end
  end
end

class TSortPlanTest < Test::Unit::TestCase
  SELECTED = [:a, :b, :c, :p, :q, :f, :g]

  def waiting_plan
    graph = RestrictedGraph.new
    plan = graph.tsort_plan(SELECTED, x: :waiting, y: :waiting, z: :delivered)
    [graph, plan]
  end

  def test_lists_executable_and_blocked_disjoint_sets
    _graph, plan = waiting_plan
    assert_equal([:f, :g], plan.executable)
    assert_equal([:b, :a, :c, :p, :q], plan.blocked)
    assert_equal(SELECTED.sort, (plan.executable + plan.blocked).sort)
    assert(plan.executable.all? {|node| plan.executable?(node)})
    assert(plan.blocked.all? {|node| plan.blocked?(node)})
  end

  def test_healthy_branch_keeps_topological_order
    _graph, plan = waiting_plan
    assert_operator plan.executable.index(:f), :<, plan.executable.index(:g)
  end

  def test_child_accessor_only_called_for_selected_nodes
    graph, plan = waiting_plan
    assert_equal(SELECTED.sort, graph.calls.sort)
    assert_equal(SELECTED.size, graph.calls.size)
    assert_not_block_called graph.calls
    # Every recorded edge leaves a selected node.
    assert(plan.all_edges.all? {|edge| SELECTED.include?(edge.source)})
  end

  def test_direct_waiting_external_reason_uses_real_edge
    _graph, plan = waiting_plan
    reason = plan.reason_for(:b)
    assert_equal(:b, reason.node)
    cause = reason.causes.first
    assert(cause.external?)
    assert_equal(:x, cause.external)
    assert_equal([TSort::Plan::Edge.new(:b, :x)], cause.edge_path)
  end

  def test_indirect_branch_chains_reason_through_internal_node
    _graph, plan = waiting_plan
    reason = plan.reason_for(:a)
    chained = reason.causes.find {|cause| cause.edge_path.size == 2}
    assert_not_nil(chained)
    assert_equal(:x, chained.external)
    assert_equal([:a, :b, :x],
                 chained.edge_path.flat_map {|edge| [edge.source, edge.child]}.uniq)
    assert_equal([TSort::Plan::Edge.new(:a, :b),
                  TSort::Plan::Edge.new(:b, :x)],
                 chained.edge_path)
  end

  def test_reason_paths_include_node_and_edge_chains
    _graph, plan = waiting_plan
    paths = plan.reason_for(:a).paths
    chain = paths.find {|nodes, _edges| nodes == [:a, :b, :x]}
    assert_not_nil(chain)
    nodes, edges = chain
    assert_equal([:a, :b, :x], nodes)
    assert_equal([TSort::Plan::Edge.new(:a, :b),
                  TSort::Plan::Edge.new(:b, :x)], edges)
  end

  def test_waiting_external_impact_follows_dependency_chain
    _graph, plan = waiting_plan
    assert_equal([:a, :b], plan.impact_of(:x))
    assert_equal([:c], plan.impact_of(:y))
    assert_equal(
      {x: [:a, :b], y: [:c]},
      plan.waiting_externals.each_with_object({}) {|dep, hash|
        hash[dep.node] = plan.impact_of(dep.node)
      })
  end

  def test_delivered_external_is_reported_as_satisfied
    _graph, plan = waiting_plan
    assert_equal([:z], plan.satisfied_externals.map(&:node))
    dependency = plan.external_dependency(:z)
    assert(dependency.delivered?)
    assert_equal([TSort::Plan::Edge.new(:q, :z)], dependency.edges)
    assert_equal([:x, :y], plan.waiting_externals.map(&:node))
  end

  def test_real_cycle_reported_independently_of_satisfied_external
    _graph, plan = waiting_plan
    assert_equal(1, plan.cycles.size)
    cycle = plan.cycles.first
    assert_equal([:p, :q], cycle.nodes.sort)
    assert(plan.reason_for(:p).cycle?)
    assert(plan.reason_for(:q).cycle?)
    # q's delivered external edge is still audited separately.
    assert_equal([TSort::Plan::Edge.new(:q, :z)],
                 plan.external_dependency(:z).edges)
    cycle_edges = cycle.edges.map {|edge| [edge.source, edge.child]}
    assert_include(cycle_edges, [:p, :q])
    assert_include(cycle_edges, [:q, :p])
  end

  def test_delivered_external_allows_dependent_nodes_to_run
    graph = RestrictedGraph.new
    plan = graph.tsort_plan(SELECTED, x: :delivered, y: :waiting, z: :delivered)
    assert_equal([:b, :a, :f, :g], plan.executable)
    assert_equal([:c, :p, :q], plan.blocked)
    assert_nil(plan.reason_for(:a))
    assert_nil(plan.reason_for(:b))
    assert_equal([:x, :z], plan.satisfied_externals.map(&:node))
  end

  def test_executable_order_matches_induced_tsort
    graph = RestrictedGraph.new
    states = {x: :delivered, y: :delivered, z: :delivered}
    plan = graph.tsort_plan(SELECTED, states)
    induced_each_node = lambda {|&block| SELECTED.each(&block) }
    induced_each_child = lambda {|node, &block|
      RestrictedGraph::DEFAULT_EDGES[node].select {|child|
        SELECTED.include?(child)
      }.each(&block)
    }
    # The induced graph still contains the p/q cycle; take the SCC order and
    # keep only the singleton components, exactly like Plan#executable does.
    expected = TSort.strongly_connected_components(
      induced_each_node, induced_each_child)
      .select {|component| component.size == 1}
      .flatten
    assert_equal(expected, plan.executable)
    assert_equal([:p, :q], plan.blocked)
  end

  def test_external_node_becomes_member_and_uses_real_child_edges
    round_one = RestrictedGraph.new
    first_plan = round_one.tsort_plan(
      SELECTED, x: :waiting, y: :waiting, z: :delivered)

    edges = RestrictedGraph::DEFAULT_EDGES.merge(x: [:y])
    round_two_graph = RestrictedGraph.new(edges, [:y, :z])
    second_plan = round_two_graph.tsort_plan(
      SELECTED + [:x], y: :waiting, z: :delivered)

    # x is now a selected node whose real edges are observed.
    assert_include(round_two_graph.calls, :x)
    assert_include(second_plan.selected, :x)
    assert_include(second_plan.internal_edges,
                   TSort::Plan::Edge.new(:b, :x))
    assert_include(second_plan.internal_edges,
                   TSort::Plan::Edge.new(:a, :x))
    assert_include(second_plan.external_dependency(:y).edges,
                   TSort::Plan::Edge.new(:x, :y))
    assert_blocked second_plan, :x
    reason = second_plan.reason_for(:b)
    assert_equal([TSort::Plan::Edge.new(:b, :x),
                  TSort::Plan::Edge.new(:x, :y)],
                 reason.causes.first.edge_path)

    # The previously saved reasons keep pointing at the old confirmed edges.
    old_reason = first_plan.reason_for(:b)
    assert_equal([TSort::Plan::Edge.new(:b, :x)],
                 old_reason.causes.first.edge_path)
  end

  def test_queries_do_not_re_read_external_state
    observation = CountingObservation.new(
      x: :waiting, y: :waiting, z: :delivered)
    graph = RestrictedGraph.new
    plan = graph.tsort_plan(SELECTED, observation)
    reads_after_build = observation.reads
    assert(reads_after_build > 0)
    plan.executable
    plan.blocked
    plan.reasons
    plan.waiting_externals
    plan.satisfied_externals
    plan.impact_of(:x)
    plan.reason_for(:a)
    plan.to_h
    assert_equal(reads_after_build, observation.reads)
  end

  def test_module_function_accepts_callable_each_child
    edges = RestrictedGraph::DEFAULT_EDGES
    calls = []
    each_child = lambda {|node, &block|
      if [:x, :y, :z].include?(node)
        raise "callable reached external #{node.inspect}"
      end
      calls << node
      edges.fetch(node).each(&block)
    }
    plan = TSort.plan(each_child, SELECTED,
                      x: :waiting, y: :waiting, z: :delivered)
    assert_equal([:f, :g], plan.executable)
    assert_equal(SELECTED.sort, calls.sort)
  end

  def test_missing_external_state_is_rejected
    graph = RestrictedGraph.new
    error = assert_raise(ArgumentError) do
      graph.tsort_plan(SELECTED, x: :waiting, z: :delivered)
    end
    assert_match(/:y/, error.message)
  end

  def test_unknown_external_state_is_rejected
    graph = RestrictedGraph.new
    error = assert_raise(ArgumentError) do
      graph.tsort_plan(SELECTED, x: :maybe, y: :waiting, z: :delivered)
    end
    assert_match(/maybe/, error.message)
  end

  def test_state_aliases_are_normalized
    graph = RestrictedGraph.new
    plan = graph.tsort_plan(SELECTED,
                            x: :pending, y: :ready, z: :done)
    assert_equal(:waiting, plan.external_dependency(:x).state)
    assert_equal(:delivered, plan.external_dependency(:y).state)
    assert_equal(:delivered, plan.external_dependency(:z).state)
    # x still waits, so a and b stay blocked; delivered y frees c.
    assert_equal([:c, :f, :g], plan.executable)
    assert_equal([:b, :a, :p, :q], plan.blocked)
  end

  def test_string_nodes_and_string_states_are_supported
    edges = {"a" => ["x", "b"], "b" => ["x"], "c" => []}
    each_child = lambda {|node, &block| edges.fetch(node).each(&block)}
    plan = TSort.plan(each_child, ["a", "b", "c"], {"x" => "pending"})
    assert_equal(["c"], plan.executable)
    assert_equal(["b", "a"], plan.blocked)
    assert_equal(:waiting, plan.external_dependency("x").state)
    assert(TSort::Plan::STATE_ALIASES.frozen?)

    delivered = TSort.plan(each_child, ["a", "b", "c"], {"x" => "done"})
    assert_equal(["b", "a", "c"], delivered.executable)
  end

  def test_returned_collections_are_frozen_or_copies
    _graph, plan = waiting_plan
    assert(plan.frozen?)
    assert(plan.executable.frozen?)
    assert(plan.reasons.first.frozen?)
    assert(plan.all_edges.first.frozen?)
    impact = plan.impact_of(:x)
    impact << :mutated
    assert_equal([:a, :b], plan.impact_of(:x))
  end

  def test_empty_selection
    graph = RestrictedGraph.new
    plan = graph.tsort_plan([], {})
    assert_equal([], plan.selected)
    assert_equal([], plan.executable)
    assert_equal([], plan.blocked)
    assert_equal([], graph.calls)
  end

  def test_self_loop_is_a_cycle
    edges = {s: [:s], h: []}
    graph = RestrictedGraph.new(edges, [])
    plan = graph.tsort_plan([:s, :h], {})
    assert_equal([:h], plan.executable)
    assert_blocked plan, :s
    assert(plan.reason_for(:s).cycle?)
    assert_equal([:s], plan.cycles.first.nodes)
  end

  def test_duplicate_child_edges_are_deduplicated_in_adjacency
    edges = {a: [:x, :x, :b], b: [:x]}
    graph = RestrictedGraph.new(edges, [:x, :y, :z])
    plan = graph.tsort_plan([:a, :b], x: :waiting)
    reason = plan.reason_for(:a)
    direct = reason.causes.select {|cause| cause.edge_path.size == 1}
    assert_equal(1, direct.size)
  end

  def test_to_h_is_serializable_audit_report
    _graph, plan = waiting_plan
    report = plan.to_h
    assert_equal(SELECTED, report[:selected])
    assert_equal([:f, :g], report[:executable])
    blocked_report = report[:reasons].find {|entry| entry[:node] == :b}
    assert_equal(:external, blocked_report[:causes].first[:kind])
    assert_equal(:x, blocked_report[:causes].first[:external])
    assert_equal({source: :b, child: :x},
                 blocked_report[:causes].first[:edges].first)
    assert_equal(:waiting, report[:waiting_externals].first[:state])
    assert_equal(:delivered, report[:satisfied_externals].first[:state])
  end

  private

  def assert_not_block_called(calls)
    assert_not_include(calls, :x)
    assert_not_include(calls, :y)
    assert_not_include(calls, :z)
  end

  def assert_blocked(plan, node)
    assert(plan.blocked?(node))
    assert_not_nil(plan.reason_for(node))
  end
end
