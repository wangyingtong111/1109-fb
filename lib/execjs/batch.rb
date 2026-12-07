require "json"

module ExecJS
  # The values returned by a successful batch. It behaves like an Array while
  # also exposing the execution metadata for callers that need it.
  class BatchResult < Array
    attr_reader :started_steps, :completed_steps, :operations

    def initialize(values = [], started_steps: [], completed_steps: [], operations: [])
      super(values)
      @started_steps = started_steps
      @completed_steps = completed_steps
      @operations = operations
    end

    def [](key, *rest)
      if key.is_a?(Symbol) && rest.empty?
        case key
        when :results, :outputs, :step_results, :values
          self
        when :started, :started_steps, :attempted_steps
          started_steps
        when :completed, :completed_steps, :successful_steps
          completed_steps
        when :operations, :steps
          operations
        end
      else
        super
      end
    end

    def results
      self
    end

    def outputs
      self
    end

    def step_results
      self
    end

    def values
      self
    end

    def to_h
      {
        "results" => to_a,
        "started_steps" => started_steps,
        "completed_steps" => completed_steps,
        "operations" => operations
      }
    end
    alias metadata to_h
  end

  # Mixed into the original error instance raised by a failed batch. Keeping
  # the error class unchanged means existing ProgramError/RuntimeError rescue
  # clauses continue to work.
  module BatchError
    attr_reader :step_index, :started_steps, :completed_steps, :results, :batch_metadata, :operations

    def failed_step
      step_index
    end

    def step
      step_index
    end

    def index
      step_index
    end

    def step_number
      step_index && step_index + 1
    end

    def attempted_steps
      started_steps
    end
    alias started started_steps
    alias attempted_operations started_steps

    def preceding_steps
      started_steps - [step_index]
    end
    alias preceding_operations preceding_steps

    def successful_steps
      completed_steps
    end
    alias successful_operations completed_steps

    def completed
      completed_steps
    end

    def step_results
      results
    end

    def outputs
      results
    end
    alias values results
    alias operation_results results

    def failed_operation
      operations && operations[step_index]
    end
    alias operation failed_operation

    def batch
      batch_metadata
    end

    def failure_index
      step_index
    end
    alias failed_at failure_index
    alias operation_index failure_index

    def to_h
      batch_metadata || {}
    end
  end

  module Batch
    class Operation
      attr_reader :type, :source, :identifier, :args, :options

      def initialize(type, source: nil, identifier: nil, args: [], options: {})
        @type = type
        @source = source
        @identifier = identifier
        @args = args
        @options = options
      end

      def call(context)
        case type
        when :call
          context.call(identifier, *args)
        when :eval
          context.eval(source, options)
        when :exec
          context.exec(source, options)
        else
          raise ArgumentError, "unknown batch operation: #{type.inspect}"
        end
      end

      # A replayable statement used after a batch has been committed.
      def to_source
        case type
        when :call
          "(#{identifier}.apply(this, #{::JSON.generate(args)}));"
        when :eval
          "eval(#{::JSON.generate("(#{source})")});"
        when :exec
          "eval(#{::JSON.generate("(function() {\n#{source}\n})()")});"
        end
      end

      # A direct-eval expression catches syntax errors at runtime while still
      # evaluating in the surrounding context, so variables written by earlier
      # steps are visible to later steps.
      def to_expression
        case type
        when :call
          "eval(#{::JSON.generate("(#{identifier}.apply(this, #{::JSON.generate(args)}))")})"
        when :eval
          "eval(#{::JSON.generate("(#{source})")})"
        when :exec
          "eval(#{::JSON.generate("(function() {\n#{source}\n})()")})"
        end
      end
    end

    class Builder
      attr_reader :operations

      def initialize
        @operations = []
      end

      def call(identifier, *args)
        operations << Operation.new(:call, identifier: identifier, args: args)
        self
      end

      def eval(source, options = {})
        operations << Operation.new(:eval, source: source, options: options)
        self
      end

      def exec(source, options = {})
        operations << Operation.new(:exec, source: source, options: options)
        self
      end
      alias run exec

      def <<(operation)
        operation = Batch.operation(operation)
        operations << operation
        self
      end
    end

    module_function

    def collect(steps, &block)
      if block
        builder = Builder.new
        block.arity == 0 ? builder.instance_eval(&block) : block.call(builder)
        steps += builder.operations
      end

      normalize(steps)
    end

    def normalize(steps)
      steps = steps.dup

      if steps.length == 1 && steps.first.is_a?(Hash)
        list_key = [:calls, :operations, :steps, :batch].find { |key| steps.first.key?(key) }
        steps = steps.first[list_key] if list_key
      end

      if steps.length == 1
        first = steps.first
        if first.is_a?(Array) && !operation_array?(first) &&
            (first.first.is_a?(Array) || first.first.is_a?(Hash))
          steps = first
        end
      end

      steps.map { |step| operation(step) }
    end

    def operation(step)
      case step
      when Operation
        step
      when Hash
        hash_operation(step)
      when Array
        array_operation(step)
      when Symbol
        Operation.new(:call, identifier: step.to_s)
      when String
        Operation.new(:call, identifier: step)
      else
        raise ArgumentError, "unsupported batch operation: #{step.inspect}"
      end
    end

    def hash_operation(step)
      step = step.each_with_object({}) { |(key, value), hash| hash[key.to_sym] = value }
      options = step.fetch(:options, {})

      if step.key?(:call)
        value = step[:call]
        if value.is_a?(Array)
          identifier, *args = value
        else
          identifier, args = value, step.fetch(:args, step.fetch(:arguments, []))
        end
        Operation.new(:call, identifier: identifier, args: args, options: options)
      elsif step.key?(:eval)
        Operation.new(:eval, source: step[:eval], options: options)
      elsif step.key?(:exec) || step.key?(:run)
        Operation.new(:exec, source: step[:exec] || step[:run], options: options)
      elsif step.key?(:function) || step.key?(:method)
        identifier = step[:function] || step[:method]
        Operation.new(:call, identifier: identifier, args: step.fetch(:args, step.fetch(:arguments, [])), options: options)
      elsif step.key?(:source)
        type = step.fetch(:type, :exec).to_sym
        if type == :call
          identifier = step[:identifier] || step[:source]
          Operation.new(:call, identifier: identifier, args: step.fetch(:args, step.fetch(:arguments, [])), options: options)
        else
          Operation.new(type, source: step[:source], options: options)
        end
      else
        raise ArgumentError, "unsupported batch operation: #{step.inspect}"
      end
    end

    def array_operation(step)
      type, source, *rest = step
      type = type.to_sym if type.respond_to?(:to_sym)

      case type
      when :call
        identifier = source
        args = rest.length == 1 && rest.first.is_a?(Array) ? rest.first : rest
        Operation.new(:call, identifier: identifier, args: args)
      when :eval
        Operation.new(:eval, source: source, options: rest.first || {})
      when :exec, :run
        Operation.new(:exec, source: source, options: rest.first || {})
      else
        Operation.new(:call, identifier: step.first, args: step[1..-1])
      end
    end

    def operation_array?(step)
      first = step.first
      return false if first.is_a?(Hash) || first.is_a?(Array)
      return false unless first.respond_to?(:to_sym)

      [:call, :eval, :exec, :run].include?(first.to_sym)
    end
  end
end
