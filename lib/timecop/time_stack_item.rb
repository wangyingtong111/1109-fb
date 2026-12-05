class Timecop
  # A data class for carrying around "time movement" objects.  Makes it easy to keep track of the time
  # movements on a simple stack.
  class TimeStackItem #:nodoc:
    NANOSECONDS_PER_SECOND = 1_000_000_000

    attr_reader :mock_type, :precision

    def initialize(mock_type, *args)
      raise "Unknown mock_type #{mock_type}" unless [:freeze, :travel, :scale].include?(mock_type)
      options = extract_precision_options!(args)
      @travel_offset  = @scaling_factor = nil
      @scaling_factor = args.shift if mock_type == :scale
      @mock_type      = mock_type
      @precision      = self.class.normalize_precision(options[:precision]) || Timecop.precision
      @monotonic      = parse_monotonic_time(*args)
      @time           = parse_time(*args)
      @time_was       = Time.now_without_mock_time
      @travel_offset  = compute_travel_offset
    end

    def self.normalize_precision(value)
      case value
      when nil, false
        nil
      when true, :nanosecond, :nsec, :ns, "nanosecond", "nsec", "ns"
        :nanosecond
      else
        raise ArgumentError, "Unsupported time precision: #{value.inspect}; expected :nanosecond"
      end
    end

    def year
      time.year
    end

    def month
      time.month
    end

    def day
      time.day
    end

    def hour
      time.hour
    end

    def min
      time.min
    end

    def sec
      time.sec
    end

    def utc_offset
      time.utc_offset
    end

    def travel_offset
      @travel_offset unless mock_type == :freeze
    end

    def travel_offset_days
      (@travel_offset / 60 / 60 / 24).round
    end

    def scaling_factor
      @scaling_factor
    end

    def monotonic
      if travel_offset.nil?
        @monotonic
      elsif scaling_factor.nil?
        current_monotonic + (travel_offset * (10 ** 9)).to_f
      else
        (@monotonic + (current_monotonic - @monotonic) * scaling_factor).to_i
      end
    end

    def current_monotonic
      Process.clock_gettime_without_mock(Process::CLOCK_MONOTONIC, :nanosecond)
    end

    def current_monotonic_with_mock
      Process.clock_gettime_mock_time(Process::CLOCK_MONOTONIC, :nanosecond)
    end

    def time(time_klass = Time) #:nodoc:
      if @time.respond_to?(:in_time_zone)
        time = time_klass.at(@time.dup.localtime)
      else
        time = time_klass.at(@time)
      end

      if travel_offset.nil?
        time
      elsif scaling_factor.nil?
        time_klass.at(Time.now_without_mock_time.to_r + travel_offset)
      elsif precise_scale?
        time_klass.at(precise_scaled_time_seconds)
      else
        time_klass.at(scaled_time)
      end
    end

    def scaled_time
      (@time + (Time.now_without_mock_time - @time_was) * scaling_factor).to_f
    end

    def precise_scaled_time_seconds
      source_elapsed = Time.now_without_mock_time.to_r - @time_was.to_r
      @time.to_r + source_elapsed * scaling_factor_as_rational
    end

    def nanosecond_realtime
      time_value = time
      time_value.to_i * NANOSECONDS_PER_SECOND + time_value.nsec
    end

    def date(date_klass = Date)
      date_klass.jd(time.__send__(:to_date).jd)
    end

    def datetime(datetime_klass = DateTime)
      resolved_time = time
      if precise_clock?
        return precise_datetime(resolved_time, datetime_klass)
      end

      if Float.method_defined?(:to_r)
        fractions_of_a_second = resolved_time.to_f % 1
        datetime_klass.new(year, month, day, hour, min, (fractions_of_a_second + sec), utc_offset_to_rational(utc_offset))
      else
        datetime_klass.new(year, month, day, hour, min, sec, utc_offset_to_rational(utc_offset))
      end
    end

    def precise_datetime(time_value, datetime_klass)
      subsecond = time_value.respond_to?(:subsec) ? time_value.subsec : Rational(time_value.nsec, NANOSECONDS_PER_SECOND)
      datetime_klass.new(
        time_value.year,
        time_value.month,
        time_value.day,
        time_value.hour,
        time_value.min,
        time_value.sec + subsecond,
        utc_offset_to_rational(time_value.utc_offset)
      )
    end

    private

    def extract_precision_options!(args)
      options = {}

      if args.last.is_a?(Hash)
        options = args.pop.dup
      elsif args.last == :nanosecond || args.last == :nsec || args.last == :ns
        args.pop
        options[:precision] = :nanosecond
      end

      precision = options[:precision] || options["precision"]
      if precision.nil? && (options[:nanosecond] || options["nanosecond"] ||
                            options[:nanosecond_precision] || options["nanosecond_precision"] ||
                            options[:high_precision] || options["high_precision"])
        precision = :nanosecond
      end

      { precision: self.class.normalize_precision(precision) }
    end

    def high_precision_start?
      @time.respond_to?(:nsec) && @time.nsec.positive?
    end

    def precise_clock?
      precision == :nanosecond || high_precision_start?
    end

    def scaling_factor_as_rational
      factor = @scaling_factor
      return factor.to_r if factor.respond_to?(:to_r)
      Rational(factor)
    end

    def precise_scale?
      precise_clock? && @scaling_factor.is_a?(Numeric)
    end

    def rational_to_utc_offset(rational)
      ((24.0 / rational.denominator) * rational.numerator) * (60 * 60)
    end

    def utc_offset_to_rational(utc_offset)
      Rational(utc_offset, 24 * 60 * 60)
    end

    def parse_monotonic_time(*args)
      arg = args.shift
      offset_in_nanoseconds = if args.empty? && (arg.kind_of?(Integer) || arg.kind_of?(Float))
        arg * 1_000_000_000
      else
        0
      end
      current_monotonic_with_mock + offset_in_nanoseconds
    end

    def parse_time(*args)
      arg = args.shift
      if arg.is_a?(Time)
        arg
      elsif Object.const_defined?(:DateTime) && arg.is_a?(DateTime)
        time_klass.at(arg.to_time.to_r).getlocal
      elsif Object.const_defined?(:Date) && arg.is_a?(Date)
        time_klass.local(arg.year, arg.month, arg.day, 0, 0, 0)
      elsif args.empty? && (arg.kind_of?(Integer) || arg.kind_of?(Float))
        time_klass.now + arg
      elsif arg.nil?
        time_klass.now
      else
        if arg.is_a?(String) && Time.respond_to?(:parse)
          time_klass.parse(arg)
        else
          # we'll just assume it's a list of y/m/d/h/m/s
          year   = arg        || 2000
          month  = args.shift || 1
          day    = args.shift || 1
          hour   = args.shift || 0
          minute = args.shift || 0
          second = args.shift || 0
          time_klass.local(year, month, day, hour, minute, second)
        end
      end
    end

    def compute_travel_offset
      time.to_r - Time.now_without_mock_time.to_r
    end

    def times_are_equal_within_epsilon t1, t2, epsilon_in_seconds
      (t1 - t2).abs < epsilon_in_seconds
    end

    def time_klass
      Time.respond_to?(:zone) && Time.zone ? Time.zone : Time
    end
  end
end
