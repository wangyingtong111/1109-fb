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

## Auditable per-round plans

`tsort_each_child` may return nodes that are not yielded by
`tsort_each_node`, which is useful for whole-graph traversal.  When only a
selected set of nodes is processed in one round, `TSort::Plan` builds an
auditable plan without ever calling `tsort_each_child` on a node outside
that set, even if that accessor would raise for such boundary nodes.

```ruby
require 'tsort'

class JobGraph
  include TSort
  EXTERNAL = [:x, :y, :z]
  def initialize(edges)
    @edges = edges
  end
  def tsort_each_node(&b)
    @edges.each_key(&b)
  end
  def tsort_each_child(node, &b)
    raise "external nodes cannot be traversed: #{node}" if EXTERNAL.include?(node)
    @edges.fetch(node).each(&b)
  end
end

graph = JobGraph.new(
  a: [:x, :b], # branch one reaches :x through the internal node :b
  b: [:x],     # branch two reaches :x directly
  c: [:y],
  p: [:q],     # internal cycle
  q: [:p, :z],
  f: [],
  g: [:f]
)

selected = [:a, :b, :c, :p, :q, :f, :g]
plan = graph.tsort_plan(selected, x: :waiting, y: :waiting, z: :delivered)

plan.executable #=> [:f, :g]
plan.blocked    #=> [:b, :a, :c, :p, :q]
plan.impact_of(:x)          #=> [:b, :a]
plan.reason_for(:a).paths
# the waiting external :x, with the real edges a->b and b->x
plan.cycles.first.nodes     #=> [:p, :q]
plan.satisfied_externals.map(&:node) #=> [:z]
```

A `:delivered` boundary node lets the dependent nodes run; a `:waiting` one
blocks them and propagates the effect along the actual dependency edges.
Every `TSort::Plan::Reason` keeps the concrete edges that support it.  The
external state observation is read and frozen while the plan is built, so
inspecting a saved plan never re-queries external state.  When an external
node joins the selected set in a later round, build a new plan and it is
treated as an internal node using its real child edges, while previously
saved reasons keep pointing at the edges confirmed at the time.

## Development

After checking out the repo, run `bin/setup` to install dependencies. Then, run `rake test` to run the tests. You can also run `bin/console` for an interactive prompt that will allow you to experiment.

To install this gem onto your local machine, run `bundle exec rake install`. To release a new version, update the version number in `version.rb`, and then run `bundle exec rake release`, which will create a git tag for the version, push git commits and tags, and push the `.gem` file to [rubygems.org](https://rubygems.org).

## Contributing

Bug reports and pull requests are welcome on GitHub at https://github.com/ruby/tsort.
