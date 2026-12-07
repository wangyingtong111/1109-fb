# frozen_string_literal: true

# These assertions pin down the delivery contract of the in-process memory
# backend. They deliberately avoid the shared spec_helper (which pulls in
# network-only gems) so they can run against a plain local Ruby:
#
#   ruby -Ilib spec/lib/message_bus/backends/memory_delivery_spec.rb
#
# The coordination is expressed entirely through a local encoding stand-in
# installed on a single client instance, never through global monkey-patches.

require "logger"
require "minitest/autorun"
require "minitest/global_expectations"
require "message_bus"
require "message_bus/backends/memory"

describe MessageBus::Backends::Memory do
  CHANNEL = "/delivery".freeze

  before do
    @bus = MessageBus::Backends::Memory.new(logger: Logger.new(IO::NULL))
    @client = @bus.send(:client)
    @threads = []
    @nested_done = false
  end

  after do
    @bus.global_unsubscribe
    @threads.each do |thread|
      thread.join(2)
      thread.kill if thread.alive?
    end
    @bus.reset!
    @bus.destroy
  end

  # Blocks until the block returns truthy, raising instead of hanging the
  # whole suite when the condition is never met.
  def wait_until(timeout = 2)
    deadline = Time.now + timeout
    loop do
      result = yield
      return result if result
      raise "wait_until timed out" if Time.now >= deadline

      sleep 0.001
    end
  end

  # Runs a global subscriber on its own thread and returns the queue into
  # which decoded messages are pushed, together with the subscriber thread.
  def start_collector
    received = Queue.new
    thread = Thread.new do
      @bus.global_subscribe do |message|
        received << message
      end
    end
    @threads << thread
    wait_until { @bus.subscribed }
    [received, thread]
  end

  # Installs an encoding stand-in on this client only. +script+ is invoked
  # with the value being encoded, letting a test park or fail a publication
  # at a precise point while leaving the real Message encoder untouched.
  def stub_encoder(&script)
    @client.define_singleton_method(:build_message) do |id, channel, value|
      script.call(value)
      MessageBus::Message.new(id, id, channel, value)
    end
  end

  it "keeps two concurrent publications ordered and identical across live subscription, backlog and get_message" do
    received, = start_collector

    first_inside_mutex = Queue.new
    release_first = Queue.new

    stub_encoder do |value|
      if value == "one"
        first_inside_mutex << :entered
        release_first.pop
      end
    end

    first = Thread.new { @bus.publish(CHANNEL, "one") }
    @threads << first
    first_inside_mutex.pop

    second = Thread.new { @bus.publish(CHANNEL, "two") }
    @threads << second

    # The second publication cannot enter its critical section while the
    # first still owns the mutex, so it cannot finish until the first is
    # released.
    wait_until { second.status == "sleep" }
    sleep 0.1
    assert_predicate second, :alive?

    release_first << :go
    first.join
    second.join

    first_id = first.value
    second_id = second.value
    first_id.must_equal 1
    second_id.must_equal 2

    live_first = received.pop
    live_second = received.pop
    [live_first.global_id, live_first.data].must_equal [1, "one"]
    [live_second.global_id, live_second.data].must_equal [2, "two"]

    backlog = @bus.backlog(CHANNEL, 0)
    backlog.map { |message| [message.message_id, message.data] }.must_equal [[1, "one"], [2, "two"]]

    global = @bus.global_backlog(0)
    global.map { |message| [message.global_id, message.channel, message.data] }.must_equal(
      [[1, CHANNEL, "one"], [2, CHANNEL, "two"]]
    )

    @bus.get_message(CHANNEL, first_id).must_equal MessageBus::Message.new(1, 1, CHANNEL, "one")
    @bus.get_message(CHANNEL, second_id).must_equal MessageBus::Message.new(2, 2, CHANNEL, "two")
    @bus.last_id(CHANNEL).must_equal 2
  end

  it "isolates stored content from later reuse of the publisher buffer and from reader mutation" do
    buffer = +"one"
    first_id = @bus.publish(CHANNEL, buffer)

    # The publisher reuses its own string for the next publication. The first
    # message must keep its original content everywhere it can be read.
    buffer.replace("two")
    second_id = @bus.publish(CHANNEL, buffer)

    @bus.get_message(CHANNEL, first_id).data.must_equal "one"
    @bus.get_message(CHANNEL, second_id).data.must_equal "two"
    @bus.backlog(CHANNEL, 0).map(&:data).must_equal ["one", "two"]

    # A reader mutating the string it was handed must not corrupt the backlog
    # or the answer returned by a later reader.
    handed = @bus.get_message(CHANNEL, first_id)
    handed.data.replace("reader-overwrite")
    @bus.get_message(CHANNEL, first_id).data.must_equal "one"
    @bus.backlog(CHANNEL, 0).first.data.must_equal "one"

    from_global = @bus.global_backlog(0).find { |message| message.global_id == first_id }
    from_global.data.replace("global-overwrite")
    @bus.get_message(CHANNEL, first_id).data.must_equal "one"
  end

  it "treats an encoding failure as no publication while a later publication still succeeds" do
    received, = start_collector

    attempts = []
    stub_encoder do |value|
      attempts << value
      raise RuntimeError, "forced encode failure" if value == "broken"
    end

    failure = assert_raises(RuntimeError) { @bus.publish(CHANNEL, "broken") }
    failure.message.must_equal "forced encode failure"

    next_id = @bus.publish(CHANNEL, "after-failure")
    next_id.must_equal 1
    attempts.must_equal ["broken", "after-failure"]

    # No id was consumed and no entry reached any read path for the failure.
    @bus.last_id(CHANNEL).must_equal 1
    @bus.backlog(CHANNEL, 0).map(&:data).must_equal ["after-failure"]
    @bus.global_backlog(0).map(&:data).must_equal ["after-failure"]
    assert_nil @bus.get_message(CHANNEL, 999)
    @bus.get_message(CHANNEL, next_id).data.must_equal "after-failure"

    # The live subscriber only ever sees the message that fully committed.
    delivered = received.pop
    [delivered.global_id, delivered.data].must_equal [1, "after-failure"]
    assert_empty received
  end

  it "advances each subscription queue in result order when a callback publishes again" do
    # A global collector records the committed global ordering, while a
    # channel-scoped subscriber re-publishes once from inside its callback.
    received = Queue.new
    collector = Thread.new do
      @bus.global_subscribe do |message|
        received << message
      end
    end
    @threads << collector

    # The stand-in records the global order in which publications cross the
    # mutex, including the one triggered re-entrantly from a callback.
    encoded_order = []
    stub_encoder do |value|
      encoded_order << value
    end

    nested_seen = Queue.new

    republisher = Thread.new do
      @bus.subscribe(CHANNEL) do |message|
        if message.data == "trigger" && !@nested_done
          @nested_done = true
          @bus.publish(CHANNEL, "nested")
          nested_seen << :published
        end
      end
    end
    @threads << republisher

    # Wait for both subscribers to be wired up before publishing.
    wait_until { @bus.subscribed }

    @bus.publish(CHANNEL, "trigger")
    nested_seen.pop
    @bus.publish(CHANNEL, "tail")

    wait_until { received.size == 3 }
    delivered_messages = []
    3.times { delivered_messages << received.pop }
    delivered_messages.map { |message| [message.global_id, message.data] }.must_equal(
      [[1, "trigger"], [2, "nested"], [3, "tail"]]
    )
    encoded_order.must_equal ["trigger", "nested", "tail"]

    # The channel-scoped queue must also have advanced through every result.
    channel_backlog = @bus.backlog(CHANNEL, 0)
    channel_backlog.map { |message| [message.message_id, message.data] }.must_equal(
      [[1, "trigger"], [2, "nested"], [3, "tail"]]
    )
  end

  it "runs a slow subscription callback outside the mutex so another publication is not blocked" do
    slow_channel = "/slow"
    callback_started = Queue.new
    release_callback = Queue.new
    slow_completed = Queue.new

    slow_thread = Thread.new do
      @bus.subscribe(slow_channel) do |_message|
        callback_started << :started
        release_callback.pop
        slow_completed << :done
      end
    end
    @threads << slow_thread
    wait_until { @bus.subscribed }

    @bus.publish(slow_channel, "slow")
    callback_started.pop

    # While the slow callback is parked, a publication to an unrelated channel
    # must still allocate an id and write its backlog immediately.
    concurrent_id = @bus.publish(CHANNEL, "while-slow")
    concurrent_id.must_equal 2
    @bus.get_message(CHANNEL, concurrent_id).data.must_equal "while-slow"

    release_callback << :resume
    slow_completed.pop
  end
end
