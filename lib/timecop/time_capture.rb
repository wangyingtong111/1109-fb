class Timecop
  # A snapshot of Timecop's virtual clock (the full time stack and baseline)
  # captured at a single point in time. The snapshot can later be activated
  # inside another Fiber, handing over the frozen/travelled/scaled clock that
  # was in effect when the capture was made, without keeping the original block
  # open and without leaking any time movement back to other consumers.
  class TimeCapture
    # Creates a Fiber wrapping the given block without starting it. The block
    # runs with +capture+ active whenever the Fiber is resumed, so the captured
    # clock is handed over to the Fiber's execution context.
    def self.fiber(capture, &block)
      Fiber.new do
        capture.activate(&block)
      end
    end

    def initialize(stack, baseline) #:nodoc:
      @stack = stack.map(&:dup)
      @baseline = baseline
    end

    # Runs the given block with the captured clock active. Time queries made
    # through the regular public entry points (Time.now, Date.today,
    # DateTime.now, Timecop.frozen?, ...) observe the captured stack, and any
    # nested travel/freeze/scale inside the block is discarded afterwards,
    # leaving both the capture and every other consumer untouched.
    def activate
      raise ArgumentError, "a block is required" unless block_given?

      Timecop.send(:instance).send(:with_captured_stack, @stack.map(&:dup), @baseline) do
        yield
      end
    end
    alias_method :run, :activate
    alias_method :use, :activate
    alias_method :call, :activate

    # The mock types of the captured time stack, in nesting order. The active
    # time mode (e.g. +:freeze+, +:travel+ or +:scale+) is always driven by the
    # actual stack captured, never by the caller's current stack.
    def mock_types
      @stack.map(&:mock_type)
    end
  end
end
