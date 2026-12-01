require 'dentaku/dependency_resolver'
require 'dentaku/exceptions'
require 'dentaku/flat_hash'
require 'dentaku/solve_result'

module Dentaku
  class ReasonedExpressionSolver
    NO_VALUE = Object.new.freeze

    def initialize(expressions, calculator)
      @expression_hash = FlatHash.from_hash(expressions)
      @calculator = calculator
      @entries = {}
      @originals = {}
      @asts = {}
    end

    def solve(&block)
      @block = block
      prepare_expressions
      evaluate_facts
      evaluate_formulas
      expand_entries
    end

    private

    attr_reader :expression_hash, :calculator, :entries, :originals, :asts

    def prepare_expressions
      expression_hash.each do |key, expression|
        normalized = normalized_name(key)
        originals[normalized] = key

        if expression.nil?
          entries[normalized] = success(key, nil)
          next
        end

        begin
          asts[normalized] = calculator.ast(expression)
        rescue Dentaku::Error => ex
          entries[normalized] = failure(key, ex)
        end
      end
    end

    def evaluate_facts
      asts.each do |key, ast|
        next if entries.key?(key)
        next unless calculator.dependencies(ast, nil).empty?

        begin
          entries[key] = success(originals[key], fact_value(ast))
        rescue Dentaku::Error => ex
          entries[key] = failure(originals[key], ex)
        end
      end
    end

    def evaluate_formulas
      pending = asts.keys.reject { |key| entries.key?(key) }

      until pending.empty?
        ready = pending.find { |key| (dependencies_for(key, dependency_context) & pending).empty? }

        if ready
          evaluate_formula(ready, dependencies_for(ready, dependency_context))
          pending.delete(ready)
          next
        end

        if break_cycle_with_memory(pending)
          pending.reject! { |key| entries.key?(key) }
          next
        end

        cycles = pending_cycles(pending)
        if cycles.any?
          cycles.each { |cycle| mark_cycle(cycle) }
          pending.reject! { |key| entries.key?(key) }
          next
        end

        # Defensive fallback for an unorderable graph that is not a cycle.
        pending.dup.each do |key|
          evaluate_formula(key, dependencies_for(key, dependency_context))
          pending.delete(key)
        end
      end
    end

    def evaluate_formula(key, dependencies, memory_fallback: [])
      failed_dependencies = dependencies.select do |dependency|
        entry = entries[dependency]
        entry && !entry.success?
      end

      if failed_dependencies.any?
        entries[key] = blocked(key, dependencies, failed_dependencies)
        return
      end

      context = evaluation_context(memory_fallback: memory_fallback)
      exception = nil

      value = calculator.evaluate(asts[key], context) do |_expression, ex|
        exception = ex
        ex.assigned_to = originals[key].to_s if ex.respond_to?(:assigned_to=)
        direct_failure_value(key, ex)
      end

      if exception
        ex = exception
        ex.assigned_to = originals[key].to_s if ex.respond_to?(:assigned_to=)
        entries[key] = failure(originals[key], ex, value: value)
      else
        entries[key] = success(originals[key], value)
      end
    rescue Dentaku::Error => ex
      entries[key] = failure(originals[key], ex)
    end

    def dependencies_for(key, context)
      Array(dependencies_of(asts[key], context)).map { |dependency| normalized_name(dependency) }.uniq
    rescue Dentaku::Error
      Array(calculator.identifiers(asts[key])).map { |dependency| normalized_name(dependency) }.uniq
    end

    def dependencies_of(ast, context)
      case ast
      when Dentaku::AST::Node
        ast.dependencies(context)
      when Array
        ast.flat_map { |value| dependencies_of(value, context) }
      when Hash
        ast.values.flat_map { |value| dependencies_of(value, context) }
      else
        []
      end
    end

    def dependency_context
      evaluation_context
    end

    def evaluation_context(memory_fallback: [])
      context = {}

      calculator.memory.each do |key, value|
        normalized = normalized_name(key)
        next if expression_key?(normalized) && !entries[normalized]&.success?

        context[normalized] = value
      end

      entries.each do |key, entry|
        next unless entry.success?

        context[key] = entry.value
      end

      memory_fallback.each do |key|
        context[key] = calculator.memory[key] if calculator.memory.key?(key)
      end

      context
    end

    def break_cycle_with_memory(pending)
      pending_set = pending.each_with_object({}) { |key, h| h[key] = true }
      explicit = pending.each_with_object({}) do |key, graph|
        graph[key] = dependencies_for(key, dependency_context) & pending_set.keys
      end

      cycle_keys = DependencyResolver.cycles(explicit, false).flatten
      return false if cycle_keys.empty?

      candidate = cycle_keys.find do |key|
        (explicit[key] & pending_set.keys).all? { |dependency| calculator.memory.key?(dependency) }
      end
      return false unless candidate

      memory_dependencies = explicit[candidate] & pending_set.keys
      dependencies = dependencies_for(candidate, dependency_context.merge(
        memory_dependencies.each_with_object({}) do |key, h|
          h[key] = calculator.memory[key] if calculator.memory.key?(key)
        end
      ))
      evaluate_formula(candidate, dependencies, memory_fallback: memory_dependencies)
      true
    end

    def pending_cycles(pending)
      pending_set = pending.each_with_object({}) { |key, h| h[key] = true }
      graph = pending.each_with_object({}) do |key, result|
        result[key] = dependencies_for(key, dependency_context) & pending_set.keys
      end

      DependencyResolver.cycles(graph, false)
    end

    def mark_cycle(cycle)
      business_keys = cycle.map { |key| originals[key] }
      message = "cyclic dependency involving: #{business_keys.join(', ')}"
      exceptions = cycle.to_h do |key|
        ex = TSort::Cyclic.new(message)
        ex.extend(Dentaku::Error) unless ex.respond_to?(:assigned_to=)
        ex.assigned_to = originals[key].to_s
        [key, ex]
      end

      cycle.each do |key|
        ex = exceptions.fetch(key)
        value = @block ? @block.call(ex) : :undefined
        causes = cycle.map do |cycle_key|
          SolveCause.new(
            key: originals[cycle_key],
            exception: exceptions.fetch(cycle_key),
            path: [originals[key], originals[cycle_key]]
          )
        end
        entries[key] = SolveResult.new(
          key: originals[key],
          value: value,
          status: SolveResult::FAILURE,
          causes: causes,
          dependencies: cycle,
          cycle: business_keys,
          reason: ex
        )
      end
    end

    def blocked(key, dependencies, failed_dependencies)
      causes = failed_dependencies.flat_map do |dependency|
        entries[dependency].causes.map { |cause| cause.with_path(originals[key]) }
      end
      causes = deduplicate_causes(causes)

      SolveResult.new(
        key: originals[key],
        value: :undefined,
        status: SolveResult::BLOCKED,
        causes: causes,
        dependencies: dependencies.map { |dependency| originals[dependency] || dependency },
        upstream: failed_dependencies.map { |dependency| originals[dependency] }
      )
    end

    def success(key, value)
      SolveResult.new(key: key, value: value, status: SolveResult::SUCCESS)
    end

    def failure(key, exception, value: NO_VALUE)
      exception.assigned_to = key.to_s if exception.respond_to?(:assigned_to=)
      cause = SolveCause.new(key: key, exception: exception)
      value = direct_failure_value(key, exception) if value.equal?(NO_VALUE)

      SolveResult.new(
        key: key,
        value: value,
        status: SolveResult::FAILURE,
        causes: [cause],
        reason: exception
      )
    end

    def direct_failure_value(_key, exception)
      @block ? @block.call(exception) : :undefined
    end

    def deduplicate_causes(causes)
      seen = {}
      causes.each_with_object([]) do |cause, result|
        marker = [cause.key, cause.exception.class, cause.exception.message]
        next if seen[marker]

        seen[marker] = true
        result << cause
      end
    end

    def fact_value(ast)
      case ast
      when Array then ast.map { |value| fact_value(value) }
      when Hash then ast.transform_values { |value| fact_value(value) }
      else ast.value
      end
    end

    def expression_key?(normalized)
      originals.key?(normalized)
    end

    def normalized_name(name)
      calculator.standardize_case(name.to_s)
    end

    def expand_entries
      flat = expression_hash.each_with_object({}) do |(key, _value), result|
        result[key] = entries.fetch(normalized_name(key))
      end

      SolveReport.new(
        FlatHash.expand(flat),
        flat
      )
    end
  end
end
