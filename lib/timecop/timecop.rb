require 'singleton'
require File.join(File.dirname(__FILE__), "time_stack_item")

# Timecop
# * Wrapper class for manipulating the extensions to the Time, Date, and DateTime objects
# * Allows us to "freeze" time in our Ruby applications.
# * Optionally allows time travel to simulate a running clock, such time is not technically frozen.
#
# This is very useful when your app's functionality is dependent on time (e.g.
# anything that might expire).  This will allow us to alter the return value of
# Date.today, Time.now, and DateTime.now, such that our application code _never_ has to change.
class Timecop
  include Singleton

  PAUSE_OPTION_KEYS = [
    :pause, :paused, :pause_outer, :pause_scale, :pause_travel, :pause_timeline,
    :pause_elapsed, :elapsed_pause, :pause_time, :pause_external, :preserve_outer,
    :hold, :hold_outer, :freeze, :freeze_outer, :freeze_scale, :freeze_travel,
    :freeze_clock, :pause_clock
  ].freeze
  PAUSE_STRATEGY_KEYS = [
    :strategy, :mode, :behavior, :time_strategy, :elapsed_strategy,
    :freeze_strategy, :outer, :scale, :elapsed
  ].freeze
  PAUSE_SYMBOLS = [
    :pause, :paused, :pause_outer, :freeze_outer, :hold, :hold_outer,
    :preserve_outer, :pause_clock
  ].freeze
  HIDE_SYMBOLS = [:default, :hide, :hidden, :old, :advance, :retain].freeze
  PAUSE_NOW_EPSILON = 0.001

  class << self
    private :instance

    # Allows you to run a block of code and "fake" a time throughout the execution of that block.
    # This is particularly useful for writing test methods where the passage of time is critical to the business
    # logic being tested.  For example:
    #
    #   joe = User.find(1)
    #   joe.purchase_home()
    #   assert !joe.mortgage_due?
    #   Timecop.freeze(2008, 10, 5) do
    #     assert joe.mortgage_due?
    #   end
    #
    # freeze and travel will respond to several different arguments:
    # 1. Timecop.freeze(time_inst)
    # 2. Timecop.freeze(datetime_inst)
    # 3. Timecop.freeze(date_inst)
    # 4. Timecop.freeze(offset_in_seconds)
    # 5. Timecop.freeze(year, month, day, hour=0, minute=0, second=0)
    # 6. Timecop.freeze() # Defaults to Time.now
    #
    # When a block is also passed, Time.now, DateTime.now and Date.today are all reset to their
    # previous values after the block has finished executing.  This allows us to nest multiple
    # calls to Timecop.travel and have each block maintain it's concept of "now."
    #
    # The Process.clock_gettime call mocks both CLOCK::MONOTIC and CLOCK::REALTIME
    #
    # CLOCK::MONOTONIC works slightly differently than other clocks. This clock cannot move to a
    # particular date/time. So the only option that changes this clock is #4 which will move the
    # clock the requested offset. Otherwise the clock is frozen to the current tick.
    #
    # * Note: Timecop.freeze will actually freeze time.  This can cause unanticipated problems if
    #   benchmark or other timing calls are executed, which implicitly expect Time to actually move
    #   forward.
    #
    # * Rails Users: Be especially careful when setting this in your development environment in a
    #   rails project.  Generators will load your environment, including the migration generator,
    #   which will lead to files being generated with the timestamp set by the Timecop.freeze call
    #   in your dev environment
    #
    # Returns the value of the block if one is given, or the mocked time.
    def freeze(*args, &block)
      send_travel(:freeze, *args, &block)
    end

    # Allows you to run a block of code and "fake" a time throughout the execution of that block.
    # See Timecop#freeze for a sample of how to use (same exact usage syntax)
    #
    # * Note: Timecop.travel will not freeze time (as opposed to Timecop.freeze).  This is a particularly
    #   good candidate for use in environment files in rails projects.
    #
    # Returns the value of the block if one is given, or the mocked time.
    def travel(*args, &block)
      send_travel(:travel, *args, &block)
    end

    # Allows you to run a block of code and "scale" a time throughout the execution of that block.
    # The first argument is a scaling factor, for example:
    #   Timecop.scale(2) do
    #     ... time will 'go' twice as fast here
    #   end
    # See Timecop#freeze for exact usage of the other arguments
    #
    # Returns the value of the block if one is given, or the mocked time.
    def scale(*args, &block)
      send_travel(:scale, *args, &block)
    end

    # Freezes time while also holding the surrounding scaled or travelled
    # timeline at its current position.  The time spent inside the block is
    # not applied to the outer clock when the block exits.
    #
    #   Timecop.scale(3) do
    #     ...
    #     Timecop.pause do
    #       ...
    #     end
    #     ...
    #   end
    #
    # See Timecop#freeze for the accepted time arguments.
    def pause(*args, &block)
      send_travel(:freeze, *args, {:pause => true}, &block)
    end
    alias :pause_timeline :pause

    def baseline
      instance.baseline
    end

    def baseline=(baseline)
      instance.baseline = baseline
    end

    # Reverts back to system's Time.now, Date.today and DateTime.now (if it exists) permamently when
    # no block argument is given, or temporarily reverts back to the system's time temporarily for
    # the given block.
    def return(&block)
      if block_given?
        instance.return(&block)
      else
        instance.unmock!
        nil
      end
    end
    alias :unfreeze :return

    def return_to_baseline
      instance.return_to_baseline
      Time.now
    end

    def top_stack_item #:nodoc:
      instance.stack.last
    end

    def safe_mode=(safe)
      @safe_mode = safe
    end

    def safe_mode?
      @safe_mode ||= false
    end

    def thread_safe=(t)
      instance.thread_safe = t
    end

    def thread_safe
      instance.thread_safe
    end

    # Returns whether or not Timecop is currently frozen
    def frozen?
      !instance.stack.empty? && instance.stack.last.mock_type == :freeze
    end

    # Returns whether or not Timecop is currently travelled
    def travelled?
      !instance.stack.empty? && instance.stack.last.mock_type == :travel
    end

    # Returns whether or not Timecop is currently scaled
    def scaled?
      !instance.stack.empty? && instance.stack.last.mock_type == :scale
    end

    def mock_process_clock=(mock)
      @mock_process_clock = mock
    end

    def mock_process_clock?
      @mock_process_clock ||= false
    end

    private
    def send_travel(mock_type, *args, &block)
      val = instance.travel(mock_type, *args, &block)
      block_given? ? val : Time.now
    end
  end

  def baseline=(b)
    set_baseline(b)
    stack << TimeStackItem.new(:travel, b)
  end

  def baseline
    if @thread_safe
      Thread.current[:timecop_baseline]
    else
      @baseline
    end
  end

  def set_baseline(b)
    if @thread_safe
      Thread.current[:timecop_baseline] = b
    else
      @baseline = b
    end
  end

  def stack
    if @thread_safe
      Thread.current[:timecop_stack] ||= []
      Thread.current[:timecop_stack]
    else
      @stack
    end
  end

  def set_stack(s)
    if @thread_safe
      Thread.current[:timecop_stack] = s
    else
      @stack = s
    end
  end

  def initialize #:nodoc:
    @stack = []
    @safe = nil
    @thread_safe = false
  end

  def thread_safe=(t)
    initialize
    @thread_safe = t
  end

  def thread_safe
    @thread_safe
  end

  def travel(mock_type, *args, &block) #:nodoc:
    raise SafeModeException if Timecop.safe_mode? && !block_given? && !@safe

    args, pause_option_found, pause_option = extract_pause_option(args)
    stack_backup = stack.dup
    outer_now = if mock_type == :freeze
      stack_backup.last ? stack_backup.last.time : Time.now_without_mock_time
    end

    pause_requested = mock_type == :freeze && pause_option_found && pause_option
    stack_item = TimeStackItem.new(mock_type, *args, :timecop_pause => pause_requested)

    if mock_type == :freeze && !pause_option_found && block_given? &&
       auto_pause_freeze?(stack_backup, stack_item, outer_now)
      stack_item.pause!
    end

    stack << stack_item

    if block_given?
      pause_owner = false
      if stack_item.pause?
        pause_owner = stack_backup.none? { |item| item.pause? }
        if pause_owner
          pause_start_wall = Time.now_without_mock_time.to_r
          pause_start_monotonic = Process.clock_gettime_without_mock(Process::CLOCK_MONOTONIC, :nanosecond)
        end
      end

      safe_backup = @safe
      @safe = true
      begin
        yield stack_item.time
      ensure
        if stack_item.pause? && pause_owner
          pause_end_wall = Time.now_without_mock_time.to_r
          pause_end_monotonic = Process.clock_gettime_without_mock(Process::CLOCK_MONOTONIC, :nanosecond)
          wall_delta = pause_end_wall - pause_start_wall
          monotonic_delta = pause_end_monotonic - pause_start_monotonic
          stack_backup.each do |item|
            item.add_paused_duration(wall_delta, monotonic_delta)
          end
        end
        stack.replace stack_backup
        @safe = safe_backup
      end
    end
  end

  def return(&block)
    current_stack = stack
    current_baseline = baseline
    unmock!
    yield
  ensure
    set_stack current_stack
    set_baseline current_baseline
  end

  def unmock! #:nodoc:
    set_baseline nil
    set_stack []
  end

  def return_to_baseline
    if baseline
      set_stack [stack.shift]
    else
      unmock!
    end
  end

  private

  def extract_pause_option(args)
    filtered = args.dup
    found = false
    explicit = nil

    filtered.delete_if do |arg|
      if arg.is_a?(Hash)
        option_key = PAUSE_OPTION_KEYS.find { |key| arg.key?(key) }
        strategy_key = PAUSE_STRATEGY_KEYS.find { |key| arg.key?(key) }
        if option_key
          found = true
          explicit = pause_option_value(arg[option_key])
          true
        elsif strategy_key
          found = true
          explicit = pause_option_value(arg[strategy_key])
          true
        else
          false
        end
      elsif arg.is_a?(Symbol) && PAUSE_SYMBOLS.include?(arg)
        found = true
        explicit = true
        true
      elsif arg.is_a?(Symbol) && HIDE_SYMBOLS.include?(arg)
        found = true
        explicit = false
        true
      elsif arg == true
        found = true
        explicit = true
        true
      elsif arg == false
        found = true
        explicit = false
        true
      else
        false
      end
    end

    [filtered, found, explicit]
  end

  def pause_option_value(value)
    case value
    when true, :pause, :paused, :outer, :hold, :elapsed, :freeze,
         :freeze_outer, :freeze_scale, :freeze_travel
      true
    when false, nil, :default, :hide, :hidden, :old, :advance, :retain, :none
      false
    else
      !!value
    end
  end

  def auto_pause_freeze?(stack_backup, stack_item, outer_now)
    return false unless stack_backup.any? { |item| item.mock_type == :scale }

    target = stack_item.time
    reference = outer_now
    target = target.to_time if !target.is_a?(Time) && target.respond_to?(:to_time)
    reference = reference.to_time if !reference.is_a?(Time) && reference.respond_to?(:to_time)
    (target - reference).abs <= PAUSE_NOW_EPSILON
  end

  class SafeModeException < StandardError
    def initialize
      super "Safe mode is enabled, only calls passing a block are allowed."
    end
  end
end

# This must be done after TimeCop is available
require File.join(File.dirname(__FILE__), "time_extensions")
