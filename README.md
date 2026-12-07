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

## Ready-set scheduling with TSort::Scheduler

`TSort.tsort` gives one serial order. A small computation service often
needs the opposite question instead: *which nodes are ready to run right
now*, subject to a concurrency budget. `TSort::Scheduler` adds that
optional, stateful interface on top of the same graph.

A node is released only after every dependency reports a **real**
successful completion. Asking whether a node is ready never starts or
finishes anything; completions are delivered explicitly.

```ruby
require 'tsort/scheduler'

# node => the nodes that must finish before it (its TSort children)
graph = { a: [], b: [:a], c: [] }
each_node  = -> (&block) { graph.each_key(&block) }
each_child = -> (node, &block) { graph[node].each(&block) }

scheduler = TSort::Scheduler.new(
  each_node: each_node,
  each_child: each_child,
  quotas: { default: 2 }   # at most two running at once
)

scheduler.ready_nodes     #=> [:a, :c]  (B waits for A); pure query
scheduler.dispatch        #=> [:a, :c]  records real :start events
scheduler.ready?(:b)      #=> false      still no confirmed result for A

scheduler.complete(:a, 42)
scheduler.ready_nodes     #=> [:b]
scheduler.dispatch        #=> [:b]       uses the remaining slot while C runs
```

Failures block the nodes that (transitively) depend on them, while
unrelated work keeps running:

```ruby
scheduler = TSort::Scheduler.new(
  each_node: each_node,
  each_child: each_child,
  quotas: { default: 2 }
)
scheduler.dispatch                 #=> [:a, :c]
scheduler.fail(:a, RuntimeError.new('boom'))
scheduler.status(:b)      #=> :blocked
scheduler.blocked_by(:b)  #=> :a
scheduler.status(:c)      #=> :running  (unaffected)
```

Independent resource groups keep separate quotas and never borrow each
other's slots:

```ruby
scheduler = TSort::Scheduler.new(
  each_node: each_node,
  each_child: each_child,
  quotas: { fast: 2, slow: 1 },
  groups: { a: :fast, b: :fast, c: :slow }
)
scheduler.available_slots        #=> { fast: 2, slow: 1 }
```

Each node moves through the states `:pending`, `:running`, `:succeeded`,
`:failed`, and `:blocked`, exposed via `status`/`status_report`. The
append-only `events` trail records every real start and finish so a run
can be reconciled after the fact. Callers that only need a serial order
can keep using `tsort` unchanged.

## Development

After checking out the repo, run `bin/setup` to install dependencies. Then, run `rake test` to run the tests. You can also run `bin/console` for an interactive prompt that will allow you to experiment.

To install this gem onto your local machine, run `bundle exec rake install`. To release a new version, update the version number in `version.rb`, and then run `bundle exec rake release`, which will create a git tag for the version, push git commits and tags, and push the `.gem` file to [rubygems.org](https://rubygems.org).

## Contributing

Bug reports and pull requests are welcome on GitHub at https://github.com/ruby/tsort.
