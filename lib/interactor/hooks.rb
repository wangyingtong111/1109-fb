module Interactor
  # Internal: Methods relating to supporting hooks around Interactor invocation.
  module Hooks
    # Public: Error raised when an around hook misuses its continuation while
    # strict around hooks are enabled. A strict around hook must invoke its
    # continuation exactly once or explicitly skip invocation with "skip!".
    class ContinuationError < StandardError; end

    # Internal: Install Interactor's behavior in the given class.
    def self.included(base)
      base.class_eval do
        extend ClassMethods
      end
    end

    # Internal: Interactor::Hooks class methods.
    module ClassMethods
      # Public: Declare hooks to run around Interactor invocation. The around
      # method may be called multiple times; subsequent calls append declared
      # hooks to existing around hooks.
      #
      # hooks - Zero or more Symbol method names representing instance methods
      #         to be called around interactor invocation. Each instance method
      #         invocation receives an argument representing the next link in
      #         the around hook chain.
      # block - An optional block to be executed as a hook. If given, the block
      #         is executed after methods corresponding to any given Symbols.
      #
      # Examples
      #
      #   class MyInteractor
      #     include Interactor
      #
      #     around :time_execution
      #
      #     around do |interactor|
      #       puts "started"
      #       interactor.call
      #       puts "finished"
      #     end
      #
      #     def call
      #       puts "called"
      #     end
      #
      #     private
      #
      #     def time_execution(interactor)
      #       context.start_time = Time.now
      #       interactor.call
      #       context.finish_time = Time.now
      #     end
      #   end
      #
      # Returns nothing.
      def around(*hooks, &block)
        hooks << block if block
        hooks.each { |hook| around_hooks.push(hook) }
      end

      # Public: Require around hooks to invoke their continuation exactly
      # once or to explicitly skip invocation by calling "skip!". With strict
      # around hooks enabled, an around hook that invokes its continuation
      # more than once raises Interactor::Hooks::ContinuationError before the
      # continuation is entered again, and an around hook that returns without
      # invoking its continuation or calling "skip!" raises
      # Interactor::Hooks::ContinuationError after the hook returns.
      #
      # value - A Boolean enabling or disabling strict around hooks.
      #         (default: true)
      #
      # Examples
      #
      #   class MyInteractor
      #     include Interactor
      #
      #     strict_around_hooks
      #
      #     around do |interactor|
      #       if context.already_processed?
      #         skip!
      #       else
      #         interactor.call
      #       end
      #     end
      #   end
      #
      # Returns nothing.
      def strict_around_hooks(value = true)
        @strict_around_hooks = value
      end

      # Internal: Whether strict around hooks are enabled. See
      # "strict_around_hooks".
      #
      # Returns true or false.
      def strict_around_hooks?
        @strict_around_hooks || false
      end

      # Public: Declare hooks to run before Interactor invocation. The before
      # method may be called multiple times; subsequent calls append declared
      # hooks to existing before hooks.
      #
      # hooks - Zero or more Symbol method names representing instance methods
      #         to be called before interactor invocation.
      # block - An optional block to be executed as a hook. If given, the block
      #         is executed after methods corresponding to any given Symbols.
      #
      # Examples
      #
      #   class MyInteractor
      #     include Interactor
      #
      #     before :set_start_time
      #
      #     before do
      #       puts "started"
      #     end
      #
      #     def call
      #       puts "called"
      #     end
      #
      #     private
      #
      #     def set_start_time
      #       context.start_time = Time.now
      #     end
      #   end
      #
      # Returns nothing.
      def before(*hooks, &block)
        hooks << block if block
        hooks.each { |hook| before_hooks.push(hook) }
      end

      # Public: Declare hooks to run after Interactor invocation. The after
      # method may be called multiple times; subsequent calls prepend declared
      # hooks to existing after hooks.
      #
      # hooks - Zero or more Symbol method names representing instance methods
      #         to be called after interactor invocation.
      # block - An optional block to be executed as a hook. If given, the block
      #         is executed before methods corresponding to any given Symbols.
      #
      # Examples
      #
      #   class MyInteractor
      #     include Interactor
      #
      #     after :set_finish_time
      #
      #     after do
      #       puts "finished"
      #     end
      #
      #     def call
      #       puts "called"
      #     end
      #
      #     private
      #
      #     def set_finish_time
      #       context.finish_time = Time.now
      #     end
      #   end
      #
      # Returns nothing.
      def after(*hooks, &block)
        hooks << block if block
        hooks.each { |hook| after_hooks.unshift(hook) }
      end

      # Internal: An Array of declared hooks to run around Interactor
      # invocation. The hooks appear in the order in which they will be run.
      #
      # Examples
      #
      #   class MyInteractor
      #     include Interactor
      #
      #     around :time_execution, :use_transaction
      #   end
      #
      #   MyInteractor.around_hooks
      #   # => [:time_execution, :use_transaction]
      #
      # Returns an Array of Symbols and Procs.
      def around_hooks
        @around_hooks ||= []
      end

      # Internal: An Array of declared hooks to run before Interactor
      # invocation. The hooks appear in the order in which they will be run.
      #
      # Examples
      #
      #   class MyInteractor
      #     include Interactor
      #
      #     before :set_start_time, :say_hello
      #   end
      #
      #   MyInteractor.before_hooks
      #   # => [:set_start_time, :say_hello]
      #
      # Returns an Array of Symbols and Procs.
      def before_hooks
        @before_hooks ||= []
      end

      # Internal: An Array of declared hooks to run before Interactor
      # invocation. The hooks appear in the order in which they will be run.
      #
      # Examples
      #
      #   class MyInteractor
      #     include Interactor
      #
      #     after :set_finish_time, :say_goodbye
      #   end
      #
      #   MyInteractor.after_hooks
      #   # => [:say_goodbye, :set_finish_time]
      #
      # Returns an Array of Symbols and Procs.
      def after_hooks
        @after_hooks ||= []
      end
    end

    private

    # Internal: Run around, before and after hooks around yielded execution. The
    # required block is surrounded with hooks and executed.
    #
    # Examples
    #
    #   class MyProcessor
    #     include Interactor::Hooks
    #
    #     def process_with_hooks
    #       with_hooks do
    #         process
    #       end
    #     end
    #
    #     def process
    #       puts "processed!"
    #     end
    #   end
    #
    # Returns nothing.
    def with_hooks
      run_around_hooks do
        run_before_hooks
        yield
        run_after_hooks
      end
    end

    # Internal: Run around hooks.
    #
    # Returns nothing.
    def run_around_hooks(&block)
      self.class.around_hooks.reverse.inject(block) { |chain, hook|
        if self.class.strict_around_hooks?
          strict_around_link(hook, chain)
        else
          proc { run_hook(hook, chain) }
        end
      }.call
    end

    # Internal: Build a strict around hook chain link. The returned proc runs
    # the given hook with a continuation that may be invoked at most once. If
    # the continuation is invoked a second time, an
    # Interactor::Hooks::ContinuationError is raised before the rest of the
    # chain is entered again. If the hook returns without invoking its
    # continuation or explicitly skipping with "skip!", an
    # Interactor::Hooks::ContinuationError is raised.
    #
    # hook - A Symbol or Proc around hook.
    # chain - A Proc representing the rest of the around hook chain.
    #
    # Returns a Proc wrapping the hook.
    def strict_around_link(hook, chain)
      state = {called: false, skipped: false}
      continuation = proc do
        if state[:called]
          raise ContinuationError, "around hook continuation was already called"
        end
        if state[:skipped]
          raise ContinuationError, "around hook continuation was called after the hook skipped"
        end
        state[:called] = true
        chain.call
      end
      proc do
        strict_around_states.push(state)
        begin
          run_hook(hook, continuation)
          unless state[:called] || state[:skipped]
            raise ContinuationError, "around hook must call its continuation once or skip!"
          end
        ensure
          strict_around_states.pop
        end
      end
    end

    # Public: Explicitly skip invocation of the current strict around hook's
    # continuation. A skipped interactor is neither called nor tracked in the
    # context, so it is not rolled back upon a downstream failure.
    #
    # Returns nothing.
    # Raises Interactor::Hooks::ContinuationError if called outside of a
    #   strict around hook or if the continuation was already called or
    #   skipped.
    def skip!
      state = strict_around_states.last
      unless state
        raise ContinuationError, "skip! may only be called from a strict around hook"
      end
      if state[:called]
        raise ContinuationError, "around hook already called its continuation"
      end
      if state[:skipped]
        raise ContinuationError, "around hook already skipped"
      end
      state[:skipped] = true
    end

    # Internal: A stack of the strict around hook states currently being run,
    # innermost last.
    #
    # Returns an Array of Hashes.
    def strict_around_states
      @strict_around_states ||= []
    end

    # Internal: Run before hooks.
    #
    # Returns nothing.
    def run_before_hooks
      run_hooks(self.class.before_hooks)
    end

    # Internal: Run after hooks.
    #
    # Returns nothing.
    def run_after_hooks
      run_hooks(self.class.after_hooks)
    end

    # Internal: Run a colection of hooks. The "run_hooks" method is the common
    # interface by which collections of either before or after hooks are run.
    #
    # hooks - An Array of Symbol and Proc hooks.
    #
    # Returns nothing.
    def run_hooks(hooks)
      hooks.each { |hook| run_hook(hook) }
    end

    # Internal: Run an individual hook. The "run_hook" method is the common
    # interface by which an individual hook is run. If the given hook is a
    # symbol, the method is invoked whether public or private. If the hook is a
    # proc, the proc is evaluated in the context of the current instance.
    #
    # hook - A Symbol or Proc hook.
    # args - Zero or more arguments to be passed as block arguments into the
    #        given block or as arguments into the method described by the given
    #        Symbol method name.
    #
    # Returns nothing.
    def run_hook(hook, *args)
      hook.is_a?(Symbol) ? send(hook, *args) : instance_exec(*args, &hook)
    end
  end
end
