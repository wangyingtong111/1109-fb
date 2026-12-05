# frozen_string_literal: true

require 'tsort'
require 'test/unit'

class TSortHash < Hash # :nodoc:
  include TSort
  alias tsort_each_node each_key
  def tsort_each_child(node, &block)
    fetch(node).each(&block)
  end
end

class TSortArray < Array # :nodoc:
  include TSort
  alias tsort_each_node each_index
  def tsort_each_child(node, &block)
    fetch(node).each(&block)
  end
end

# Graph whose child arrays name the upstream dependencies of each node
# and which can declare confirmed local substitutes per edge.
class FallbackGraph # :nodoc:
  include TSort

  def initialize(graph, substitutes={})
    @graph = graph
    @substitutes = substitutes
  end

  def tsort_each_node(&block)
    @graph.each_key(&block)
  end

  def tsort_each_child(node, &block)
    @graph.fetch(node).each(&block)
  end

  def tsort_fallback(node, dependency)
    (@substitutes[node] || {})[dependency]
  end
end

class TSortTest < Test::Unit::TestCase # :nodoc:
  def test_dag
    h = TSortHash[{1=>[2, 3], 2=>[3], 3=>[]}]
    assert_equal([3, 2, 1], h.tsort)
    assert_equal([[3], [2], [1]], h.strongly_connected_components)
  end

  def test_cycle
    h = TSortHash[{1=>[2], 2=>[3, 4], 3=>[2], 4=>[]}]
    assert_equal([[4], [2, 3], [1]],
      h.strongly_connected_components.map {|nodes| nodes.sort})
    assert_raise(TSort::Cyclic) { h.tsort }
  end

  def test_array
    a = TSortArray[[1], [0], [0], [2]]
    assert_equal([[0, 1], [2], [3]],
      a.strongly_connected_components.map {|nodes| nodes.sort})

    a = TSortArray[[], [0]]
    assert_equal([[0], [1]],
      a.strongly_connected_components.map {|nodes| nodes.sort})
  end

  def test_s_tsort
    g = {1=>[2, 3], 2=>[4], 3=>[2, 4], 4=>[]}
    each_node = lambda {|&b| g.each_key(&b) }
    each_child = lambda {|n, &b| g[n].each(&b) }
    assert_equal([4, 2, 3, 1], TSort.tsort(each_node, each_child))
    g = {1=>[2], 2=>[3, 4], 3=>[2], 4=>[]}
    assert_raise(TSort::Cyclic) { TSort.tsort(each_node, each_child) }
  end

  def test_s_tsort_each
    g = {1=>[2, 3], 2=>[4], 3=>[2, 4], 4=>[]}
    each_node = lambda {|&b| g.each_key(&b) }
    each_child = lambda {|n, &b| g[n].each(&b) }
    r = []
    TSort.tsort_each(each_node, each_child) {|n| r << n }
    assert_equal([4, 2, 3, 1], r)

    r = TSort.tsort_each(each_node, each_child).map {|n| n.to_s }
    assert_equal(['4', '2', '3', '1'], r)
  end

  def test_s_strongly_connected_components
    g = {1=>[2, 3], 2=>[4], 3=>[2, 4], 4=>[]}
    each_node = lambda {|&b| g.each_key(&b) }
    each_child = lambda {|n, &b| g[n].each(&b) }
    assert_equal([[4], [2], [3], [1]],
                 TSort.strongly_connected_components(each_node, each_child))
    g = {1=>[2], 2=>[3, 4], 3=>[2], 4=>[]}
    assert_equal([[4], [2, 3], [1]],
                 TSort.strongly_connected_components(each_node, each_child))
  end

  def test_s_each_strongly_connected_component
    g = {1=>[2, 3], 2=>[4], 3=>[2, 4], 4=>[]}
    each_node = lambda {|&b| g.each_key(&b) }
    each_child = lambda {|n, &b| g[n].each(&b) }
    r = []
    TSort.each_strongly_connected_component(each_node, each_child) {|scc|
      r << scc
    }
    assert_equal([[4], [2], [3], [1]], r)
    g = {1=>[2], 2=>[3, 4], 3=>[2], 4=>[]}
    r = []
    TSort.each_strongly_connected_component(each_node, each_child) {|scc|
      r << scc
    }
    assert_equal([[4], [2, 3], [1]], r)

    r = TSort.each_strongly_connected_component(each_node, each_child).map {|scc|
      scc.map(&:to_s)
    }
    assert_equal([['4'], ['2', '3'], ['1']], r)
  end

  def test_s_each_strongly_connected_component_from
    g = {1=>[2], 2=>[3, 4], 3=>[2], 4=>[]}
    each_child = lambda {|n, &b| g[n].each(&b) }
    r = []
    TSort.each_strongly_connected_component_from(1, each_child) {|scc|
      r << scc
    }
    assert_equal([[4], [2, 3], [1]], r)

    r = TSort.each_strongly_connected_component_from(1, each_child).map {|scc|
      scc.map(&:to_s)
    }
    assert_equal([['4'], ['2', '3'], ['1']], r)
  end
end

class TSortFailureReportTest < Test::Unit::TestCase # :nodoc:
  # A failed; B hard-depends on A; C may read a confirmed substitute for
  # A; D depends only on C; E reads both B and C.
  def graph(substitutes={})
    FallbackGraph.new(
      {a: [], b: [:a], c: [:a], d: [:c], e: [:b, :c]},
      substitutes
    )
  end

  def test_degradable_edge_keeps_consumer_and_its_successors_running
    report = graph(c: {a: 'confirmed-substitute-file'}).
      tsort_failure_report([:a])

    assert_equal([:a], report.failed_nodes)
    assert_equal([:b, :e], report.blocked_nodes)
    assert_equal([:c, :d], report.ready_nodes)
  end

  def test_report_statuses_follow_topological_order
    report = graph(c: {a: 'substitute'}).tsort_failure_report([:a])

    assert_equal([:a, :b, :c, :d, :e], report.map(&:node))
    assert_equal(:failed, report[:a].status)
    assert_equal(:blocked, report[:b].status)
    assert_equal(:ready, report[:c].status)
    assert_equal(:ready, report[:d].status)
    assert_equal(:blocked, report[:e].status)
  end

  def test_blocked_reason_is_traced_back_along_real_edges
    report = graph(c: {a: 'substitute'}).tsort_failure_report([:a])

    assert_equal([[:a, :b]], report[:b].blocked_paths.map(&:nodes))
    assert_equal([[:a, :b, :e]], report[:e].blocked_paths.map(&:nodes))
    assert_equal([:a], report[:e].origins)
    assert_equal(:a, report[:e].blocked_paths.first.origin)
    assert_equal(:e, report[:e].blocked_paths.first.node)
  end

  def test_fallback_records_the_confirmed_source_for_the_consumer
    report = graph(c: {a: 'confirmed-substitute-file'}).
      tsort_failure_report([:a])

    status = report[:c]
    assert(status.degraded?)
    assert_equal(1, status.fallbacks.size)
    fallback = status.fallbacks.first
    assert_equal(:c, fallback.node)
    assert_equal(:a, fallback.dependency)
    assert_equal('confirmed-substitute-file', fallback.source)
  end

  def test_successor_of_degraded_node_runs_without_pretending_to_degrade
    report = graph(c: {a: 'substitute'}).tsort_failure_report([:a])

    assert(report[:d].ready?)
    assert_equal(false, report[:d].degraded?)
    assert_empty(report[:d].fallbacks)
  end

  def test_missing_substitute_blocks_the_consumer_and_its_successors
    report = graph(c: {a: nil}).tsort_failure_report([:a])

    assert_equal([:b, :c, :d, :e], report.blocked_nodes)
    assert_empty(report.ready_nodes)
    assert(report[:c].blocked?)
    assert(report[:d].blocked?)
    assert_equal([[:a, :c, :d]], report[:d].blocked_paths.map(&:nodes))
    assert_equal([[:a, :b, :e], [:a, :c, :e]],
      report[:e].blocked_paths.map(&:nodes))
  end

  def test_false_fallback_is_treated_as_a_hard_edge
    report = graph(c: {a: false}).tsort_failure_report([:a])

    assert(report[:c].blocked?)
    assert_equal([:b, :c, :d, :e], report.blocked_nodes)
  end

  def test_failed_node_keeps_its_terminal_state_even_with_a_substitute
    with_dependency = FallbackGraph.new(
      {x: [], a: [:x], b: [:a]},
      a: {x: 'substitute'}
    )
    report = with_dependency.tsort_failure_report([:a])

    assert(report[:a].failed?)
    assert(report[:b].blocked?)
    assert_equal([[:a, :b]], report[:b].blocked_paths.map(&:nodes))
  end

  def test_fallback_can_replace_an_indirectly_blocked_dependency
    chain = FallbackGraph.new(
      {a: [], b: [:a], c: [:b]},
      c: {b: 'b-substitute'}
    )
    report = chain.tsort_failure_report([:a])

    assert(report[:b].blocked?)
    assert(report[:c].ready?)
    assert_equal('b-substitute', report[:c].fallbacks.first.source)
  end

  def test_graph_without_fallback_hook_treats_every_edge_as_mandatory
    plain = TSortHash[{a: [], b: [:a], c: [:a], d: [:c], e: [:b, :c]}]
    report = plain.tsort_failure_report([:a])

    assert_equal([:a], report.failed_nodes)
    assert_equal([:b, :c, :d, :e], report.blocked_nodes)
    assert_empty(report.ready_nodes)
    assert_equal([[:a, :b, :e], [:a, :c, :e]],
      report[:e].blocked_paths.map(&:nodes))
  end

  def test_degradable_edge_does_not_hide_other_dependencies
    both = FallbackGraph.new(
      {a: [], b: [:a], c: [:a], d: [], e: [:b, :c, :d]},
      c: {a: 'substitute'}
    )
    report = both.tsort_failure_report([:a])

    assert(report[:e].blocked?)
    assert_equal([[:a, :b, :e]], report[:e].blocked_paths.map(&:nodes))
    assert_equal([:c, :d], report.ready_nodes)
  end

  def test_same_origin_keeps_one_terminal_state_across_reports
    diamond = FallbackGraph.new(
      {a: [], b: [:a], c: [:a], e: [:b, :c]}
    )
    report = diamond.tsort_failure_report([:a])

    assert_equal([[:a, :b, :e], [:a, :c, :e]],
      report[:e].blocked_paths.map(&:nodes))
    assert_equal([:a], report[:e].origins)
    assert_equal([:a], report.failed_nodes)
    assert(report[:a].failed?)
    assert_equal(false, report[:a].blocked?)
  end

  def test_each_failed_dependency_is_reported_separately
    multi = FallbackGraph.new(
      {a: [], b: [], c: [:a, :b]}
    )
    report = multi.tsort_failure_report([:a, :b])

    assert_equal([:a, :b], report.failed_nodes)
    assert_equal([:c], report.blocked_nodes)
    assert_equal([[:a, :c], [:b, :c]],
      report[:c].blocked_paths.map(&:nodes))
    assert_equal([:a, :b], report[:c].origins)
  end

  def test_failure_report_without_failures_marks_everything_ready
    report = graph(c: {a: 'substitute'}).tsort_failure_report([])

    assert_empty(report.failed_nodes)
    assert_empty(report.blocked_nodes)
    assert_equal([:a, :b, :c, :d, :e], report.ready_nodes)
    assert_empty(report.degraded_nodes)
  end

  def test_disconnected_nodes_stay_ready
    with_extra = FallbackGraph.new(
      {a: [], b: [:a], c: [], d: []}
    )
    report = with_extra.tsort_failure_report([:a])

    assert_equal([:b], report.blocked_nodes)
    assert_equal([:c, :d], report.ready_nodes)
  end

  def test_failure_report_raises_on_cycle
    cyclic = FallbackGraph.new({a: [:b], b: [:a]})

    assert_raise(TSort::Cyclic) { cyclic.tsort_failure_report([:a]) }
  end

  def test_failure_report_raises_for_unknown_failed_node
    assert_raise(ArgumentError) { graph.tsort_failure_report([:z]) }
  end

  def test_module_function_accepts_fallback_callable
    g = {a: [], b: [:a], c: [:a], d: [:c], e: [:b, :c]}
    each_node = lambda {|&b| g.each_key(&b) }
    each_child = lambda {|n, &b| g[n].each(&b) }
    fallback = lambda {|node, dependency|
      (node == :c && dependency == :a) ? 'substitute' : nil
    }

    report = TSort.tsort_failure_report(
      each_node, each_child, [:a], fallback
    )

    assert_equal([:b, :e], report.blocked_nodes)
    assert_equal([:c, :d], report.ready_nodes)
    assert_equal('substitute', report[:c].fallbacks.first.source)
  end

  def test_module_function_without_fallback_propagates_to_all_downstream
    g = {a: [], b: [:a], c: [:a]}
    each_node = lambda {|&b| g.each_key(&b) }
    each_child = lambda {|n, &b| g[n].each(&b) }

    report = TSort.tsort_failure_report(each_node, each_child, [:a])

    assert_equal([:b, :c], report.blocked_nodes)
    assert_empty(report.ready_nodes)
  end
end

