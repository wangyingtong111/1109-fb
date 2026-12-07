require_relative "test_helper"
require 'timecop'

# These tests pin the "protected scope" semantics of Timecop's safe mode.
#
# A block-less travel/freeze/scale is only granted permission while the caller
# is actually inside a protected block *on the time stack it can currently
# see*. Because Thread#[] storage is fiber-local, a Fiber spawned inside a
# block and a separate Thread each start with their own, empty stack and must
# therefore be denied. A Timecop.return block temporarily detaches the caller
# from its surrounding block, while a freshly opened block establishes a new,
# self-contained protected scope.
class TestTimecopSafeScope < Minitest::Test
  def setup
    @safe_mode = Timecop.safe_mode?
    Timecop.safe_mode = true
  end

  def teardown
    Timecop.safe_mode = @safe_mode
    Timecop.thread_safe = false
    Timecop.return
  end

  # A fixed moment is used everywhere so assertions never depend on the real
  # wall clock. Every hand-off between contexts is driven through queues, which
  # makes the interleaving fully deterministic.
  OUTER_TIME    = Time.local(2030, 1, 2, 3, 4, 5)
  SIBLING_TIME  = Time.local(2031, 6, 7, 8, 9, 10)
  INNER_TIME    = Time.local(2032, 11, 12, 13, 14, 15)
  FIBER_TIME    = Time.local(2033, 3, 4, 5, 6, 7)
  THREAD_B_TIME = Time.local(2034, 5, 6, 7, 8, 9)

  def test_block_less_calls_track_the_visible_stack_when_thread_safe
    observations = run_scenario(thread_safe: true)

    # Thread A stays inside its own freeze for the whole scenario.
    assert_equal true,  observations[:a_block_less_allowed]
    assert_equal OUTER_TIME, observations[:a_time_while_frozen]

    # The Fiber spawned inside A cannot see A's fiber-local stack.
    assert_equal false, observations[:fiber_block_less_allowed]
    assert_equal 0,     observations[:fiber_stack_depth]
    assert_nil observations[:fiber_top_mock_type]

    # Thread B runs on its own default stack, independent from A.
    assert_equal false, observations[:thread_b_block_less_allowed]
    assert_equal 0,     observations[:thread_b_stack_depth]
    assert_nil observations[:thread_b_top_mock_type]
    assert_times_effectively_not_equal THREAD_B_TIME, observations[:thread_b_time]

    # Inside Timecop.return the parent block's permission cannot be borrowed,
    # but a brand new protected block still grants its own block-less calls.
    assert_equal false, observations[:return_block_less_allowed]
    assert_equal false, observations[:return_frozen]
    assert_times_effectively_not_equal OUTER_TIME, observations[:return_time]
    assert_equal true,  observations[:inner_block_less_allowed]
    assert_equal INNER_TIME, observations[:inner_time]

    # Exceptions unwind each scope, and the parent scope keeps working.
    assert_equal true,  observations[:parent_works_after_child_error]
    assert_equal OUTER_TIME, observations[:recovered_time]
    assert_equal SIBLING_TIME, observations[:sibling_time]

    # After every block closes the real clock is back and permission is gone.
    assert_equal false, observations[:block_less_after_exit_allowed]
    assert_equal false, observations[:frozen_after_exit]
    assert_times_effectively_not_equal OUTER_TIME, Time.now
  end

  def test_block_less_calls_track_the_visible_stack_on_legacy_single_thread
    observations = run_scenario(thread_safe: false)

    # With the legacy, process-wide stack every context shares one stack, so a
    # block-less call is permitted wherever that shared stack is non-empty.
    assert_equal true,  observations[:a_block_less_allowed]
    assert_equal OUTER_TIME, observations[:a_time_while_frozen]

    assert_equal true,  observations[:fiber_block_less_allowed]
    assert_equal :travel, observations[:fiber_top_mock_type]
    assert_times_effectively_equal FIBER_TIME, observations[:fiber_time], 1

    assert_equal true,  observations[:thread_b_block_less_allowed]
    assert_equal :travel, observations[:thread_b_top_mock_type]
    assert_times_effectively_equal THREAD_B_TIME, observations[:thread_b_time], 1

    # The return scope still detaches from the surrounding shared block...
    assert_equal false, observations[:return_block_less_allowed]
    assert_equal false, observations[:return_frozen]
    # ...and an explicitly opened inner block remains a valid protected scope.
    assert_equal true,  observations[:inner_block_less_allowed]
    assert_equal INNER_TIME, observations[:inner_time]

    assert_equal true,  observations[:parent_works_after_child_error]
    assert_equal OUTER_TIME, observations[:recovered_time]
    assert_equal SIBLING_TIME, observations[:sibling_time]

    assert_equal false, observations[:block_less_after_exit_allowed]
    assert_equal false, observations[:frozen_after_exit]
    assert_times_effectively_not_equal OUTER_TIME, Time.now
  end

  private

  # Attempts a block-less travel and reports whether safe mode granted it.
  # On success the pushed stack item is removed again so the probe leaves no
  # trace on the observed stack.
  def probe_block_less_allowed
    Timecop.travel(FIBER_TIME)
    pop_visible_stack
    true
  rescue Timecop::SafeModeException
    false
  end

  # Like #probe_block_less_allowed, but also snapshots what the caller can see
  # while the block-less mock is active. The pushed item is always removed,
  # even when shared across contexts in the legacy mode, so the surrounding
  # scenario stays unchanged.
  def probe_block_less_visibility(mock_time)
    Timecop.travel(mock_time)
    {
      allowed: true,
      top_mock_type: Timecop.top_stack_item&.mock_type,
      time: Time.now
    }
  rescue Timecop::SafeModeException
    {
      allowed: false,
      top_mock_type: Timecop.top_stack_item&.mock_type,
      time: Time.now
    }
  ensure
    pop_visible_stack
  end

  def probe_return_block
    Timecop.return do
      {
        block_less_allowed: probe_block_less_allowed,
        frozen: Timecop.frozen?,
        time: Time.now
      }
    end
  end

  def visible_stack_depth
    Timecop.send(:instance).send(:stack).length
  end

  # Only the legacy mode shares a single stack across the Fiber/Thread; there
  # the probes that succeed leave an item behind, which we remove to keep the
  # observed stack identical to the thread-safe run.
  def pop_visible_stack
    Timecop.send(:instance).send(:stack).pop
  end

  def run_scenario(thread_safe:)
    Timecop.thread_safe = thread_safe
    observations = {}

    # B waits here until A releases it, guaranteeing B observes A mid-block.
    b_started = Queue.new
    release_b = Queue.new

    thread_b = Thread.new do
      b_started << :ready
      release_b.pop
      visibility = probe_block_less_visibility(THREAD_B_TIME)
      observations[:thread_b_block_less_allowed] = visibility[:allowed]
      observations[:thread_b_stack_depth] = visible_stack_depth
      observations[:thread_b_top_mock_type] = visibility[:top_mock_type]
      observations[:thread_b_time] = visibility[:time]
    end

    Timecop.freeze(OUTER_TIME) do
      observations[:a_block_less_allowed] = probe_block_less_allowed
      observations[:a_time_while_frozen] = Time.now

      fiber = Fiber.new do
        # The Fiber's own fiber-local storage starts with an empty stack.
        visibility = probe_block_less_visibility(FIBER_TIME)
        {
          block_less_allowed: visibility[:allowed],
          stack_depth: visible_stack_depth,
          top_mock_type: visibility[:top_mock_type],
          time: visibility[:time]
        }
      end
      fiber_observations = fiber.resume
      observations[:fiber_block_less_allowed] = fiber_observations[:block_less_allowed]
      observations[:fiber_stack_depth] = fiber_observations[:stack_depth]
      observations[:fiber_top_mock_type] = fiber_observations[:top_mock_type]
      observations[:fiber_time] = fiber_observations[:time]

      b_started.pop
      release_b << :go
      thread_b.join

      # A return scope temporarily hands the surrounding block back.
      return_observations = probe_return_block
      observations[:return_block_less_allowed] = return_observations[:block_less_allowed]
      observations[:return_frozen] = return_observations[:frozen]
      observations[:return_time] = return_observations[:time]

      Timecop.freeze(INNER_TIME) do
        observations[:inner_block_less_allowed] = probe_block_less_allowed
        observations[:inner_time] = Time.now
      end

      # A failing child block must be cleaned up without losing the parent.
      child_error = assert_raises(RuntimeError) do
        Timecop.freeze(INNER_TIME) do
          raise "boom from child block"
        end
      end
      assert_equal "boom from child block", child_error.message
      observations[:parent_works_after_child_error] = probe_block_less_allowed
      observations[:recovered_time] = Time.now

      # A sibling scope keeps its own, independent protected state.
      Timecop.freeze(SIBLING_TIME) do
        observations[:sibling_time] = Time.now
      end
    end

    observations[:block_less_after_exit_allowed] = probe_block_less_allowed
    observations[:frozen_after_exit] = Timecop.frozen?
    observations
  end
end
