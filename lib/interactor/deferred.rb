module Interactor
  # Internal: Defers selected hooks until the outermost invocation succeeds.
  #
  # An invocation may be a single interactor or an organizer with arbitrarily
  # nested organizers. Deferred hooks registered by a successful nested
  # invocation are handed to its parent. They are only called after the
  # outermost invocation has completed successfully, at which point each
  # registered hook is called exactly once.
  module Deferred
    STACK_KEY = :interactor_deferred_stack

    # Internal: A hook registered by an interactor invocation.
    class Action
      attr_reader :interactor, :hook

      def initialize(interactor, hook)
        @interactor = interactor
        @hook = hook
      end

      def call
        if hook.is_a?(Symbol)
          interactor.send(hook)
        else
          interactor.instance_exec(&hook)
        end
      end

      def label
        hook.is_a?(Symbol) ? hook : :block
      end

      def context
        interactor.context
      end

      def to_h
        {
          interactor: interactor,
          interactor_class: interactor.class,
          hook: hook,
          label: label
        }
      end
    end

    # Internal: The deferred actions owned by one invocation.
    class Frame
      attr_reader :owner, :context, :actions

      def initialize(owner, context)
        @owner = owner
        @context = context
        @actions = []
        @state = :open
      end

      def open?
        @state == :open
      end

      def committed?
        @state == :committed
      end

      def failed?
        @state == :failed
      end

      def discarded?
        @state == :discarded
      end

      def defer(interactor, hook)
        return false unless open?
        return false if interactor.context.respond_to?(:rolled_back?) &&
          interactor.context.rolled_back?

        actions << Action.new(interactor, hook)
        true
      end

      def absorb(child)
        return false unless open?

        actions.concat(child.actions)
        child.actions.clear
        true
      end

      def commit!
        return [] unless open?

        @state = :committing
        pending = actions.dup
        actions.clear
        sent = []

        until pending.empty?
          action = pending.shift

          begin
            action.call
          rescue => error
            @state = :failed
            raise DeferredError.new(
              self,
              sent: sent,
              unsent: pending,
              failed: action,
              error: error
            )
          end

          sent << action
        end

        @state = :committed
        sent
      end

      def discard!
        actions.clear
        @state = :discarded unless committed? || failed?
        false
      end

      protected

      attr_reader :state
    end

    class << self
      # Internal: Register deferred work with the active invocation. When there
      # is no active invocation, the work is run immediately.
      def register(interactor, hook)
        frame = current

        if frame
          frame.defer(interactor, hook)
        else
          Action.new(interactor, hook).call
        end
      end

      # Internal: Start tracking an invocation.
      def begin(owner, context)
        stack = Thread.current[STACK_KEY] ||= []
        frame = Frame.new(owner, context)
        stack.push(frame)
        frame
      end

      # Internal: Finish tracking an invocation. Successful nested frames pass
      # their actions to their parent. Only a successful outermost frame calls
      # its actions.
      def finish(frame, successful:)
        stack = Thread.current[STACK_KEY]

        if stack && stack.last.equal?(frame)
          stack.pop
        elsif stack
          stack.delete(frame)
        end

        Thread.current[STACK_KEY] = nil if stack && stack.empty?

        if successful
          if stack && !stack.empty?
            frame.discard! unless stack.last.absorb(frame)
          else
            frame.commit!
          end
        else
          frame.discard!
        end

        frame
      end

      # Internal: Discard pending actions belonging to the given context. This
      # is used when a context is rolled back before the outermost invocation
      # has committed.
      def discard(context)
        stack = Thread.current[STACK_KEY]
        return false unless stack

        stack.each do |frame|
          frame.discard! if frame.context.equal?(context)
        end

        true
      end

      # Internal: The frame currently executing in this thread.
      def current
        stack = Thread.current[STACK_KEY]
        stack && stack.last
      end

      # Public: The actions waiting for the current invocation to commit.
      #
      # Returns an Array of Interactor::Deferred::Action instances.
      def pending
        frame = current
        frame ? frame.actions.dup : []
      end
    end
  end

  # Public: Raised when a deferred action fails while the outermost invocation
  # is being committed.
  #
  # The failed action, all actions that were already sent, and all actions that
  # were not attempted are available on the error.
  class DeferredError < StandardError
    attr_reader :frame, :sent, :unsent, :failed, :error

    def initialize(frame, sent:, unsent:, failed:, error:)
      @frame = frame
      @sent = sent.dup.freeze
      @unsent = unsent.dup.freeze
      @failed = failed
      @error = error
      super(build_message)
    end

    def context
      frame.context
    end

    def pending
      unsent
    end

    def original_error
      error
    end

    def sent_actions
      sent
    end

    def unsent_actions
      unsent
    end

    def failed_action
      failed
    end

    def actions
      sent + [failed] + unsent
    end

    def to_h
      {
        sent: sent.map(&:to_h),
        failed: failed.to_h,
        unsent: unsent.map(&:to_h),
        error: error
      }
    end

    private

    def build_message
      "#{error.class}: #{error.message} " \
        "(#{sent.length} deferred action(s) sent, " \
        "#{unsent.length} not sent, " \
        "failed on #{failed.label.inspect})"
    end
  end

  # Public: Backwards-compatible aliases for the deferred error name.
  ConfirmationError = DeferredError
  DeferredConfirmationError = DeferredError
end
