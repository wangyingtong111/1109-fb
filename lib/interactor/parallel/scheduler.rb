module Interactor
  module Parallel
    # Internal: Coordinates deterministic, controllable interleaving of
    # parallel branches. Branch interactors do not share a context, so waiting
    # at a gate never exposes another branch's uncommitted state; the scheduler
    # only controls execution ordering.
    #
    # A schedule maps each gate name to the ordered list of branch names that
    # may pass through it. When a branch reaches a gate it blocks until its
    # name reaches the front of that gate's queue, then proceeds and allows the
    # next branch through. Gates that have no schedule entry are non-blocking,
    # so ordinary runs are unaffected.
    class Scheduler
      # Internal: A single per-gate queue guarded by a Mutex and ConditionVariable.
      class Gate
        def initialize(order)
          @order = order
          @remaining = order.dup
          @mutex = Mutex.new
          @condition = ConditionVariable.new
        end

        # Internal: Block until the named branch is the next scheduled branch.
        #
        # branch_name - The Symbol name of the branch reaching the gate.
        #
        # Returns nothing.
        def await(branch_name)
          @mutex.synchronize do
            if @order.include?(branch_name)
              @condition.wait(@mutex) until @remaining.first == branch_name
              @remaining.shift
            end
            @condition.broadcast
          end
        end
      end

      # Internal: Initialize a Scheduler.
      #
      # schedule - A Hash of gate name => ordered Array of branch names.
      def initialize(schedule = {})
        @gates = {}
        schedule.each { |gate, order| @gates[gate.to_sym] = Gate.new(order.map(&:to_sym)) }
      end

      # Internal: Wait at a named gate until the branch is scheduled to run.
      # Unknown gates are passed through immediately.
      #
      # gate        - The Symbol name of the gate.
      # branch_name - The Symbol name of the waiting branch.
      #
      # Returns nothing.
      def await(gate, branch_name)
        target = @gates[gate.to_sym]
        target.await(branch_name.to_sym) if target
      end
    end
  end
end
