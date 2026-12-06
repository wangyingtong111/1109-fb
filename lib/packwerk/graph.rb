# typed: true
# frozen_string_literal: true

require "tsort"

module Packwerk
  # A general implementation of a graph data structure with the ability to check for - and list - cycles.
  class Graph
    include TSort

    # An edge that is actually present in the graph, together with the reason
    # it is relevant to the current comparison.
    Edge = Struct.new(:from, :to, :reason, keyword_init: true) do
      #: -> bool
      def changed?
        reason != "unchanged"
      end
    end

    #: (Hash[(String | Integer | NilClass), Array[(String | Integer | NilClass)]] edges) -> void
    def initialize(edges)
      @edges = edges
    end

    def cycles
      @cycles ||= strongly_connected_components.reject { _1.size == 1 }
    end

    def acyclic?
      cycles.empty?
    end

    # Compare this graph with a previous graph and report the edges that are
    # new or that now point somewhere else. Edges absent from the previous
    # graph count as new, while an edge that disappears is handled by the
    # caller because it cannot close a cycle in the new graph.
    #: (Graph? previous) -> Array[Edge]
    def changed_edges(previous)
      old_edges = previous&.instance_variable_get(:@edges)

      @edges.flat_map do |from, children|
        Array(children).map do |to|
          old_children = old_edges && (old_edges[from] || EMPTY_ARRAY)
          changed = old_edges.nil? || !old_children.include?(to)
          Edge.new(from: from, to: to, reason: changed ? "new" : "unchanged")
        end
      end
    end

    private def tsort_each_node(&block)
      @edges.each_key(&block)
    end

    EMPTY_ARRAY = [].freeze
    private_constant :EMPTY_ARRAY

    private def tsort_each_child(node, &block)
      (@edges[node] || EMPTY_ARRAY).each(&block)
    end
  end

  private_constant :Graph
end
