# frozen_string_literal: true

#--
# tsort.rb - provides a module for topological sorting and strongly connected components.
#++
#

#
# TSort implements topological sorting using Tarjan's algorithm for
# strongly connected components.
#
# TSort is designed to be able to be used with any object which can be
# interpreted as a directed graph.
#
# TSort requires two methods to interpret an object as a graph,
# tsort_each_node and tsort_each_child.
#
# * tsort_each_node is used to iterate for all nodes over a graph.
# * tsort_each_child is used to iterate for child nodes of a given node.
#
# The equality of nodes are defined by eql? and hash since
# TSort uses Hash internally.
#
# == A Simple Example
#
# The following example demonstrates how to mix the TSort module into an
# existing class (in this case, Hash). Here, we're treating each key in
# the hash as a node in the graph, and so we simply alias the required
# #tsort_each_node method to Hash's #each_key method. For each key in the
# hash, the associated value is an array of the node's child nodes. This
# choice in turn leads to our implementation of the required #tsort_each_child
# method, which fetches the array of child nodes and then iterates over that
# array using the user-supplied block.
#
#   require 'tsort'
#
#   class Hash
#     include TSort
#     alias tsort_each_node each_key
#     def tsort_each_child(node, &block)
#       fetch(node).each(&block)
#     end
#   end
#
#   {1=>[2, 3], 2=>[3], 3=>[], 4=>[]}.tsort
#   #=> [3, 2, 1, 4]
#
#   {1=>[2], 2=>[3, 4], 3=>[2], 4=>[]}.strongly_connected_components
#   #=> [[4], [2, 3], [1]]
#
# == A More Realistic Example
#
# A very simple `make' like tool can be implemented as follows:
#
#   require 'tsort'
#
#   class Make
#     def initialize
#       @dep = {}
#       @dep.default = []
#     end
#
#     def rule(outputs, inputs=[], &block)
#       triple = [outputs, inputs, block]
#       outputs.each {|f| @dep[f] = [triple]}
#       @dep[triple] = inputs
#     end
#
#     def build(target)
#       each_strongly_connected_component_from(target) {|ns|
#         if ns.length != 1
#           fs = ns.delete_if {|n| Array === n}
#           raise TSort::Cyclic.new("cyclic dependencies: #{fs.join ', '}")
#         end
#         n = ns.first
#         if Array === n
#           outputs, inputs, block = n
#           inputs_time = inputs.map {|f| File.mtime f}.max
#           begin
#             outputs_time = outputs.map {|f| File.mtime f}.min
#           rescue Errno::ENOENT
#             outputs_time = nil
#           end
#           if outputs_time == nil ||
#              inputs_time != nil && outputs_time <= inputs_time
#             sleep 1 if inputs_time != nil && inputs_time.to_i == Time.now.to_i
#             block.call
#           end
#         end
#       }
#     end
#
#     def tsort_each_child(node, &block)
#       @dep[node].each(&block)
#     end
#     include TSort
#   end
#
#   def command(arg)
#     print arg, "\n"
#     system arg
#   end
#
#   m = Make.new
#   m.rule(%w[t1]) { command 'date > t1' }
#   m.rule(%w[t2]) { command 'date > t2' }
#   m.rule(%w[t3]) { command 'date > t3' }
#   m.rule(%w[t4], %w[t1 t3]) { command 'cat t1 t3 > t4' }
#   m.rule(%w[t5], %w[t4 t2]) { command 'cat t4 t2 > t5' }
#   m.build('t5')
#
# == Bugs
#
# * 'tsort.rb' is wrong name because this library uses
#   Tarjan's algorithm for strongly connected components.
#   Although 'strongly_connected_components.rb' is correct but too long.
#
# == References
#
# R. E. Tarjan, "Depth First Search and Linear Graph Algorithms",
# <em>SIAM Journal on Computing</em>, Vol. 1, No. 2, pp. 146-160, June 1972.
#

module TSort

  # The version string.
  VERSION = "0.2.0"

  # Exception class to be raised when a cycle is found.
  class Cyclic < StandardError
  end

  # Returns a topologically sorted array of nodes.
  # The array is sorted from children to parents, i.e.
  # the first element has no child and the last node has no parent.
  #
  # If there is a cycle, TSort::Cyclic is raised.
  #
  #   class G
  #     include TSort
  #     def initialize(g)
  #       @g = g
  #     end
  #     def tsort_each_child(n, &b) @g[n].each(&b) end
  #     def tsort_each_node(&b) @g.each_key(&b) end
  #   end
  #
  #   graph = G.new({1=>[2, 3], 2=>[4], 3=>[2, 4], 4=>[]})
  #   p graph.tsort #=> [4, 2, 3, 1]
  #
  #   graph = G.new({1=>[2], 2=>[3, 4], 3=>[2], 4=>[]})
  #   p graph.tsort # raises TSort::Cyclic
  #
  def tsort
    each_node = method(:tsort_each_node)
    each_child = method(:tsort_each_child)
    TSort.tsort(each_node, each_child)
  end

  # Returns a topologically sorted array of nodes.
  # The array is sorted from children to parents, i.e.
  # the first element has no child and the last node has no parent.
  #
  # The graph is represented by _each_node_ and _each_child_.
  # _each_node_ should have +call+ method which yields for each node in the graph.
  # _each_child_ should have +call+ method which takes a node argument and yields for each child node.
  #
  # If there is a cycle, TSort::Cyclic is raised.
  #
  #   g = {1=>[2, 3], 2=>[4], 3=>[2, 4], 4=>[]}
  #   each_node = lambda {|&b| g.each_key(&b) }
  #   each_child = lambda {|n, &b| g[n].each(&b) }
  #   p TSort.tsort(each_node, each_child) #=> [4, 2, 3, 1]
  #
  #   g = {1=>[2], 2=>[3, 4], 3=>[2], 4=>[]}
  #   each_node = lambda {|&b| g.each_key(&b) }
  #   each_child = lambda {|n, &b| g[n].each(&b) }
  #   p TSort.tsort(each_node, each_child) # raises TSort::Cyclic
  #
  def self.tsort(each_node, each_child)
    tsort_each(each_node, each_child).to_a
  end

  # The iterator version of the #tsort method.
  # <tt><em>obj</em>.tsort_each</tt> is similar to <tt><em>obj</em>.tsort.each</tt>, but
  # modification of _obj_ during the iteration may lead to unexpected results.
  #
  # #tsort_each returns +nil+.
  # If there is a cycle, TSort::Cyclic is raised.
  #
  #   class G
  #     include TSort
  #     def initialize(g)
  #       @g = g
  #     end
  #     def tsort_each_child(n, &b) @g[n].each(&b) end
  #     def tsort_each_node(&b) @g.each_key(&b) end
  #   end
  #
  #   graph = G.new({1=>[2, 3], 2=>[4], 3=>[2, 4], 4=>[]})
  #   graph.tsort_each {|n| p n }
  #   #=> 4
  #   #   2
  #   #   3
  #   #   1
  #
  def tsort_each(&block) # :yields: node
    each_node = method(:tsort_each_node)
    each_child = method(:tsort_each_child)
    TSort.tsort_each(each_node, each_child, &block)
  end

  # The iterator version of the TSort.tsort method.
  #
  # The graph is represented by _each_node_ and _each_child_.
  # _each_node_ should have +call+ method which yields for each node in the graph.
  # _each_child_ should have +call+ method which takes a node argument and yields for each child node.
  #
  #   g = {1=>[2, 3], 2=>[4], 3=>[2, 4], 4=>[]}
  #   each_node = lambda {|&b| g.each_key(&b) }
  #   each_child = lambda {|n, &b| g[n].each(&b) }
  #   TSort.tsort_each(each_node, each_child) {|n| p n }
  #   #=> 4
  #   #   2
  #   #   3
  #   #   1
  #
  def self.tsort_each(each_node, each_child) # :yields: node
    return to_enum(__method__, each_node, each_child) unless block_given?

    each_strongly_connected_component(each_node, each_child) {|component|
      if component.size == 1
        yield component.first
      else
        raise Cyclic.new("topological sort failed: #{component.inspect}")
      end
    }
  end

  # Returns strongly connected components as an array of arrays of nodes.
  # The array is sorted from children to parents.
  # Each elements of the array represents a strongly connected component.
  #
  #   class G
  #     include TSort
  #     def initialize(g)
  #       @g = g
  #     end
  #     def tsort_each_child(n, &b) @g[n].each(&b) end
  #     def tsort_each_node(&b) @g.each_key(&b) end
  #   end
  #
  #   graph = G.new({1=>[2, 3], 2=>[4], 3=>[2, 4], 4=>[]})
  #   p graph.strongly_connected_components #=> [[4], [2], [3], [1]]
  #
  #   graph = G.new({1=>[2], 2=>[3, 4], 3=>[2], 4=>[]})
  #   p graph.strongly_connected_components #=> [[4], [2, 3], [1]]
  #
  def strongly_connected_components
    each_node = method(:tsort_each_node)
    each_child = method(:tsort_each_child)
    TSort.strongly_connected_components(each_node, each_child)
  end

  # Returns strongly connected components as an array of arrays of nodes.
  # The array is sorted from children to parents.
  # Each elements of the array represents a strongly connected component.
  #
  # The graph is represented by _each_node_ and _each_child_.
  # _each_node_ should have +call+ method which yields for each node in the graph.
  # _each_child_ should have +call+ method which takes a node argument and yields for each child node.
  #
  #   g = {1=>[2, 3], 2=>[4], 3=>[2, 4], 4=>[]}
  #   each_node = lambda {|&b| g.each_key(&b) }
  #   each_child = lambda {|n, &b| g[n].each(&b) }
  #   p TSort.strongly_connected_components(each_node, each_child)
  #   #=> [[4], [2], [3], [1]]
  #
  #   g = {1=>[2], 2=>[3, 4], 3=>[2], 4=>[]}
  #   each_node = lambda {|&b| g.each_key(&b) }
  #   each_child = lambda {|n, &b| g[n].each(&b) }
  #   p TSort.strongly_connected_components(each_node, each_child)
  #   #=> [[4], [2, 3], [1]]
  #
  def self.strongly_connected_components(each_node, each_child)
    each_strongly_connected_component(each_node, each_child).to_a
  end

  # The iterator version of the #strongly_connected_components method.
  # <tt><em>obj</em>.each_strongly_connected_component</tt> is similar to
  # <tt><em>obj</em>.strongly_connected_components.each</tt>, but
  # modification of _obj_ during the iteration may lead to unexpected results.
  #
  # #each_strongly_connected_component returns +nil+.
  #
  #   class G
  #     include TSort
  #     def initialize(g)
  #       @g = g
  #     end
  #     def tsort_each_child(n, &b) @g[n].each(&b) end
  #     def tsort_each_node(&b) @g.each_key(&b) end
  #   end
  #
  #   graph = G.new({1=>[2, 3], 2=>[4], 3=>[2, 4], 4=>[]})
  #   graph.each_strongly_connected_component {|scc| p scc }
  #   #=> [4]
  #   #   [2]
  #   #   [3]
  #   #   [1]
  #
  #   graph = G.new({1=>[2], 2=>[3, 4], 3=>[2], 4=>[]})
  #   graph.each_strongly_connected_component {|scc| p scc }
  #   #=> [4]
  #   #   [2, 3]
  #   #   [1]
  #
  def each_strongly_connected_component(&block) # :yields: nodes
    each_node = method(:tsort_each_node)
    each_child = method(:tsort_each_child)
    TSort.each_strongly_connected_component(each_node, each_child, &block)
  end

  # The iterator version of the TSort.strongly_connected_components method.
  #
  # The graph is represented by _each_node_ and _each_child_.
  # _each_node_ should have +call+ method which yields for each node in the graph.
  # _each_child_ should have +call+ method which takes a node argument and yields for each child node.
  #
  #   g = {1=>[2, 3], 2=>[4], 3=>[2, 4], 4=>[]}
  #   each_node = lambda {|&b| g.each_key(&b) }
  #   each_child = lambda {|n, &b| g[n].each(&b) }
  #   TSort.each_strongly_connected_component(each_node, each_child) {|scc| p scc }
  #   #=> [4]
  #   #   [2]
  #   #   [3]
  #   #   [1]
  #
  #   g = {1=>[2], 2=>[3, 4], 3=>[2], 4=>[]}
  #   each_node = lambda {|&b| g.each_key(&b) }
  #   each_child = lambda {|n, &b| g[n].each(&b) }
  #   TSort.each_strongly_connected_component(each_node, each_child) {|scc| p scc }
  #   #=> [4]
  #   #   [2, 3]
  #   #   [1]
  #
  def self.each_strongly_connected_component(each_node, each_child) # :yields: nodes
    return to_enum(__method__, each_node, each_child) unless block_given?

    id_map = {}
    stack = []
    each_node.call {|node|
      unless id_map.include? node
        each_strongly_connected_component_from(node, each_child, id_map, stack) {|c|
          yield c
        }
      end
    }
    nil
  end

  # Iterates over strongly connected component in the subgraph reachable from
  # _node_.
  #
  # Return value is unspecified.
  #
  # #each_strongly_connected_component_from doesn't call #tsort_each_node.
  #
  #   class G
  #     include TSort
  #     def initialize(g)
  #       @g = g
  #     end
  #     def tsort_each_child(n, &b) @g[n].each(&b) end
  #     def tsort_each_node(&b) @g.each_key(&b) end
  #   end
  #
  #   graph = G.new({1=>[2, 3], 2=>[4], 3=>[2, 4], 4=>[]})
  #   graph.each_strongly_connected_component_from(2) {|scc| p scc }
  #   #=> [4]
  #   #   [2]
  #
  #   graph = G.new({1=>[2], 2=>[3, 4], 3=>[2], 4=>[]})
  #   graph.each_strongly_connected_component_from(2) {|scc| p scc }
  #   #=> [4]
  #   #   [2, 3]
  #
  def each_strongly_connected_component_from(node, id_map={}, stack=[], &block) # :yields: nodes
    TSort.each_strongly_connected_component_from(node, method(:tsort_each_child), id_map, stack, &block)
  end

  # Iterates over strongly connected components in a graph.
  # The graph is represented by _node_ and _each_child_.
  #
  # _node_ is the first node.
  # _each_child_ should have +call+ method which takes a node argument
  # and yields for each child node.
  #
  # Return value is unspecified.
  #
  # #TSort.each_strongly_connected_component_from is a class method and
  # it doesn't need a class to represent a graph which includes TSort.
  #
  #   graph = {1=>[2], 2=>[3, 4], 3=>[2], 4=>[]}
  #   each_child = lambda {|n, &b| graph[n].each(&b) }
  #   TSort.each_strongly_connected_component_from(1, each_child) {|scc|
  #     p scc
  #   }
  #   #=> [4]
  #   #   [2, 3]
  #   #   [1]
  #
  def self.each_strongly_connected_component_from(node, each_child, id_map={}, stack=[]) # :yields: nodes
    return to_enum(__method__, node, each_child, id_map, stack) unless block_given?

    minimum_id = node_id = id_map[node] = id_map.size
    stack_length = stack.length
    stack << node

    each_child.call(node) {|child|
      if id_map.include? child
        child_id = id_map[child]
        minimum_id = child_id if child_id && child_id < minimum_id
      else
        sub_minimum_id =
          each_strongly_connected_component_from(child, each_child, id_map, stack) {|c|
            yield c
          }
        minimum_id = sub_minimum_id if sub_minimum_id < minimum_id
      end
    }

    if node_id == minimum_id
      component = stack.slice!(stack_length .. -1)
      component.each {|n| id_map[n] = nil}
      yield component
    end

    minimum_id
  end

  # Describes a dependency edge whose upstream result is unavailable but
  # whose consumer has a confirmed local substitute, so the consumer can
  # still be scheduled.
  #
  # +node+ is the consumer of the edge (the node which declared the
  # dependency), +dependency+ is the unavailable upstream node and
  # +source+ is the substitute source object returned by
  # #tsort_fallback. The stage which actually adopts the substitute data
  # can verify +source+ itself.
  class Fallback
    # The node which continues by consuming the substitute.
    attr_reader :node

    # The unavailable dependency the substitute replaces.
    attr_reader :dependency

    # The substitute source object supplied by #tsort_fallback.
    attr_reader :source

    def initialize(node, dependency, source) # :nodoc:
      @node = node
      @dependency = dependency
      @source = source
    end

    def inspect # :nodoc:
      "#<#{self.class}: #{node.inspect} uses fallback #{source.inspect} " \
        "for #{dependency.inspect}>"
    end

    alias to_s inspect
  end

  # Describes one concrete edge path which keeps a node blocked.
  #
  # The path follows real dependency edges only: it starts at an
  # originally failed node and ends at the blocked node.
  class BlockedPath
    # The nodes on the path, from the originally failed node to the
    # blocked node, in that order.
    attr_reader :nodes

    def initialize(nodes) # :nodoc:
      @nodes = nodes
    end

    # The originally failed node at the beginning of the path.
    def origin
      nodes.first
    end

    # The blocked node at the end of the path.
    def node
      nodes.last
    end

    def ==(other) # :nodoc:
      BlockedPath === other && nodes == other.nodes
    end
    alias eql? ==

    def hash # :nodoc:
      nodes.hash
    end

    def inspect # :nodoc:
      "#<#{self.class}: #{nodes.map(&:inspect).join(' -> ')}>"
    end

    alias to_s inspect
  end

  # The terminal planning state of one node after failure propagation.
  #
  # +status+ is one of:
  #
  # [:failed]  the node itself was reported as failed.
  # [:blocked] at least one hard dependency cannot be satisfied and no
  #            confirmed substitute exists for it.
  # [:ready]   every dependency is satisfied; the node can be scheduled.
  #
  # A +ready+ node which relied on at least one substitute is said to be
  # degraded: #degraded? returns true and #fallbacks lists the adopted
  # substitutes.
  class NodeStatus
    # The node this status belongs to.
    attr_reader :node

    # The terminal state as a Symbol (+:failed+, +:blocked+ or +:ready+).
    attr_reader :status

    # The BlockedPath objects explaining why the node is blocked.
    # Empty unless #blocked? is true.
    attr_reader :blocked_paths

    # The Fallback objects the node actually adopted. Empty unless the
    # node continued through substitutes.
    attr_reader :fallbacks

    def initialize(node, status, blocked_paths=[], fallbacks=[]) # :nodoc:
      @node = node
      @status = status
      @blocked_paths = blocked_paths
      @fallbacks = fallbacks
    end

    # Returns true if the node itself was reported as failed.
    def failed?
      status == :failed
    end

    # Returns true if the node is blocked by an unsatisfied hard
    # dependency.
    def blocked?
      status == :blocked
    end

    # Returns true if the node can be scheduled.
    def ready?
      status == :ready
    end

    # Returns true if the node is schedulable but adopted at least one
    # substitute for an unavailable dependency.
    def degraded?
      ready? && !fallbacks.empty?
    end

    # Returns the originally failed nodes whose failure reaches this
    # node along the BlockedPath objects. Empty unless #blocked? is true.
    def origins
      blocked_paths.map(&:origin).uniq
    end

    def inspect # :nodoc:
      "#<#{self.class}: #{node.inspect} #{status}" \
        "#{" blocked_by=#{blocked_paths.inspect}" unless blocked_paths.empty?}" \
        "#{" fallbacks=#{fallbacks.inspect}" unless fallbacks.empty?}>"
    end

    alias to_s inspect
  end

  # The result of TSort#tsort_failure_report: the terminal NodeStatus of
  # every node in the graph, in topological order (children first).
  #
  # It includes Enumerable and yields NodeStatus objects.
  class FailureReport
    include Enumerable

    def initialize(statuses) # :nodoc:
      @statuses = statuses
      @by_node = {}
      statuses.each {|s| @by_node[s.node] = s}
    end

    # Yields the NodeStatus of each node in topological order.
    def each(&block)
      return @statuses.each unless block_given?
      @statuses.each(&block)
    end

    # Returns the NodeStatus of +node+, or +nil+ if +node+ is not part of
    # the graph.
    def [](node)
      @by_node[node]
    end

    # Returns the nodes reported as originally failed.
    def failed_nodes
      @by_node.each_value.select(&:failed?).map(&:node)
    end

    # Returns the nodes blocked by unsatisfied hard dependencies.
    def blocked_nodes
      @by_node.each_value.select(&:blocked?).map(&:node)
    end

    # Returns the nodes which can still be scheduled.
    def ready_nodes
      @by_node.each_value.select(&:ready?).map(&:node)
    end

    # Returns the ready nodes which adopted at least one substitute.
    def degraded_nodes
      @by_node.each_value.select(&:degraded?).map(&:node)
    end

    def inspect # :nodoc:
      "#<#{self.class}: #{@statuses.inspect}>"
    end

    alias to_s inspect
  end

  # Computes the terminal state of every node when +failed_nodes+ did not
  # produce their results.
  #
  # Dependency edges are obtained from #tsort_each_child, exactly as for
  # #tsort, so a graph whose edges are all mandatory keeps its original
  # execution order and propagates failure to every downstream node.
  #
  # An edge to an unavailable node is degradable only when
  # #tsort_fallback returns a non-nil, non-false substitute source for
  # that edge. When no substitute is available the edge behaves as a hard
  # dependency and the consumer is blocked. A degradable edge never hides
  # the consumer's other dependencies: every child edge is evaluated and
  # every unsatisfied hard dependency is reported separately.
  #
  # Blocked nodes carry BlockedPath objects which trace the reason back to
  # the originally failed node along real edges. Each origin keeps the
  # single terminal state computed for it, even when several paths lead
  # back to it.
  #
  # Raises TSort::Cyclic if the graph contains a cycle, and ArgumentError
  # if a member of +failed_nodes+ is not yielded by #tsort_each_node.
  #
  #   class G
  #     include TSort
  #     def initialize(g, substitutes={})
  #       @g = g
  #       @substitutes = substitutes
  #     end
  #     def tsort_each_node(&b) @g.each_key(&b) end
  #     def tsort_each_child(n, &b) @g[n].each(&b) end
  #     def tsort_fallback(node, dependency)
  #       @substitutes.dig(node, dependency)
  #     end
  #   end
  #
  #   # B hard-depends on A; C may read a confirmed substitute for A;
  #   # D depends only on C; E reads both B and C.
  #   graph = G.new(
  #     {a: [], b: [:a], c: [:a], d: [:c], e: [:b, :c]},
  #     {c: {a: "confirmed-substitute-file"}}
  #   )
  #   report = graph.tsort_failure_report([:a])
  #   report.blocked_nodes            #=> [:b, :e]
  #   report.ready_nodes              #=> [:c, :d]
  #   report[:e].blocked_paths.map(&:nodes)
  #   #=> [[:a, :b, :e]]
  #   report[:c].degraded?            #=> true
  #
  def tsort_failure_report(failed_nodes)
    TSort.tsort_failure_report(
      method(:tsort_each_node),
      method(:tsort_each_child),
      failed_nodes,
      method(:tsort_fallback)
    )
  end

  # The module-function version of #tsort_failure_report.
  #
  # _each_node_ and _each_child_ describe the graph as for
  # TSort.tsort. _fallback_ is an optional callable receiving
  # <tt>(node, dependency)</tt> and returning the substitute source when
  # the edge is degradable, or +nil+ / +false+ when it is a hard
  # dependency. When _fallback_ is omitted every edge is mandatory.
  #
  #   g = {a: [], b: [:a], c: [:a], d: [:c], e: [:b, :c]}
  #   each_node = lambda {|&b| g.each_key(&b) }
  #   each_child = lambda {|n, &b| g[n].each(&b) }
  #   fallback = lambda {|node, dep|
  #     (node == :c && dep == :a) ? "substitute" : nil
  #   }
  #   report = TSort.tsort_failure_report(
  #     each_node, each_child, [:a], fallback
  #   )
  #   report.blocked_nodes #=> [:b, :e]
  #
  def self.tsort_failure_report(each_node, each_child, failed_nodes,
                                fallback=nil)
    failed = Array(failed_nodes)

    # Components are emitted children (upstream dependencies) first, so
    # the terminal state of every dependency is already known when a
    # consumer is evaluated.
    statuses = {}
    each_strongly_connected_component(each_node, each_child) {|component|
      raise Cyclic.new("topological sort failed: #{component.inspect}") unless
        component.size == 1
      node = component.first

      if failed.include?(node)
        statuses[node] = NodeStatus.new(node, :failed)
        next
      end

      blocked_paths = []
      adopted_fallbacks = []
      each_child.call(node) {|dependency|
        dependency_status = statuses.fetch(dependency)
        next if dependency_status.ready?

        source = fallback && fallback.call(node, dependency)
        if source.nil? || source == false
          if dependency_status.failed?
            blocked_paths << BlockedPath.new([dependency, node])
          else
            dependency_status.blocked_paths.each {|path|
              blocked_paths << BlockedPath.new(path.nodes + [node])
            }
          end
        else
          adopted_fallbacks << Fallback.new(node, dependency, source)
        end
      }
      blocked_paths.uniq!

      if blocked_paths.empty?
        statuses[node] =
          NodeStatus.new(node, :ready, [], adopted_fallbacks)
      else
        statuses[node] =
          NodeStatus.new(node, :blocked, blocked_paths, [])
      end
    }

    unknown = failed.reject {|node| statuses.key?(node)}
    unless unknown.empty?
      raise ArgumentError,
        "unknown failed node#{'s' if unknown.size > 1}: #{unknown.inspect}"
    end

    FailureReport.new(statuses.values)
  end

  # Should be implemented by a extended class.
  #
  # #tsort_each_node is used to iterate for all nodes over a graph.
  #
  def tsort_each_node # :yields: node
    raise NotImplementedError.new
  end

  # Should be implemented by a extended class.
  #
  # #tsort_each_child is used to iterate for child nodes of _node_.
  #
  def tsort_each_child(node) # :yields: child
    raise NotImplementedError.new
  end

  # Optional hook for edges with a fallback condition.
  #
  # It is called with _node_ (the consumer of the edge) and _dependency_
  # (its unavailable upstream node) while building a failure report.
  # Returning a non-nil, non-false object declares that _node_ has a
  # confirmed local substitute for _dependency_; the returned object is
  # recorded on the Fallback so the stage which adopts the data can
  # verify its source. Returning +nil+ or +false+ means the edge is a
  # hard dependency.
  #
  # The default implementation treats every edge as mandatory, so graphs
  # which do not implement this hook behave exactly as before.
  def tsort_fallback(node, dependency) # :yields: substitute source
    nil
  end
end
