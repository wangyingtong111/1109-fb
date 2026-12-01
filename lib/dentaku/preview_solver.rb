require 'tsort'
require 'dentaku/exceptions'
require 'dentaku/flat_hash'

module Dentaku
  # Targeted evaluation of a formula set: computes only the requested
  # outputs plus the formulas those outputs actually need given the current
  # inputs. Branch guards (IF / CASE / AND / OR) decide which dependencies
  # are taken, so providers on untaken branches are never invoked. A fresh
  # solver is built for every request, keeping the value memo, the read
  # trace, and the error handler scoped to a single run -- nothing becomes
  # cross-request state.
  class PreviewSolver
    # The outcome of a preview run: the computed targets, the path each
    # target took through the formula set, and per-target errors for the
    # targets that could not be computed. Formulas that were not evaluated
    # never appear here.
    class Result
      attr_reader :values, :trace, :errors

      def initialize(values, trace, errors)
        @values = values
        @trace = trace
        @errors = errors
        @index = values.each_with_object({}) { |(k, v), h| h[k.to_s.downcase] = v }
      end

      def [](target)
        return values[target] if values.key?(target)

        @index[target.to_s.downcase]
      end

      def to_h
        values
      end

      # human-readable note of how a target was reached, e.g.
      # "total = 10 (via standard)"
      def explain(target)
        key = values.keys.find { |k| k.to_s.downcase == target.to_s.downcase }
        return nil unless key

        path = trace[key] || []
        note = path.empty? ? "directly from the given inputs" : "via #{path.join(' -> ')}"
        "#{key} = #{values[key].inspect} (#{note})"
      end
    end

    # Hash-like view handed to AST evaluation. Reads go through the
    # resolver, so formulas are only computed when actually needed and every
    # read is recorded for the trace. `merge` (used by the enum functions to
    # bind lambda arguments) returns a child context whose overlay shadows
    # names without touching the shared tables.
    class ResolutionContext
      def initialize(resolver, overlay = nil)
        @resolver = resolver
        @overlay = overlay
      end

      def fetch(name, *defaults, &block)
        return @overlay[name] if @overlay && @overlay.key?(name)

        @resolver.resolve(name, self) do
          if block
            block.call(name)
          elsif defaults.empty?
            raise KeyError, "key not found: #{name.inspect}"
          else
            defaults.first
          end
        end
      end

      def key?(name)
        (@overlay && @overlay.key?(name)) || @resolver.known?(name)
      end

      def [](name)
        return @overlay[name] if @overlay && @overlay.key?(name)

        @resolver.raw(name)
      end

      def []=(name, value)
        if @overlay && @overlay.key?(name)
          @overlay[name] = value
        else
          @resolver.memoize(name, value)
        end
      end

      def merge(overlay)
        ResolutionContext.new(@resolver, (@overlay || {}).merge(overlay))
      end
    end

    def initialize(expressions, targets, calculator, context = {})
      @calculator = calculator
      @targets = Array(targets)
      @expressions = FlatHash.from_hash(expressions)
      @given_context = context || {}
    end

    def solve!
      run(strict: true)
    end

    def solve(&block)
      run(strict: false, &block)
    end

    # the methods below are internal, but public so ResolutionContext can
    # reach them

    def resolve(name, context, &missing)
      is_formula = formulas.key?(name)
      record_read(name) if is_formula
      return @memo[name] if @memo.key?(name)

      if is_formula
        raise TSort::Cyclic, "circular reference to '#{name}'" if @resolving.include?(name)

        frame = []
        @resolving.push(name)
        @frame_stack.push(frame)
        begin
          value = evaluate_formula(name, context)
        ensure
          @frame_stack.pop
          @resolving.pop
        end
        @frames[name] = frame
        @memo[name] = value
        value
      elsif inputs.key?(name)
        @memo[name] = input_value(inputs[name], context)
      else
        missing.call
      end
    end

    def known?(name)
      formulas.key?(name) || inputs.key?(name)
    end

    def raw(name)
      return inputs[name] unless formulas.key?(name)

      expression = formulas.fetch(name).last
      expression.is_a?(String) ? calculator.ast(expression) : expression
    end

    def memoize(name, value)
      @memo[name] = value
    end

    private

    attr_reader :calculator, :targets, :expressions, :given_context

    def run(strict:, &error_handler)
      @strict = strict
      @error_handler = error_handler
      @memo = {}
      @frames = {}
      @frame_stack = []
      @resolving = []
      values = {}
      errors = {}

      targets.each do |target|
        resolve_target(target, values, errors)
      end

      Result.new(values, build_trace, errors)
    end

    def resolve_target(target, values, errors)
      name = normalize(target)
      synthetic = []
      @frame_stack.push(synthetic)
      begin
        values[target] = resolve(name, root_context) do
          raise UnboundVariableError.new([name]),
                "no value provided for variables: #{name}"
        end
      rescue Dentaku::Error, TSort::Cyclic => ex
        raise ex if @strict

        ex.assigned_to = target
        errors[target] = ex
        @error_handler&.call(ex)
      ensure
        @frame_stack.pop
        @frames[name] ||= synthetic
      end
    end

    def evaluate_formula(name, context)
      entry = raw(name)
      entry.is_a?(Dentaku::AST::Node) ? entry.value(context) : entry
    end

    # mirrors Identifier#value: stored formulas evaluate, procs provide
    def input_value(value, context)
      case value
      when Dentaku::AST::Node then value.value(context)
      when Proc then value.call
      else value
      end
    end

    def record_read(name)
      frame = @frame_stack.last
      frame << formulas.fetch(name).first if frame
    end

    def build_trace
      targets.each_with_object({}) do |target, trace|
        trace[target] = trace_for(normalize(target))
      end
    end

    def trace_for(name, seen = {})
      return [] if seen[name]

      seen[name] = true
      Array(@frames[name]).flat_map { |read| [read] + trace_for(normalize(read), seen) }
    end

    def root_context
      @root_context ||= ResolutionContext.new(self)
    end

    def formulas
      @formulas ||= expressions.each_with_object({}) do |(key, expression), table|
        table[normalize(key)] = [key, expression]
      end
    end

    def inputs
      @inputs ||= begin
        merged = calculator.memory.dup
        normalize_input(given_context).each { |key, value| merged[key] = value }
        merged["__evaluation_mode"] = @strict ? :strict : :permissive
        merged
      end
    end

    def normalize_input(data)
      flat = calculator.nested_data_support && data.each_value.any? { |v| v.is_a?(Hash) } ?
        FlatHash.from_hash_with_intermediates(data) : data
      flat.each_with_object({}) { |(key, value), h| h[normalize(key)] = value }
    end

    def normalize(name)
      calculator.standardize_case(name.to_s)
    end
  end
end
