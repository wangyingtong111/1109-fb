# TSort

TSort implements topological sorting using Tarjan's algorithm for
strongly connected components.

TSort is designed to be able to be used with any object which can be
interpreted as a directed graph.

TSort requires two methods to interpret an object as a graph,
`tsort_each_node` and `tsort_each_child`.

* `tsort_each_node` is used to iterate for all nodes over a graph.
* `tsort_each_child` is used to iterate for child nodes of a given node.

The equality of nodes are defined by eql? and hash since
TSort uses Hash internally.

## Installation

Add this line to your application's Gemfile:

```ruby
gem 'tsort'
```

And then execute:

    $ bundle install

Or install it yourself as:

    $ gem install tsort

## Usage

The following example demonstrates how to mix the TSort module into an
existing class (in this case, Hash). Here, we're treating each key in
the hash as a node in the graph, and so we simply alias the required
`#tsort_each_node` method to Hash's `#each_key` method. For each key in the
hash, the associated value is an array of the node's child nodes. This
choice in turn leads to our implementation of the required `#tsort_each_child`
method, which fetches the array of child nodes and then iterates over that
array using the user-supplied block.

```ruby
require 'tsort'

class Hash
  include TSort
  alias tsort_each_node each_key
  def tsort_each_child(node, &block)
    fetch(node).each(&block)
  end
end

{1=>[2, 3], 2=>[3], 3=>[], 4=>[]}.tsort
#=> [3, 2, 1, 4]

{1=>[2], 2=>[3, 4], 3=>[2], 4=>[]}.strongly_connected_components
#=> [[4], [2, 3], [1]]
```

## Failure reports and fallback edges

When a node fails, some consumers must wait for it to be recomputed while
others can continue with a confirmed local substitute. `tsort_failure_report`
plans such a run without treating every downstream node as failed.

Edges still come from `tsort_each_child`, so graphs whose edges are all
mandatory keep their original execution order. A graph may additionally
implement `tsort_fallback(node, dependency)`: returning a non-nil substitute
source declares that `node` can continue without `dependency`, while
returning `nil` or `false` keeps the edge as a hard dependency. The default
implementation treats every edge as mandatory.

```ruby
require 'tsort'

class BatchGraph
  include TSort

  def initialize(graph, substitutes = {})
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

# A failed; B hard-depends on A; C may read a confirmed substitute for A;
# D depends only on C; E reads both B and C.
graph = BatchGraph.new(
  {a: [], b: [:a], c: [:a], d: [:c], e: [:b, :c]},
  c: {a: "confirmed-substitute-file"}
)

report = graph.tsort_failure_report([:a])
report.failed_nodes   #=> [:a]
report.blocked_nodes  #=> [:b, :e]
report.ready_nodes    #=> [:c, :d]

# Blocked reasons are traced back along real edges.
report[:e].blocked_paths.map(&:nodes) #=> [[:a, :b, :e]]
report[:e].origins                    #=> [:a]

# Adopted substitutes are recorded with the source the consuming stage
# can verify itself.
report[:c].degraded?                  #=> true
report[:c].fallbacks.first.source     #=> "confirmed-substitute-file"
```

If the substitute is not available (`tsort_fallback` returns `nil`), the
edge behaves as a hard dependency: the consumer and its successors are
blocked instead of pretending to succeed. A degradable edge never hides a
node's other dependencies, and an origin keeps its single terminal state
even when several blocked paths lead back to it.

## Development

After checking out the repo, run `bin/setup` to install dependencies. Then, run `rake test` to run the tests. You can also run `bin/console` for an interactive prompt that will allow you to experiment.

To install this gem onto your local machine, run `bundle exec rake install`. To release a new version, update the version number in `version.rb`, and then run `bundle exec rake release`, which will create a git tag for the version, push git commits and tags, and push the `.gem` file to [rubygems.org](https://rubygems.org).

## Contributing

Bug reports and pull requests are welcome on GitHub at https://github.com/ruby/tsort.
