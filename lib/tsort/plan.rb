# frozen_string_literal: true

#
# TSort::Plan builds an auditable execution plan for a chosen subset of the
# nodes of a TSort graph.
#
# A plain TSort traversal follows every edge returned by
# #tsort_each_child, including edges that leave the set of nodes the caller
# wants to process in the current round.  TSort::Plan never does that.  It
# inspects the children of the selected nodes once, partitions the observed
# edges into
#
# * internal edges whose both ends are selected, and
# * boundary edges that point at an external node,
#
# and then runs the ordinary TSort machinery on the induced internal graph
# only.  #tsort_each_child is therefore never called for an external node,
# even when that method would raise for such a node.
#
# Boundary nodes are resolved against an external state observation supplied
# by the caller.  A delivered boundary node is treated as already satisfied,
# so nodes depending on it may become executable.  A waiting boundary node
# blocks its dependent nodes and the effect is propagated along the actual
# dependency edges, keeping a reference to every edge that supports the
# decision.  The observation is copied and frozen when the plan is built;
# inspecting an existing plan never re-queries external state.
#
# The selected nodes are reported either as executable, in the same
# children-first topological order TSort produces, or as blocked, each with a
# TSort::Plan::Reason describing the actual edges responsible.
#
module TSort
  class Plan
    # An edge observed through the graph's #tsort_each_child accessor.
    #
    # +source+ is the node the edge leaves and +child+ the node it points at.
    Edge = Struct.new(:source, :child) do
      def initialize(*)
        super
        freeze
      end

      def to_h
        {source: source, child: child}
      end
    end

    # A strongly connected component made of internal nodes, i.e. a real
    # cycle in the induced graph.  A singleton component with a self edge is
    # reported as a cycle too.
    Cycle = Struct.new(:nodes, :edges) do
      def initialize(*)
        super
        freeze
      end

      def cyclic?
        true
      end
    end

    # One terminal explanation attached to a Reason.
    #
    # +kind+ is either +:external+ (a boundary node is still waiting) or
    # +:cycle+ (the node belongs to a strongly connected component).  For an
    # external cause +external+ is the waiting boundary node; for a cycle
    # cause +cycle+ is the offending TSort::Plan::Cycle.  +edge_path+ is the
    # ordered chain of real edges from the blocked node down to the cause.
    Cause = Struct.new(:kind, :external, :cycle, :edge_path) do
      def initialize(*)
        super
        self.edge_path = edge_path.dup
        freeze
      end

      def external?
        kind == :external
      end

      def cycle?
        kind == :cycle
      end

      def to_h
        hash = {kind: kind, edges: edge_path.map(&:to_h)}
        if external?
          hash[:external] = external
        else
          hash[:cycle_nodes] = cycle.nodes
        end
        hash
      end
    end

    # The explanation for a blocked node.
    #
    # +node+ is the blocked selected node and +causes+ is the list of
    # terminal causes that make it unexecutable.  Each cause carries the
    # actual dependency edges supporting the decision.
    Reason = Struct.new(:node, :causes) do
      def initialize(*)
        super
        freeze
      end

      # Every edge referenced by the causes, in cause order.
      def edges
        causes.flat_map(&:edge_path)
      end

      # The waiting external nodes the node transitively waits for.
      def waiting_externals
        causes.select(&:external?).map(&:external)
      end

      # +true+ when at least one cause is an internal cycle.
      def cycle?
        causes.any?(&:cycle?)
      end

      # Each [node chain, edge chain] pair from the blocked node to a cause.
      def paths
        causes.map {|cause|
          nodes = [node]
          cause.edge_path.each {|edge| nodes << edge.child}
          [nodes, cause.edge_path.dup]
        }
      end

      def to_h
        {node: node, causes: causes.map(&:to_h)}
      end
    end

    # The state of a boundary node as observed while building the plan.
    ExternalDependency = Struct.new(:node, :state, :edges) do
      def initialize(*)
        super
        self.edges = edges.dup
        freeze
      end

      def delivered?
        state == :delivered
      end

      def waiting?
        state == :waiting
      end

      def to_h
        {node: node, state: state, edges: edges.map(&:to_h)}
      end
    end

    # Canonical external states and the accepted aliases.
    STATE_ALIASES = {
      delivered: :delivered,
      ready:     :delivered,
      done:      :delivered,
      complete:  :delivered,
      satisfied: :delivered,
      waiting:   :waiting,
      pending:   :waiting,
      blocked:   :waiting,
    }.freeze

    # Builds a plan.
    #
    # +each_child+ is either a callable taking a node and a block, exactly
    # like the +each_child+ argument of TSort's module functions, or any
    # object responding to #tsort_each_child.
    #
    # +selected+ is the enumerable of nodes processed in this round.
    #
    # +external_states+ maps every external node reachable from a selected
    # node to +:delivered+ or +:waiting+ (or an alias from STATE_ALIASES).
    # It is read once and copied; later changes to the passed object do not
    # affect the plan.
    def self.build(each_child, selected, external_states = {})
      new(each_child, selected, external_states)
    end

    def initialize(each_child, selected, external_states = {})
      each_child = coerce_each_child(each_child)
      states = self.class.normalize_states(external_states)

      @selected = []
      selected_set = {}
      selected.each do |node|
        unless selected_set.include?(node)
          selected_set[node] = true
          @selected << node
        end
      end
      @selected.freeze

      # Stage 1: observe the children of selected nodes exactly once.  The
      # accessor is never invoked for any node outside the selected set.
      adjacency = {}
      all_edges = []
      internal_edges = []
      boundary_edges = Hash.new {|hash, key| hash[key] = []}
      @selected.each do |node|
        children = []
        seen_children = {}
        each_child.call(node) do |child|
          edge = Edge.new(node, child)
          all_edges << edge
          unless seen_children.include?(child)
            seen_children[child] = true
            children << child
          end
          if selected_set.include?(child)
            internal_edges << edge
          else
            boundary_edges[child] << edge
          end
        end
        adjacency[node] = children
      end
      @all_edges = all_edges.freeze
      @internal_edges = internal_edges.freeze

      @boundary = {}
      boundary_edges.each do |external, edges|
        unless states.include?(external)
          raise ArgumentError,
            "external state missing for boundary node #{external.inspect}"
        end
        @boundary[external] =
          ExternalDependency.new(external, states[external], edges)
      end
      @boundary.freeze

      # Stage 2: run TSort's Tarjan SCC on the induced internal graph.  The
      # induced accessor only returns selected children, so the recursion
      # stays inside the selected set and inherits TSort's ordering.
      induced_each_child = lambda {|node, &block|
        adjacency.fetch(node).each do |child|
          block.call(child) if selected_set.include?(child)
        end
      }
      components =
        TSort.strongly_connected_components(
          lambda {|&block| @selected.each(&block) },
          induced_each_child)

      component_cyclic = {}
      ordered_nodes = []
      components.each do |component_nodes|
        cyclic = component_nodes.size > 1 ||
          adjacency.fetch(component_nodes.first).include?(component_nodes.first)
        component_nodes.each do |node|
          component_cyclic[node] = cyclic
          ordered_nodes << node
        end
      end

      # Stage 3: classify nodes in SCC (children-first) order.
      status = {}
      reason_by_node = {}
      @selected.each do |node|
        status[node] = component_cyclic[node] ? :blocked : :executable
      end

      components.each do |component_nodes|
        if component_cyclic[component_nodes.first]
          cycle_nodes = component_nodes
          cycle_edges = internal_edges.select {|edge|
            cycle_nodes.include?(edge.source) && cycle_nodes.include?(edge.child)
          }
          cycle = Cycle.new(cycle_nodes, cycle_edges)
          cycle_nodes.each do |node|
            causes = [Cause.new(:cycle, nil, cycle, [])]
            boundary_edges.each do |external, edges|
              next unless states[external] == :waiting
              edges.each do |edge|
                if edge.source == node
                  causes << Cause.new(:external, external, nil, [edge])
                end
              end
            end
            reason_by_node[node] = Reason.new(node, causes)
          end
        else
          node = component_nodes.first
          causes = build_causes(node, adjacency, selected_set, states,
                                status, reason_by_node, component_cyclic)
          if causes.empty?
            status[node] = :executable
            reason_by_node[node] = nil
          else
            status[node] = :blocked
            reason_by_node[node] = Reason.new(node, causes)
          end
        end
      end
      @status = status.freeze
      @reason_by_node = reason_by_node.freeze

      @executable = ordered_nodes.reject {|node|
        status[node] == :blocked
      }.freeze
      @blocked = ordered_nodes.select {|node|
        status[node] == :blocked
      }.freeze
      @reasons = @blocked.map {|node| reason_by_node[node]}.freeze

      @satisfied_externals = @boundary.values.select(&:delivered?).freeze
      waiting = @boundary.values.select(&:waiting?)
      @waiting_externals = waiting.freeze

      reverse = Hash.new {|hash, key| hash[key] = []}
      all_edges.each {|edge| reverse[edge.child] << edge.source}
      impact = {}
      waiting.each do |dependency|
        reached = []
        reached_set = {}
        frontier = dependency.edges.map(&:source)
        until frontier.empty?
          current = frontier.shift
          next if reached_set.include?(current)
          reached_set[current] = true
          reached << current
          reverse.fetch(current, []).each do |parent|
            frontier << parent unless reached_set.include?(parent)
          end
        end
        impact[dependency.node] = reached.freeze
      end
      @impact = impact.freeze

      freeze
    end

    # The nodes selected for this round, in input order and without
    # duplicates.
    attr_reader :selected

    # The selected nodes that can run now, in TSort children-first order.
    attr_reader :executable

    # The selected nodes that cannot run yet, in SCC emission order.
    attr_reader :blocked

    # A Reason for every blocked node, in the same order as #blocked.
    attr_reader :reasons

    # Every edge observed while building the plan.
    attr_reader :all_edges

    # The observed edges whose source and child are both selected.
    attr_reader :internal_edges

    # ExternalDependency objects for delivered boundary nodes.
    attr_reader :satisfied_externals

    # ExternalDependency objects for waiting boundary nodes.
    attr_reader :waiting_externals

    # +:executable+ or +:blocked+ for a selected node.
    def status_of(node)
      @status.fetch(node)
    end

    # +true+ when the selected node can run now.
    def executable?(node)
      status_of(node) == :executable
    end

    # +true+ when the selected node cannot run yet.
    def blocked?(node)
      status_of(node) == :blocked
    end

    # The Reason for a blocked node, or +nil+ when it is executable.
    def reason_for(node)
      @reason_by_node.fetch(node)
    end

    # The ExternalDependency recorded for a boundary node.
    def external_dependency(node)
      @boundary[node]
    end

    # All boundary nodes with their observed state.
    def external_dependencies
      @boundary.values
    end

    # The selected nodes transitively affected by a waiting external node.
    def impact_of(external)
      @impact.fetch(external).dup
    end

    # The real cycles found among selected nodes.
    def cycles
      cycles = reasons.flat_map {|reason|
        reason.causes.select(&:cycle?).map(&:cycle)
      }
      cycles.uniq
    end

    def to_h
      {
        selected: selected.dup,
        executable: executable.dup,
        blocked: blocked.dup,
        reasons: reasons.map(&:to_h),
        waiting_externals: waiting_externals.map(&:to_h),
        satisfied_externals: satisfied_externals.map(&:to_h),
      }
    end

    # Normalizes an external state mapping to canonical +:delivered+ /
    # +:waiting+ symbols.
    def self.normalize_states(external_states)
      normalized = {}
      external_states.each do |node, raw_state|
        key = raw_state.respond_to?(:to_sym) ? raw_state.to_sym : raw_state
        state = STATE_ALIASES[key]
        unless state
          raise ArgumentError,
            "unknown external state #{raw_state.inspect} for node #{node.inspect}"
        end
        normalized[node] = state
      end
      normalized
    end

    private

    def coerce_each_child(each_child)
      if each_child.respond_to?(:tsort_each_child)
        each_child.method(:tsort_each_child)
      else
        each_child
      end
    end

    def build_causes(node, adjacency, selected_set, states,
                     status, reason_by_node, component_cyclic)
      causes = []
      adjacency.fetch(node).each do |child|
        edge = Edge.new(node, child)
        if selected_set.include?(child)
          if component_cyclic[child]
            cycle = reason_by_node[child].causes.find(&:cycle?).cycle
            causes << Cause.new(:cycle, nil, cycle, [edge])
          elsif status[child] == :blocked
            reason_by_node[child].causes.each do |child_cause|
              causes << Cause.new(
                child_cause.kind,
                child_cause.external,
                child_cause.cycle,
                [edge] + child_cause.edge_path)
            end
          end
        elsif states[child] == :waiting
          causes << Cause.new(:external, child, nil, [edge])
        end
      end
      causes
    end
  end

  # Module-function counterpart of TSort::Plan.build.
  #
  # +each_child+ is a callable taking a node and a block, like the
  # +each_child+ argument of TSort.tsort.  +selected+ is the set of nodes
  # processed in this round and +external_states+ the observed state of the
  # boundary nodes.
  def self.plan(each_child, selected, external_states = {})
    Plan.build(each_child, selected, external_states)
  end

  # Builds a TSort::Plan for +selected+ using this object's
  # #tsort_each_child accessor.  The accessor is only called for selected
  # nodes.
  def tsort_plan(selected, external_states = {})
    Plan.build(method(:tsort_each_child), selected, external_states)
  end
end
