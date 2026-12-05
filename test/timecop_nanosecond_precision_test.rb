require "date"
require_relative "test_helper"
require "timecop"

class TestTimecopNanosecondPrecision < Minitest::Test
  NANOSECOND = Rational(1, 1_000_000_000)
  FAR_DATE = Time.utc(2400, 1, 1)

  def teardown
    Timecop.return
    Timecop.mock_process_clock = false
    Timecop.precision = nil
  end

  def test_far_date_scale_preserves_nanosecond_order_across_time_and_process
    source_start = FAR_DATE
    source_elapsed = source_start + 3 * NANOSECOND
    origin = source_start + NANOSECOND
    Time.stubs(:now_without_mock_time).returns(source_start, source_elapsed)
    Timecop.mock_process_clock = true

    Timecop.scale(2, origin) do
      now = Time.now

      assert_equal 7, now.nsec
      assert_equal Rational(7, 1_000_000_000), now.subsec

      utc_now = now.utc
      assert_equal 2400, utc_now.year
      assert_equal 1, utc_now.month
      assert_equal 1, utc_now.day
      assert_equal 0, utc_now.hour
      assert_equal 0, utc_now.min
      assert_equal 0, utc_now.sec
      assert_equal 7, utc_now.nsec
      assert_equal now.to_r, utc_now.to_r
      assert_equal 7, now.getlocal.nsec

      expected_realtime_ns = FAR_DATE.to_i * 1_000_000_000 + 7
      assert_equal expected_realtime_ns,
        Process.clock_gettime(Process::CLOCK_REALTIME, :nanosecond)

      date_time = DateTime.now
      utc_date_time = date_time.new_offset(0)
      assert_equal Rational(7, 1_000_000_000), date_time.sec_fraction
      assert_equal 2400, utc_date_time.year
      assert_equal 1, utc_date_time.month
      assert_equal 1, utc_date_time.day
      assert_equal 0, utc_date_time.hour
      assert_equal 0, utc_date_time.min
      assert_equal 0, utc_date_time.sec
      assert_equal Rational(7, 1_000_000_000), utc_date_time.sec_fraction

      Timecop.freeze(now) do
        assert_equal 7, Time.now.nsec
        assert_equal Rational(7, 1_000_000_000), DateTime.now.sec_fraction
      end

      assert_equal 7, Time.now.nsec
    end
  end

  def test_explicit_nanosecond_precision_option_preserves_scaled_elapsed
    source_start = Time.utc(2030, 1, 1)
    source_elapsed = source_start + 3 * NANOSECOND
    Time.stubs(:now_without_mock_time).returns(source_start, source_elapsed)
    Timecop.mock_process_clock = true

    Timecop.scale(2, source_start, precision: :nanosecond) do
      assert_equal 6, Time.now.nsec
      assert_equal Rational(6, 1_000_000_000), Time.now.subsec
      assert_equal Rational(6, 1_000_000_000), DateTime.now.sec_fraction
      assert_equal source_start.to_i * 1_000_000_000 + 6,
        Process.clock_gettime(Process::CLOCK_REALTIME, :nanosecond)
    end
  end

  def test_nanosecond_precision_alias_option_and_global_setting
    source_start = Time.utc(2030, 1, 1)
    source_elapsed = source_start + 4 * NANOSECOND
    Time.stubs(:now_without_mock_time).returns(source_start, source_elapsed)

    Timecop.scale(2, source_start, nanosecond_precision: true) do
      assert_equal 8, Time.now.nsec
    end

    Timecop.return
    Time.stubs(:now_without_mock_time).returns(source_start, source_elapsed)
    Timecop.precision = :nanosecond
    Timecop.scale(2, source_start) do
      assert_equal 8, Time.now.nsec
    end

    Timecop.return
    Time.stubs(:now_without_mock_time).returns(source_start, source_elapsed)
    Timecop.nanosecond_precision = true
    Timecop.scale(2, source_start) do
      assert_equal 8, Time.now.nsec
    end
  end

  def test_legacy_scale_without_precision_option_keeps_float_epoch_rule
    source_start = Time.utc(2030, 1, 1)
    source_elapsed = source_start + 3 * NANOSECOND
    Time.stubs(:now_without_mock_time).returns(source_start, source_elapsed)

    Timecop.scale(2, source_start) do
      assert_equal 0, Time.now.nsec
    end
  end

  def test_date_time_uses_field_contract_across_day_boundary
    source_start = Time.utc(2400, 1, 1, 23, 59, 59) + Rational(999_999_998, 1_000_000_000)
    source_elapsed = source_start + NANOSECOND
    origin = Time.utc(2400, 1, 1, 23, 59, 59) + Rational(999_999_999, 1_000_000_000)
    Time.stubs(:now_without_mock_time).returns(source_start, source_elapsed)

    Timecop.scale(2, origin) do
      now = Time.now.utc
      assert_equal Date.new(2400, 1, 2), now.to_date
      assert_equal 0, now.hour
      assert_equal 0, now.min
      assert_equal 0, now.sec
      assert_equal 1, now.nsec

      date_time = DateTime.now.new_offset(0)
      assert_equal Date.new(2400, 1, 2), date_time.to_date
      assert_equal 0, date_time.hour
      assert_equal 0, date_time.min
      assert_equal 0, date_time.sec
      assert_equal Rational(1, 1_000_000_000), date_time.sec_fraction
    end
  end

  def test_invalid_precision_option_raises_argument_error
    assert_raises(ArgumentError) do
      Timecop::TimeStackItem.new(:scale, 2, Time.now, precision: :picosecond)
    end
  end
end
