require_relative "test_helper"
require 'timecop'

class TestTimecopCapture < Minitest::Test
  def teardown
    Timecop.return
    Timecop.thread_safe = false
  end

  def test_capture_returns_a_token_without_mutating_global_state
    frozen_time = Time.local(2024, 1, 1)

    capture = nil
    Timecop.freeze(frozen_time) do
      capture = Timecop.capture
      assert_kind_of Timecop::TimeCapture, capture
      assert_equal frozen_time, Time.now
    end

    refute Timecop.frozen?
    refute_equal frozen_time.year, Time.now.year
  end

  def test_capture_with_block_returns_unstarted_fiber
    fiber = nil
    Timecop.freeze(Time.local(2024)) do
      fiber = Timecop.capture { flunk "fiber must not start while the parent block is open" }
    end

    assert_kind_of Fiber, fiber
    assert fiber.alive?
  end

  def test_activated_fiber_keeps_captured_frozen_clock_after_parent_block_ends
    frozen_time = Time.local(2024, 2, 3, 4, 5, 6)
    capture = nil

    Timecop.freeze(frozen_time) do
      capture = Timecop.capture
    end

    refute Timecop.frozen?, "parent block ending must restore the parent clock"

    observed = nil
    Fiber.new do
      capture.activate do
        observed = Time.now
      end
    end.resume

    assert_equal frozen_time, observed
    refute Timecop.frozen?, "activation must not leak into the parent"
  end

  def test_nested_freeze_inside_activated_fiber_returns_to_captured_time
    captured_time = Time.local(2024, 1, 1)
    temporary_time = Time.local(2025, 6, 15)
    seen = []
    capture = nil

    Timecop.freeze(captured_time) do
      capture = Timecop.capture
    end

    Fiber.new do
      capture.activate do
        seen << Time.now
        Timecop.freeze(temporary_time) do
          seen << Time.now
        end
        seen << Time.now
      end
    end.resume

    assert_equal [captured_time, temporary_time, captured_time], seen
    refute Timecop.frozen?
  end

  def test_block_form_fiber_runs_with_captured_clock_and_restores
    captured_time = Time.local(2024, 1, 1)
    temporary_time = Time.local(2025, 6, 15)
    seen = []

    fiber = Timecop.freeze(captured_time) do
      Timecop.capture do
        seen << Time.now
        Timecop.freeze(temporary_time) do
          seen << Time.now
        end
        seen << Time.now
      end
    end

    refute Timecop.frozen?
    fiber.resume

    assert_equal [captured_time, temporary_time, captured_time], seen
    refute Timecop.frozen?
  end

  def test_travel_inside_activated_fiber_does_not_affect_other_consumers
    captured_time = Time.local(2024)
    other_time = Time.local(1999)
    capture = nil

    Timecop.freeze(captured_time) do
      capture = Timecop.capture
    end

    Timecop.freeze(other_time) do
      Fiber.new do
        capture.activate do
          Timecop.travel(Time.local(2030))
          assert_equal 2030, Time.now.year
        end
      end.resume

      assert_equal other_time, Time.now
    end

    refute Timecop.frozen?
  end

  def test_scaled_clock_keeps_scaling_mode_inside_activated_fiber
    capture = nil

    Timecop.scale(100) do
      assert Timecop.scaled?
      capture = Timecop.capture
    end

    Fiber.new do
      capture.activate do
        assert Timecop.scaled?
        refute Timecop.frozen?
        assert_equal 100, Timecop.top_stack_item.scaling_factor
        assert_equal [:scale], capture.mock_types
      end
    end.resume

    refute Timecop.scaled?
  end

  def test_capture_preserves_full_nested_stack_and_its_roles
    capture = nil

    Timecop.travel(Time.local(2024, 3, 3)) do
      Timecop.freeze(Time.local(2024, 4, 4)) do
        capture = Timecop.capture
      end
    end

    assert_equal [:travel, :freeze], capture.mock_types

    Fiber.new do
      capture.activate do
        assert Timecop.frozen?
        assert_equal 2, Timecop.send(:instance).send(:stack).length
        assert_equal Time.local(2024, 4, 4), Time.now
      end
    end.resume
  end

  def test_abandoned_capture_leaves_no_visible_global_change
    frozen_time = Time.local(2024)
    before = Time.now_without_mock_time.to_i

    Timecop.freeze(frozen_time) do
      Timecop.capture
      Timecop.capture { }
    end

    refute Timecop.frozen?
    assert_in_delta before, Time.now_without_mock_time.to_i, 5
  end

  def test_activate_requires_a_block
    capture = Timecop.freeze(Time.local(2024)) { Timecop.capture }

    assert_raises(ArgumentError) do
      capture.activate
    end

    refute Timecop.frozen?
  end

  def test_activation_is_isolated_between_concurrent_fibers
    capture_2024 = Timecop.freeze(Time.local(2024)) { Timecop.capture }
    capture_2025 = Timecop.freeze(Time.local(2025)) { Timecop.capture }
    results = {}

    f1 = Fiber.new do
      capture_2024.activate do
        results[:f1_start] = Time.now.year
        Fiber.yield
        results[:f1_resume] = Time.now.year
      end
    end
    f2 = Fiber.new do
      capture_2025.activate do
        results[:f2] = Time.now.year
      end
    end

    f1.resume
    f2.resume
    f1.resume

    assert_equal({ f1_start: 2024, f2: 2025, f1_resume: 2024 }, results)
    refute Timecop.frozen?
  end

  def test_capture_works_while_thread_safe_is_enabled
    Timecop.thread_safe = true
    frozen_time = Time.local(2024)
    capture = nil

    Timecop.freeze(frozen_time) do
      capture = Timecop.capture
    end

    observed = nil
    Fiber.new do
      capture.activate do
        observed = Time.now
      end
    end.resume

    assert_equal frozen_time, observed
  ensure
    Timecop.thread_safe = false
  end

  def test_thread_safe_still_keeps_independent_thread_contexts
    Timecop.thread_safe = true
    date = Time.local(2011, 1, 2)

    thread = Thread.new do
      Timecop.freeze(date) do
        sleep 0.2
        assert_equal date, Time.now
      end
    end

    sleep 0.05
    refute_equal date, Time.now
    thread.join
  ensure
    Timecop.thread_safe = false
  end

  def test_date_and_date_time_queries_use_captured_clock
    frozen_time = Time.local(2024, 7, 9)
    capture = Timecop.freeze(frozen_time) { Timecop.capture }

    date = datetime = nil
    Fiber.new do
      capture.activate do
        date = Date.today
        datetime = DateTime.now
      end
    end.resume

    assert_equal 2024, date.year
    assert_equal 7, date.month
    assert_equal 2024, datetime.year
  end

  def test_ordinary_freeze_block_still_restores_through_its_own_ensure
    frozen_time = Time.local(2024)

    Timecop.freeze(frozen_time) do
      assert Timecop.frozen?
      assert_equal frozen_time, Time.now
    end

    refute Timecop.frozen?
    refute_equal frozen_time.year, Time.now.year
  end
end
