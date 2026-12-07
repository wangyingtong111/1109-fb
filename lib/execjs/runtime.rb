require "execjs/batch"

module ExecJS
  # Abstract base class for runtimes
  class Runtime
    class Context
      def initialize(runtime, source = "", options = {})
      end

      # Evaluates the +source+ in the context of a function body and returns the
      # returned value.
      #
      #   context.exec("return 1") # => 1
      #   context.exec("1")        # => nil (nothing was returned)
      def exec(source, options = {})
        raise NotImplementedError
      end

      # Evaluates the +source+ as an expression and returns the result.
      #
      #   context.eval("1")        # => 1
      #   context.eval("return 1") # => Raises SyntaxError
      def eval(source, options = {})
        raise NotImplementedError
      end

      # Evaluates +source+ as an expression (which should be of type
      # +function+), and calls the function with the given arguments.
      # The function will be evaluated with the global object as +this+.
      #
      #   context.call("function(a, b) { return a + b }", 1, 1) # => 2
      #   context.call("CoffeeScript.compile", "1 + 1")
      def call(source, *args)
        raise NotImplementedError
      end

      # Runs the operations in order and returns one result per operation.
      #
      # Runtimes that can execute an atomic batch override this method. The
      # default implementation runs the batch against a fresh context built
      # from the source that has already been committed, and only adopts that
      # context if every operation succeeds.
      def batch(*steps, &block)
        operations = ExecJS::Batch.collect(steps, &block)
        return ExecJS::BatchResult.new([], operations: []) if operations.empty?

        if @execjs_runtime && defined?(@execjs_base_source)
          batch_with_snapshot(operations)
        else
          results = operations.map { |operation| operation.call(self) }
          ExecJS::BatchResult.new(results, operations: operations)
        end
      end
      alias call_group batch
      alias batch_call batch
      alias call_batch batch
      alias group batch
      alias group_call batch
      alias transaction batch
      alias sequence batch
      alias multi_call batch
      alias bulk_call batch

      private
        def batch_with_snapshot(operations)
          source = [@execjs_base_source, @execjs_committed_source].compact.reject(&:empty?).join("\n")
          shadow = @execjs_runtime.compile(source, @execjs_compile_options || {})
          started = []
          completed = []
          results = []
          step_index = nil

          operations.each_with_index do |operation, index|
            started << index
            results << operation.call(shadow)
            completed << index
          rescue Exception => error
            step_index = index
            attach_batch_error(error, operations, step_index, started, completed, results)
            raise
          end

          committed = operations.map(&:to_source).join("\n")
          @execjs_committed_source = [@execjs_committed_source, committed].compact.reject(&:empty?).join("\n")
          adopt(shadow)

          ExecJS::BatchResult.new(
            results,
            started_steps: started,
            completed_steps: completed,
            operations: operations
          )
        end

        def adopt(shadow)
          shadow.instance_variables.each do |name|
            next if [:@execjs_runtime, :@execjs_base_source, :@execjs_compile_options, :@execjs_committed_source].include?(name)
            instance_variable_set(name, shadow.instance_variable_get(name))
          end
        end

        def attach_batch_error(error, operations, step_index, started, completed, results)
          return unless error.is_a?(Exception)

          error.extend(ExecJS::BatchError)
          error.instance_variable_set(:@step_index, step_index)
          error.instance_variable_set(:@started_steps, started)
          error.instance_variable_set(:@completed_steps, completed)
          error.instance_variable_set(:@results, results)
          error.instance_variable_set(:@operations, operations)
          error.instance_variable_set(:@batch_metadata, {
            "failed" => step_index,
            "started" => started,
            "completed" => completed,
            "results" => results
          })
        end
    end

    def name
      raise NotImplementedError
    end

    def context_class
      self.class::Context
    end

    def exec(source, options = {})
      context = compile("", options)

      if context.method(:exec).arity == 1
        context.exec(source)
      else
        context.exec(source, options)
      end
    end

    def eval(source, options = {})
      context = compile("", options)

      if context.method(:eval).arity == 1
        context.eval(source)
      else
        context.eval(source, options)
      end
    end

    def compile(source, options = {})
      if context_class.instance_method(:initialize).arity == 2
        context = context_class.new(self, source)
      else
        context = context_class.new(self, source, options)
      end

      context.instance_variable_set(:@execjs_runtime, self)
      context.instance_variable_set(:@execjs_base_source, source)
      context.instance_variable_set(:@execjs_compile_options, options)
      context
    end

    def batch(*steps, &block)
      compile("").batch(*steps, &block)
    end
    alias call_group batch
    alias batch_call batch
    alias call_batch batch
    alias group batch
    alias sequence batch

    def deprecated?
      false
    end

    def available?
      raise NotImplementedError
    end
  end
end
