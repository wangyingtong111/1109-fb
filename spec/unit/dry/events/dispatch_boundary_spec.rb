# frozen_string_literal: true

require "dry/events/publisher"

RSpec.describe "re-entrant dispatch subscription boundary" do
  subject(:publisher) do
    Class.new {
      include Dry::Events::Publisher[:dispatch_boundary_publisher]

      register_event :root
      register_event :child
      register_event :later
      register_event :reentrant
      register_event :trigger
      register_event :follow_up
    }.new
  end

  it "uses the top-level snapshot for recursive dispatches and applies changes afterwards" do
    calls_a = []
    calls_b = []
    listener_b = -> event { calls_b << event.id }

    listener_a = -> event {
      calls_a << event.id

      if event.id == :root
        publisher.subscribe(:child, &listener_b)
        publisher.subscribe(:later, &listener_b)

        publisher.publish(:child)
      end
    }

    publisher.subscribe(:root, &listener_a)
    publisher.subscribe(:child, &listener_a)
    publisher.subscribe(:later, &listener_a)

    publisher.publish(:root)

    expect(calls_a).to eql(%i[root child])
    expect(calls_b).to eql([])
    expect(publisher.subscribed?(listener_b)).to be(true)

    publisher.publish(:later)

    expect(calls_a).to eql(%i[root child later])
    expect(calls_b).to eql(%i[later])
    expect(publisher.subscribed?(listener_b)).to be(true)
  end

  it "keeps a same-name recursive dispatch inside the same boundary" do
    original_calls = []
    late_calls = []
    depths = Hash.new(0)
    registered = false

    original_listener = -> event {
      original_calls << event.id
      depths[event[:depth]] += 1

      if event[:depth].zero?
        unless registered
          publisher.subscribe(:reentrant, &-> nested { late_calls << nested.id })
          registered = true
        end

        publisher.publish(:reentrant, depth: 1)
      end
    }

    publisher.subscribe(:reentrant, &original_listener)

    publisher.publish(:reentrant, depth: 0)

    expect(original_calls).to eql(%i[reentrant reentrant])
    expect(late_calls).to eql([])
    expect(depths).to eql(0 => 1, 1 => 1)

    publisher.publish(:reentrant, depth: 2)

    expect(original_calls).to eql(%i[reentrant reentrant reentrant])
    expect(late_calls).to eql(%i[reentrant])
    expect(depths).to eql(0 => 1, 1 => 1, 2 => 1)
  end

  it "preserves non-recursive dispatch order and event arguments" do
    received = []

    publisher.subscribe(:later) { |event| received << [:first, event.to_h] }
    publisher.subscribe(:later) { |event| received << [:second, event.to_h] }

    publisher.publish(:later, message: "hello")

    expect(received).to eql([
      [:first, {message: "hello"}],
      [:second, {message: "hello"}]
    ])
  end

  it "keeps a subscription change that happened before a callback raised" do
    late_calls = []
    late_listener = -> event { late_calls << event.id }

    failing = -> event {
      next unless event.id == :root

      publisher.subscribe(:later, &late_listener)

      raise "boom"
    }

    publisher.subscribe(:root, &failing)

    expect { publisher.publish(:root) }.to raise_error(RuntimeError, "boom")

    expect(publisher.subscribed?(late_listener)).to be(true)

    publisher.publish(:later)

    expect(late_calls).to eql(%i[later])
  end

  it "does not replay synchronous callbacks that ran before the error" do
    ran = []

    publisher.subscribe(:root) { |event| ran << event.id }
    publisher.subscribe(:root) { raise "boom" }

    expect { publisher.publish(:root) }.to raise_error(RuntimeError, "boom")

    expect(ran).to eql(%i[root])
  end

  it "bounds cross-event re-entrancy to the outermost top-level dispatch" do
    calls = []
    registered = false

    trigger_listener = -> event {
      calls << event.id

      unless registered
        publisher.subscribe(:follow_up, &-> follow_up { calls << follow_up.id })
        registered = true
      end

      publisher.publish(:follow_up)
    }

    follow_up_listener = -> event { calls << event.id }

    publisher.subscribe(:trigger, &trigger_listener)
    publisher.subscribe(:follow_up, &follow_up_listener)

    publisher.publish(:trigger)

    expect(calls).to eql(%i[trigger follow_up])

    publisher.publish(:follow_up)

    expect(calls).to eql(%i[trigger follow_up follow_up follow_up])
  end
end
