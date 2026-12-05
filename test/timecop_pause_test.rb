require_relative "test_helper"
require 'timecop'

class TestTimecopPause < Minitest::Test
  MONOTONIC_START = 1_000_000_000_000

  def setup
    @original_now_without_mock_time = Time.method(:now_without_mock_time)
    @original_clock_gettime_without_mock = Process.method(:clock_gettime_without_mock)

    $timecop_test_wall = Time.utc(2030, 1, 1)
    $timecop_test_monotonic = MONOTONIC_START

    Time.singleton_class.send(:remove_method, :now_without_mock_time)
    Time.singleton_class.send(:define_method, :now_without_mock_time) { $timecop_test_wall }
    Process.singleton_class.send(:remove_method, :clock_gettime_without_mock)
    Process.singleton_class.send(:define_method, :clock_gettime_without_mock) do |clock_id, unit = :float_second|
      nanoseconds = clock_id == Process::CLOCK_MONOTONIC ? $timecop_test_monotonic :
        $timecop_test_wall.to_i * 1_000_000_000 + $timecop_test_wall.nsec
      unit == :nanosecond ? nanoseconds : nanoseconds / 1_000_000_000.0
    end

    Timecop.mock_process_clock = true
  end

  def teardown
    Timecop.return
    Timecop.mock_process_clock = false
    Time.singleton_class.send(:remove_method, :now_without_mock_time)
    Process.singleton_class.send(:remove_method, :clock_gettime_without_mock)
    Time.singleton_class.send(:define_method, :now_without_mock_time, @original_now_without_mock_time)
    Process.singleton_class.send(:define_method, :clock_gettime_without_mock, @original_clock_gettime_without_mock)
  end

  def test_explicit_pause_holds_the_outer_scale
    start = $timecop_test_wall
    observed = Timecop.scale(3, start) do
      $timecop_test_wall += 2
      before_pause = (Time.now - start).to_i
      Timecop.freeze(Time.now, :pause => true) { $timecop_test_wall += 5 }
      after_pause = (Time.now - start).to_i
      $timecop_test_wall += 1
      [before_pause, after_pause, (Time.now - start).to_i]
    end

    assert_equal [6, 6, 9], observed
  end

  def test_nested_pauses_are_accounted_for_once
    start = $timecop_test_wall
    observed = Timecop.scale(3, start) do
      $timecop_test_wall += 2
      Timecop.freeze(Time.now, :pause => true) do
        $timecop_test_wall += 2
        Timecop.freeze(Time.now, :pause => true) { $timecop_test_wall += 3 }
        $timecop_test_wall += 1
      end
      after_pause = (Time.now - start).to_i
      $timecop_test_wall += 1
      [after_pause, (Time.now - start).to_i]
    end

    assert_equal [6, 9], observed
  end

  def test_pause_restores_the_outer_rate_after_an_exception
    start = $timecop_test_wall
    observed = Timecop.scale(3, start) do
      output = []
      $timecop_test_wall += 2
      output << (Time.now - start).to_i
      begin
        Timecop.freeze(Time.now, :pause => true) do
          $timecop_test_wall += 5
          raise "pause block failed"
        end
      rescue RuntimeError
      end
      output << (Time.now - start).to_i
      $timecop_test_wall += 1
      output << (Time.now - start).to_i
      output
    end

    assert_equal [6, 6, 9], observed
  end

  def test_pause_uses_the_scaled_segment_for_the_monotonic_clock
    start = $timecop_test_wall
    observed = Timecop.scale(3, start) do
      output = []
      $timecop_test_wall += 2
      $timecop_test_monotonic += 2_000_000_000
      output << monotonic
      Timecop.freeze(Time.now, :pause => true) do
        $timecop_test_wall += 5
        $timecop_test_monotonic += 5_000_000_000
        output << monotonic
      end
      output << monotonic
      $timecop_test_wall += 1
      $timecop_test_monotonic += 1_000_000_000
      output << monotonic
      output
    end

    assert_equal [
      MONOTONIC_START + 6_000_000_000,
      MONOTONIC_START + 6_000_000_000,
      MONOTONIC_START + 6_000_000_000,
      MONOTONIC_START + 9_000_000_000
    ], observed
  end

  def test_freezing_at_the_current_scaled_time_also_pauses
    start = $timecop_test_wall
    observed = Timecop.scale(3, start) do
      $timecop_test_wall += 2
      Timecop.freeze(Time.now) { $timecop_test_wall += 5 }
      after_pause = (Time.now - start).to_i
      $timecop_test_wall += 1
      [after_pause, (Time.now - start).to_i]
    end

    assert_equal [6, 9], observed
  end

  def test_freezing_to_another_time_keeps_the_existing_behavior
    start = $timecop_test_wall
    observed = Timecop.scale(3, start) do
      $timecop_test_wall += 2
      Timecop.freeze(start + 10) { $timecop_test_wall += 5 }
      (Time.now - start).to_i
    end

    assert_equal 21, observed
  end

  private

  def monotonic
    Process.clock_gettime(Process::CLOCK_MONOTONIC, :nanosecond)
  end
end
