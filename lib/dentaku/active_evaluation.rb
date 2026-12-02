require "dentaku/exceptions"
require "dentaku/flat_hash"

module Dentaku
  # Execution-driven evaluation for the non-strict batch entry point.
  #
  # Unlike the static dependency ordering used by `solve!`, this evaluator
  # follows the branches that are actually taken while the formulas run.
  # It records the identifiers read by each formula from that same evaluation,
  # so a guard is never executed once for planning and again for the result.
  module ActiveEvaluation
    class Frame
      attr_reader :name, :raw_name, :dependencies
      attr_accessor :error, :status

      def initialize(name, raw_name)
        @name = name
        @raw_name = raw_name
        @dependencies = []
        @status = :active
        @error = nil
      end
    end

    # A Hash that records every identifier fetched from it.  `Identifier#value`
    # goes through `fetch`, so this observes the actual data reads without
    # walking the AST again.
    class TrackingContext < Hash
      def initialize(tracker, values)
        super()
        @tracker = tracker
        values.each { |key, value| self[key] = value }
        self[AST::Node::ACTIVE_TRACKER_KEY] = tracker
      end

      def fetch(key, *args, &block)
        @tracker.record_identifier(key) unless reserved_key?(key)
        super
      end

      private

      def reserved_key?(key)
        key.is_a?(String) && key.start_with?("__")
      end
    end

    # The complete trailing result of a batch evaluation.
    class Report
      attr_reader :results, :errors, :dependencies, :missing, :cycles,
                  :ignored_cycles, :statuses, :conditions

      def initialize(results:, errors:, dependencies:, missing:, cycles:,
                     ignored_cycles:, statuses:, conditions:)
        @results = results
        @errors = errors
        @dependencies = dependencies
        @missing = missing
        @cycles = cycles
        @ignored_cycles = ignored_cycles
        @statuses = statuses
        @conditions = conditions
      end

      def active_dependencies(name = nil)
        return dependencies if name.nil?

        dependencies[name.to_s]
      end

      def actionable_cycles
        cycles - ignored_cycles
      end

      def to_h
        {
          results: results,
          errors: errors,
          dependencies: dependencies,
          missing: missing,
          cycles: cycles,
          ignored_cycles: ignored_cycles,
          statuses: statuses,
          conditions: conditions
        }
      end
    end

    # Hash returned by the non-strict `solve`.  The `:errors` entry is part of
    # the receipt.  The compatibility comparison keeps older callers that
    # compare against a payload-only hash working; an expected hash that names
    # `errors` is compared in full.
    class Solution < Hash
      attr_reader :receipt
      alias_method :report, :receipt

      def initialize(values, receipt)
        super()
        update(values)
        @receipt = receipt
      end

      def errors
        self[:errors]
      end

      def dependencies
        receipt.dependencies
      end

      def missing
        receipt.missing
      end

      def cycles
        receipt.cycles
      end

      def active_dependencies(name = nil)
        receipt.active_dependencies(name)
      end

      def ==(other)
        if other.is_a?(Hash) &&
           !other.key?(:errors) && !other.key?("errors")
          reject { |key, _| key == :errors || key == "errors" } == other
        else
          super
        end
      end
      alias_method :eql?, :==
    end

    class Evaluator
      attr_reader :report, :flat_results

      def initialize(expression_hash, calculator, ignore_cycles: false, &block)
        @calculator = calculator
        @ignore_cycles = ignore_cycles
        @block = block
        @memory = Hash[calculator.memory]
        @entries = build_entries(expression_hash)
        @callbacks = @entries.to_h { |name, _| [name, -> { resolve(name) }] }
        @context = TrackingContext.new(self, initial_context)
        @stack = []
        @frames = {}
        @statuses = {}
        @results = {}
        @failures = {}
        @errors = []
        @error_names = []
        @missing = []
        @cycles = []
        @ignored_cycles = []
        @conditions = {}
      end

      def evaluate
        @entries.each_key { |name| evaluate_root(name) }
        build_report
        @report
      end

      def record_identifier(key)
        return unless key.is_a?(String) || key.is_a?(Symbol)

        frame = @stack.last
        return unless frame

        name = key.to_s
        frame.dependencies << name unless frame.dependencies.include?(name)
      end

      def evaluating_condition(condition)
        frame = @stack.last
        before = frame ? frame.dependencies.dup : []

        begin
          yield
        rescue Dentaku::Error => ex
          if frame
            ex.condition ||= condition
            (ex.condition_owners ||= []) << frame.name
            dependencies = frame.dependencies - before
            ex.condition_dependencies ||= dependencies
          end
          raise
        end
      end

      private

      def build_entries(expression_hash)
        expression_hash.each_with_object({}) do |(raw_name, expression), entries|
          name = @calculator.standardize_case(raw_name.to_s)
          ast = expression.nil? ? nil : @calculator.ast(expression)
          entries[name] = {
            raw_name: raw_name,
            ast: ast
          }
        end
      end

      def initial_context
        values = {}
        @memory.each { |key, value| values[key] = value }
        @entries.each_key { |name| values[name] = @callbacks[name] }
        values["__evaluation_mode"] = :permissive
        values
      end

      def evaluate_root(name)
        resolve(name)
      rescue Dentaku::Error
        @results.fetch(name, :undefined)
      end

      def resolve(name)
        case @statuses[name]
        when :done
          return @results[name]
        when :failed
          raise @failures.fetch(name)
        when :active
          return @memory[name] if @memory.key?(name)

          raise cycle_error(name)
        end

        entry = @entries.fetch(name)
        frame = Frame.new(name, entry[:raw_name])
        @frames[name] = frame
        @statuses[name] = :active
        @stack.push(frame)

        begin
          value = evaluate_ast(entry[:ast], frame)
          @results[name] = value
          @statuses[name] = :done
          frame.status = :done
          value
        rescue Dentaku::Error => ex
          frame.error = ex
          frame.status = classify(ex, frame)
          @failures[name] = ex
          value, status, propagate = handle_failure(frame, ex)
          @results[name] = value
          if status == :stored
            @statuses[name] = :done
            frame.status = :stored
          elsif status == :ignored_cycle
            @statuses[name] = :failed
            frame.status = :ignored_cycle
          else
            @statuses[name] = :failed
          end
          if propagate
            raise
          else
            value
          end
        ensure
          @stack.pop
        end
      end

      def evaluate_ast(node, frame)
        case node
        when Hash
          node.transform_values { |child| evaluate_nested(child, frame) }
        when Array
          node.map { |child| evaluate_nested(child, frame) }
        when Dentaku::AST::Node
          node.value(@context)
        else
          node
        end
      end

      def evaluate_nested(node, frame)
        evaluate_ast(node, frame)
      rescue Dentaku::Error => ex
        handle_nested_failure(frame, ex)
      end

      def cycle_error(name)
        index = @stack.index { |frame| frame.name == name } || 0
        path = @stack[index..].map(&:name) + [name]
        error = CircularDependencyError.new(path)
        @cycles << path unless @cycles.include?(path)
        error
      end

      def handle_failure(frame, ex)
        ex.assigned_to = frame.raw_name.to_s
        collect_missing(ex)

        if ignored_cycle?(ex)
          @ignored_cycles << ex.cycle unless @ignored_cycles.include?(ex.cycle)
          record_condition(frame, ex)
          return [:undefined, :ignored_cycle, false]
        end

        record_condition(frame, ex)
        value = @block ? @block.call(ex) : :undefined

        if value == :undefined && @memory.key?(frame.name)
          return [@memory[frame.name], :stored, false]
        end

        record_error(frame)
        [value, :failed, true]
      end

      def handle_nested_failure(frame, ex)
        ex.assigned_to = frame.raw_name.to_s
        collect_missing(ex)

        if ignored_cycle?(ex)
          @ignored_cycles << ex.cycle unless @ignored_cycles.include?(ex.cycle)
          record_condition(frame, ex)
          return :undefined
        end

        record_condition(frame, ex)
        record_error(frame)
        @block ? @block.call(ex) : :undefined
      end

      def ignored_cycle?(ex)
        @ignore_cycles && ex.is_a?(CircularDependencyError)
      end

      def collect_missing(ex)
        return unless ex.is_a?(UnboundVariableError)

        ex.unbound_variables.each do |name|
          @missing << name.to_s unless @missing.include?(name.to_s)
        end
      end

      def record_condition(frame, ex)
        owners = Array(ex.condition_owners)
        return unless ex.condition && owners.include?(frame.name)

        @conditions[frame.raw_name.to_s] = {
          node: ex.condition.name,
          dependencies: Array(ex.condition_dependencies)
        }
      end

      def record_error(frame)
        name = frame.raw_name.to_s
        return if @error_names.include?(name)

        @error_names << name
        @errors << name
      end

      def classify(ex, frame)
        condition_owners = Array(ex.condition_owners)

        if ex.condition && condition_owners.include?(frame.name)
          :condition_unresolved
        elsif ex.is_a?(CircularDependencyError)
          :cycle
        elsif ex.is_a?(UnboundVariableError)
          :missing
        else
          :error
        end
      end

      def build_report
        @flat_results = @entries.each_with_object({}) do |(name, entry), results|
          results[entry[:raw_name]] = @results[name]
        end

        @report = Report.new(
          results: @flat_results,
          errors: @errors.sort,
          dependencies: dependencies_by_raw_name,
          missing: @missing.sort,
          cycles: @cycles,
          ignored_cycles: @ignored_cycles,
          statuses: statuses_by_raw_name,
          conditions: @conditions
        )
      end

      def dependencies_by_raw_name
        @entries.each_with_object({}) do |(name, entry), dependencies|
          frame = @frames[name]
          dependencies[entry[:raw_name].to_s] =
            frame ? frame.dependencies : []
        end
      end

      def statuses_by_raw_name
        @entries.each_with_object({}) do |(name, entry), statuses|
          frame = @frames[name]
          statuses[entry[:raw_name].to_s] = frame ? frame.status : :pending
        end
      end
    end
  end
end
