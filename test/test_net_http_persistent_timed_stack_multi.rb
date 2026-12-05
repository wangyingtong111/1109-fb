require 'minitest/autorun'
require 'net/http/persistent'

class TestNetHttpPersistentTimedStackMulti < Minitest::Test

  class Connection
    attr_reader :host, :closed

    def initialize(host)
      @host = host
      @closed = false
    end

    def close
      @closed = true
    end
  end

  def setup
    @stack = Net::HTTP::Persistent::TimedStackMulti.new { Object.new }
  end

  def test_empty_eh
    stack = Net::HTTP::Persistent::TimedStackMulti.new(1) { Object.new }

    refute_empty stack

    popped = stack.pop

    assert_empty stack

    stack.push popped, connection_args: 'default'

    refute_empty stack
  end

  def test_length
    stack = Net::HTTP::Persistent::TimedStackMulti.new(1) { Object.new }

    assert_equal 1, stack.length

    popped = stack.pop

    assert_equal 0, stack.length

    stack.push popped, connection_args: 'default'

    assert_equal 1, stack.length
  end

  def test_pop
    object = Object.new
    @stack.push object

    popped = @stack.pop

    assert_same object, popped
  end

  def test_pop_empty
    e = assert_raises Timeout::Error do
      @stack.pop timeout: 0
    end

    assert_includes e.message, 'Waited 0 sec'
  end

  def test_pop_full
    stack = Net::HTTP::Persistent::TimedStackMulti.new(1) { Object.new }

    popped = stack.pop

    refute_nil popped
    assert_empty stack
  end

  def test_pop_closes_extra_connections
    stack = Net::HTTP::Persistent::TimedStackMulti.new(1) { |host| Connection.new(host) }

    a_conn = stack.pop connection_args: 'a.example'
    stack.push a_conn, connection_args: 'a.example'

    b_conn = stack.pop connection_args: 'b.example'

    assert a_conn.closed
    refute b_conn.closed
  end

  def test_pop_wait
    thread = Thread.start do
      @stack.pop
    end

    Thread.pass while thread.status == 'run'

    object = Object.new

    @stack.push object

    assert_same object, thread.value
  end

  def test_pop_shutdown
    @stack.shutdown { }

    assert_raises ConnectionPool::PoolShuttingDownError do
      @stack.pop
    end
  end

  def test_push
    stack = Net::HTTP::Persistent::TimedStackMulti.new(1) { Object.new }

    conn = stack.pop

    stack.push conn, connection_args: 'default'

    refute_empty stack
  end

  def test_push_shutdown
    called = []

    @stack.shutdown do |object|
      called << object
    end

    obj = Object.new
    @stack.push obj, connection_args: 'default'

    refute_empty called
    assert_empty @stack
  end

  def test_shutdown
    obj = Object.new
    @stack.push obj, connection_args: 'default'

    called = []

    @stack.shutdown do |object|
      called << object
    end

    refute_empty called
    assert_empty @stack
  end

  def test_pop_recycle
    stack = Net::HTTP::Persistent::TimedStackMulti.new(2) { |host| Connection.new(host) }

    a_conn = stack.pop connection_args: 'a.example'
    stack.push a_conn, connection_args: 'a.example'

    b_conn = stack.pop connection_args: 'b.example'
    stack.push b_conn, connection_args: 'b.example'

    c_conn = stack.pop connection_args: 'c.example'

    assert_equal 'c.example', c_conn.host

    stack.push c_conn, connection_args: 'c.example'

    recreated = stack.pop connection_args: 'a.example'

    refute_same a_conn, recreated
  end

  def test_pop_recycle_oldest_idle_connection_for_same_host
    stack = Net::HTTP::Persistent::TimedStackMulti.new(3) { |host| Connection.new(host) }

    a_conn1 = stack.pop connection_args: 'a.example'
    a_conn2 = stack.pop connection_args: 'a.example'

    stack.push a_conn1, connection_args: 'a.example'
    stack.push a_conn2, connection_args: 'a.example'

    b_conn = stack.pop connection_args: 'b.example'
    stack.push b_conn, connection_args: 'b.example'

    stack.pop connection_args: 'c.example'

    assert a_conn1.closed
    refute a_conn2.closed
    refute b_conn.closed

    stack.pop connection_args: 'd.example'

    assert a_conn2.closed
    refute b_conn.closed

    reused = stack.pop connection_args: 'b.example'

    assert_same b_conn, reused
  end

  def test_pop_recycle_uses_checkin_order
    stack = Net::HTTP::Persistent::TimedStackMulti.new(3) { |host| Connection.new(host) }

    a_conn1 = stack.pop connection_args: 'a.example'
    a_conn2 = stack.pop connection_args: 'a.example'
    a_conn3 = stack.pop connection_args: 'a.example'

    stack.push a_conn3, connection_args: 'a.example'
    stack.push a_conn2, connection_args: 'a.example'
    stack.push a_conn1, connection_args: 'a.example'

    reused = stack.pop connection_args: 'a.example'

    assert_same a_conn1, reused

    stack.pop connection_args: 'b.example'

    assert a_conn3.closed
    refute a_conn2.closed
    refute a_conn1.closed

    stack.pop connection_args: 'c.example'

    assert a_conn2.closed
    refute a_conn1.closed
  end

  def test_pop_recycle_after_interleaved_checkins
    stack = Net::HTTP::Persistent::TimedStackMulti.new(2) { |host| Connection.new(host) }

    a_conn = stack.pop connection_args: 'a.example'
    b_conn = stack.pop connection_args: 'b.example'

    stack.push b_conn, connection_args: 'b.example'
    stack.push a_conn, connection_args: 'a.example'

    stack.pop connection_args: 'c.example'

    assert b_conn.closed
    refute a_conn.closed

    stack.pop connection_args: 'd.example'

    assert a_conn.closed
  end

  def test_pop_timeout_does_not_consume_capacity
    stack = Net::HTTP::Persistent::TimedStackMulti.new(1) { |host| Connection.new(host) }

    a_conn = stack.pop connection_args: 'a.example'

    assert_raises Timeout::Error do
      stack.pop connection_args: 'b.example', timeout: 0
    end

    assert_empty stack
    assert_equal 0, stack.length

    stack.push a_conn, connection_args: 'a.example'

    b_conn = stack.pop connection_args: 'b.example'

    assert a_conn.closed
    refute b_conn.closed
  end

end

