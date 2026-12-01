require 'dentaku/batch_result'
require 'dentaku/dependency_resolver'
require 'dentaku/exceptions'
require 'dentaku/flat_hash'
require 'dentaku/parser'
require 'dentaku/tokenizer'

module Dentaku
  class BulkExpressionSolver
    NO_OVERRIDE = Object.new.freeze
    OVERRIDE_OPTION_KEYS = %i[overrides manual manual_overrides manual_values override].freeze
    META_OPTION_KEYS = %i[
      reason manual_reason removal_reason note source sources reasons
      with_reasons detailed with_status report
    ].freeze

    class StrictEvaluator
      def initialize(calculator)
        @calculator = calculator
      end

      def evaluate(*args, &block)
        @calculator.evaluate!(*args, &block)
      end
    end

    class PermissiveEvaluator
      def initialize(calculator, block)
        @calculator = calculator
        @block = block || ->(*) { :undefined }
      end

      def evaluate(*args, &block)
        handler = block || ->(_expr, ex) { @block.call(ex) }
        @calculator.evaluate(*args, &handler)
      end
    end

    attr_reader :override_history, :last_report

    def initialize(expressions, calculator, overrides = nil, **options)
      @expression_hash = FlatHash.from_hash(expressions)
      @calculator = calculator
      @overrides = {}
      @removed_overrides = {}
      @override_history = []
      @detail_entries = {}
      @detail_asts = {}
      @detail_identifiers = {}
      @detail_keys = {}
      @original_keys = {}
      @original_expressions = {}
      @dirty = nil
      @detail_started = false
      @last_report = nil
      @error_block = nil
      @memory_snapshot = nil

      expression_hash.each do |key, expression|
        normalized = normalized_name(key)
        @detail_keys[normalized] = true
        @original_keys[normalized] = key
        @original_expressions[normalized] = expression
      end

      apply_override_options(overrides, options)
    end

    def solve!(overrides = nil, **options)
      if !overrides.nil? || override_options_present?(options) || bare_override_options?(options)
        apply_override_options(overrides, options, replace: true)
      end

      if detailed?
        @error_block = nil
        report = detailed_solve
        failed = report.flat.each_value.find(&:failure?)
        raise failed.exception if failed && failed.exception

        FlatHash.expand(report.flat.transform_values(&:value))
      else
        @evaluator = StrictEvaluator.new(calculator)
        solve(&raise_exception_handler)
      end
    end

    def solve(overrides = nil, **options, &block)
      if !overrides.nil? || override_options_present?(options) || bare_override_options?(options)
        apply_override_options(overrides, options, replace: true)
      end

      if detailed? || reason_option?(options)
        @error_block = block
        report = detailed_solve(&block)
        return report if reason_option?(options)

        FlatHash.expand(report.flat.transform_values(&:value))
      else
        @evaluator ||= PermissiveEvaluator.new(calculator, block)
        error_handler = block || return_undefined_handler
        results = load_results(&error_handler)

        FlatHash.expand(
          expression_hash.each_with_object({}) do |(k, v), r|
            default = v.nil? ? v : :undefined
            r[k] = results.fetch(k.to_s, default)
          end
        )
      end
    end

    def solve_with_reasons(overrides = nil, **options, &block)
      if !overrides.nil? || override_options_present?(options) || bare_override_options?(options)
        apply_override_options(overrides, options, replace: true)
      end
      @error_block = block
      detailed_solve(&block)
    end
    alias solve_with_status solve_with_reasons
    alias solve_with_statuses solve_with_reasons
    alias solve_with_details solve_with_reasons
    alias solve_detailed solve_with_reasons
    alias solve_report solve_with_reasons
    alias solve_with_result_reasons solve_with_reasons
    alias solve_with_sources solve_with_reasons
    alias solve_with_provenance solve_with_reasons
    alias solve_audited solve_with_reasons
    alias solve_with_manual_overrides solve_with_reasons
    alias solve_with_manual solve_with_reasons
    alias solve_with_reason solve_with_reasons
    alias solve_verbose solve_with_reasons
    alias reasoned_solve solve_with_reasons

    def solve_with_overrides(overrides = nil, **options, &block)
      solve(overrides, **options, &block)
    end

    def override(key_or_hash = nil, value = NO_OVERRIDE, reason = nil, **options)
      if key_or_hash.nil? && options.any?
        keywords = options.dup
        key_or_hash = keywords.reject { |key, _| meta_option?(key) }
        options = keywords.select { |key, _| meta_option?(key) }
        reason ||= options[:reason] || options[:manual_reason] || options[:note]
      end
      options = { reason: reason }.merge(options) if reason

      if key_or_hash.nil?
        nil
      elsif key_or_hash.is_a?(Hash) && value.equal?(NO_OVERRIDE)
        key_or_hash.each do |key, item|
          store_override(key, item, **options)
        end
      else
        store_override(key_or_hash, value.equal?(NO_OVERRIDE) ? nil : value, **options)
      end

      self
    end
    alias set_override override
    alias set_manual override
    alias set_manual_value override
    alias manual_override override
    alias override_manual override
    alias assign_override override
    alias override_value override
    alias set_manual_override override
    alias assign_manual override
    alias manual override
    alias apply_override override

    def with_override(key_or_hash = nil, value = NO_OVERRIDE, reason = nil, **options)
      override(key_or_hash, value, reason, **options)
    end

    def clear_override(key = nil, reason = nil, **options)
      options = { reason: reason }.merge(options) if reason
      keys = key.nil? ? @overrides.keys : Array(key).map { |item| normalized_name(item) }

      keys.each do |normalized|
        override = @overrides.delete(normalized)
        next unless override

        record = {
          action: :removed,
          key: @original_keys[normalized] || key_name(normalized),
          normalized_key: normalized,
          previous_value: override[:value],
          previous_reason: override[:reason],
          reason: options[:reason] || options[:removal_reason] || options[:note],
          note: options[:note] || options[:reason] || options[:removal_reason],
          at: timestamp
        }
        @override_history << record
        @removed_overrides[normalized] = record
        mark_dirty_from(normalized)
      end

      self
    end
    alias remove_override clear_override
    alias undo_override clear_override
    alias revert_override clear_override
    alias unset_override clear_override
    alias clear_manual clear_override
    alias remove_manual clear_override
    alias undo_manual clear_override
    alias remove_override_from clear_override
    alias revert clear_override
    alias undo clear_override

    def clear_overrides(**options)
      clear_override(nil, **options)
    end

    def overrides
      @overrides.each_with_object({}) do |(normalized, override), result|
        result[@original_keys[normalized] || key_name(normalized)] = override[:value]
      end
    end

    def override_details
      @overrides.each_with_object({}) do |(normalized, override), result|
        result[@original_keys[normalized] || key_name(normalized)] = override.dup
      end
    end
    alias overlay override_details
    alias manual_overrides overrides

    def formulas
      @original_expressions.each_with_object({}) do |(normalized, expression), result|
        result[@original_keys[normalized]] = expression
      end
    end
    alias original_formulas formulas

    def formula_for(key)
      @original_expressions[normalized_name(key)]
    end
    alias expression_for formula_for
    alias formula formula_for
    alias original_expression formula_for
    alias original_expression_for formula_for

    def observed_dependencies
      return {} unless @last_report

      @last_report.flat.each_with_object({}) do |(key, entry), result|
        result[key] = entry.dependencies
      end
    end
    alias dependency_observations observed_dependencies
    alias dependency_trace observed_dependencies

    def report
      @last_report
    end
    alias result report

    def without_overrides
      self.class.new(@expression_hash, calculator)
    end
    alias unoverridden without_overrides
    alias fork_without_overrides without_overrides

    def fork(overrides = nil, **options)
      self.class.new(@expression_hash, calculator, overrides, **options)
    end

    def dependencies
      Hash[expression_deps].tap do |d|
        d.values.each do |deps|
          unresolved = deps.reject { |ud| d.has_key?(ud) }
          unresolved.each { |u| add_dependencies(d, u) }
        end
      end
    end

    private

    def self.dependency_cache
      @dep_cache ||= {}
    end

    attr_reader :expression_hash, :calculator, :evaluator

    def detailed?
      @detail_started || !@overrides.empty? || !@override_history.empty?
    end

    def reason_option?(options)
      options[:reasons] == true || options[:with_reasons] == true ||
        options[:detailed] == true || options[:with_status] == true ||
        options[:report] == true
    end

    def return_undefined_handler
      ->(*) { :undefined }
    end

    def raise_exception_handler
      ->(ex) { raise ex }
    end

    def expression_with_exception_handler(var_name, &block)
      ->(_expr, ex) {
        ex.assigned_to = var_name
        block.call(ex)
      }
    end

    def load_results(&block)
      facts, _formulas = expressions.transform_keys { |k| normalized_name(k) }
                                    .transform_values { |v| calculator.ast(v) }
                                    .partition { |_, v| calculator.dependencies(v, nil).empty? }

      evaluated_facts = facts.to_h.each_with_object({}) do |(var_name, ast), h|
        with_rescues(var_name, h, block) do
          h[var_name] = fact_value(ast)
        end
      end

      context = calculator.memory.merge(evaluated_facts)

      variables_in_resolve_order.each_with_object({}) do |var_name, results|
        next if expressions[var_name].nil?

        with_rescues(var_name, results, block) do
          results[var_name] = evaluated_facts[normalized_name(var_name)] || evaluator.evaluate(
            expressions[var_name],
            context.merge(results),
            &expression_with_exception_handler(var_name, &block)
          ).tap { |res|
            res.assigned_to = var_name if res.respond_to?(:assigned_to=)
            res
          }
        end
      end

    rescue TSort::Cyclic => ex
      block.call(ex)
      {}
    end

    # facts can be arrays and hashes nested to any depth, e.g. [{ a: 1 }]
    def fact_value(ast)
      case ast
      when Array then ast.map { |a| fact_value(a) }
      when Hash then ast.transform_values { |a| fact_value(a) }
      else ast.value
      end
    end

    def with_rescues(var_name, results, block)
      yield
    rescue Dentaku::UnboundVariableError, Dentaku::ZeroDivisionError, Dentaku::ArgumentError => ex
      ex.assigned_to = var_name
      results[var_name] = block.call(ex)
    ensure
      stored_name = normalized_name(var_name)
      if results[var_name] == :undefined && calculator.memory.has_key?(stored_name)
        results[var_name] = calculator.memory[stored_name]
      end
    end

    # names are normalized the same way the calculator stores them, so that
    # facts and memory lookups line up with the identifiers the parser emits
    def normalized_name(variable_name)
      calculator.standardize_case(variable_name.to_s)
    end

    def key_name(normalized)
      normalized.to_sym
    end

    def expressions
      @expressions ||= Hash[expression_hash.map { |k, v| [k.to_s, v] }]
    end

    def expression_deps
      expressions.map do |var, expr|
        [var, calculator.dependencies(expr)]
      end
    end

    def add_dependencies(current_dependencies, variable)
      node = calculator.memory[variable]
      if node.respond_to?(:dependencies)
        current_dependencies[variable] = node.dependencies
        node.dependencies.each { |d| add_dependencies(current_dependencies, d) }
      end
    end

    # Stored memory can satisfy a formula's reference to another key being
    # solved, which hides that edge from `dependencies`. Order those keys first
    # anyway so the formula sees the solved value rather than the stored one,
    # unless the edge would close a cycle -- then the stored value is what
    # breaks it, as for self-referential formulas.
    def resolve_order_graph
      graph = dependencies
      keys = expressions.keys.map { |k| normalized_name(k) }

      hidden = expressions.to_h do |var, expr|
        own = normalized_name(var)
        visible = graph.fetch(var, []).map { |d| normalized_name(d) }
        all = Array(calculator.dependencies(expr, nil)).map { |d| normalized_name(d) }
        [var, (all & keys) - visible - [own]]
      end
      return graph if hidden.values.all?(&:empty?)

      with_hidden = graph.merge(hidden) { |_, deps, extra| deps + extra }
      cycle_of = {}
      DependencyResolver.cycles(with_hidden, calculator.case_sensitive).each_with_index do |cycle, i|
        cycle.each { |name| cycle_of[name] = i }
      end

      graph.merge(hidden) do |var, deps, extra|
        cycle = cycle_of[normalized_name(var)]
        deps + extra.reject { |e| cycle && cycle_of[e] == cycle }
      end
    end

    def variables_in_resolve_order
      @ordered_deps ||= begin
        dependency_graph = resolve_order_graph
        cache_key = [!!calculator.case_sensitive, dependency_graph]
        self.class.dependency_cache.fetch(cache_key) {
          DependencyResolver.find_resolve_order(dependency_graph, calculator.case_sensitive).tap do |d|
            self.class.dependency_cache[cache_key] = d if calculator.cache_dependency_order?
          end
        }
      end
    end

    def override_options_present?(options)
      OVERRIDE_OPTION_KEYS.any? do |key|
        options.key?(key) || options.key?(key.to_s)
      end
    end

    def bare_override_options?(options)
      options.any? { |key, _| !meta_option?(key) }
    end

    def apply_override_options(overrides, options, replace: false)
      defaults = extract_override_hash(options)
      positional = extract_override_hash(overrides)
      configured = defaults.merge(positional)
      clear_override if replace

      reason_map = options[:reasons].is_a?(Hash) ? options[:reasons] : {}
      source_map = options[:sources].is_a?(Hash) ? options[:sources] : {}

      configured.each do |key, value|
        normalized = normalized_name(key)
        reason = reason_map[key] || reason_map[key.to_s] || reason_map[normalized] ||
                 options[:reason] || options[:manual_reason] || options[:note]
        source = source_map[key] || source_map[key.to_s] || source_map[normalized] ||
                 options[:source] || :manual
        store_override(key, value, reason: reason, source: source)
      end
    end

    def extract_override_hash(source)
      return {} if source.nil?
      return source unless source.is_a?(Hash)

      OVERRIDE_OPTION_KEYS.each do |key|
        return source[key] if source.key?(key)
        string_key = key.to_s
        return source[string_key] if source.key?(string_key)
      end

      source.reject { |key, _| meta_option?(key) }
    end

    def meta_option?(key)
      key.respond_to?(:to_sym) && META_OPTION_KEYS.include?(key.to_sym)
    end

    def store_override(key, value, reason: nil, source: :manual, **options)
      normalized = normalized_name(key)
      details = override_details_for(value, reason: reason, source: source)
      if @detail_keys[normalized] || expressions.key?(key.to_s)
        @original_keys[normalized] ||= key
        @original_expressions[normalized] ||= expressions[key.to_s]
      end

      @overrides[normalized] = details
      @removed_overrides.delete(normalized)
      @override_history << {
        action: :set,
        key: key,
        normalized_key: normalized,
        value: details[:value],
        reason: details[:reason],
        source: details[:source],
        at: timestamp
      }
      mark_dirty_from(normalized)
    end

    def override_details_for(value, reason:, source:)
      if value.is_a?(Hash) && (value.key?(:value) || value.key?('value')) &&
         (value.key?(:reason) || value.key?('reason') ||
          value.key?(:source) || value.key?('source'))
        {
          value: value.key?(:value) ? value[:value] : value['value'],
          reason: (value.key?(:reason) ? value[:reason] : value['reason']) || reason,
          source: (value.key?(:source) ? value[:source] : value['source']) || source
        }
      else
        { value: value, reason: reason, source: source }
      end
    end

    def timestamp
      Process.clock_gettime(Process::CLOCK_MONOTONIC)
    end

    def detailed_solve(&block)
      prepare_detailed_state
      @error_block = block || @error_block
      @evaluator ||= PermissiveEvaluator.new(calculator, @error_block)

      if @detail_started
        detect_memory_changes
      else
        @detail_entries = {}
        @dirty = all_detail_keys
        @detail_started = true
      end

      evaluate_detail_entries
      report = build_report
      @dirty = {}
      report
    rescue TSort::Cyclic => ex
      mark_cycle_failure(ex)
      report = build_report
      @dirty = {}
      report
    ensure
      @memory_snapshot = Hash[calculator.memory]
    end

    def prepare_detailed_state
      return if @detail_prepared

      expression_hash.each do |key, expression|
        normalized = normalized_name(key)
        @detail_keys[normalized] = true
        @original_keys[normalized] = key
        @original_expressions[normalized] = expression
        @detail_identifiers[normalized] = static_identifiers(expression)
        @detail_asts[normalized] = expression.nil? ? nil : calculator.ast(expression)
      end

      if expression_hash.empty?
        @detail_order = []
      else
        begin
          @detail_order = variables_in_resolve_order.map { |key| normalized_name(key) }.uniq
        rescue TSort::Cyclic => ex
          @detail_order = @detail_keys.keys
          @cycle_exception = ex
        end
        @detail_order.concat(@detail_keys.keys.reject { |key| @detail_order.include?(key) })
      end

      @detail_prepared = true
    end

    def static_identifiers(expression)
      return [] if expression.nil?

      Array(calculator.identifiers(expression)).map { |identifier| normalized_name(identifier) }.uniq
    rescue Dentaku::Error
      []
    end

    def all_detail_keys
      @detail_keys.each_with_object({}) { |(key, _), result| result[key] = true }
    end

    def detect_memory_changes
      return unless @memory_snapshot

      current = Hash[calculator.memory]
      (current.keys | @memory_snapshot.keys).each do |key|
        next if current.key?(key) && @memory_snapshot.key?(key) &&
                current[key] == @memory_snapshot[key]

        mark_dirty_from(normalized_name(key))
      end
    end

    def mark_dirty_from(normalized)
      return unless @detail_started

      @dirty ||= {}
      affected = { normalized => true }
      queue = [normalized]

      until queue.empty?
        changed = queue.shift
        @detail_identifiers.each do |key, identifiers|
          next unless identifiers.include?(changed)
          next if affected[key]

          affected[key] = true
          queue << key
        end

        @detail_entries.each do |key, entry|
          observed = entry.dependencies.map { |dependency| normalized_name(dependency) }
          next unless observed.include?(changed)
          next if affected[key]

          affected[key] = true
          queue << key
        end
      end

      affected.each_key do |key|
        @dirty[key] = true if @detail_keys[key]
      end
    end

    def evaluate_detail_entries
      dirty = @dirty || all_detail_keys

      @detail_order.each do |normalized|
        next unless dirty[normalized] || !@detail_entries.key?(normalized)

        evaluate_detail_node(normalized)
      end

      @detail_keys.each_key do |normalized|
        next if @detail_entries.key?(normalized)

        evaluate_detail_node(normalized)
      end
    end

    def evaluate_detail_node(normalized)
      original = @original_keys[normalized] || key_name(normalized)
      expression = @original_expressions[normalized]
      identifiers = @detail_identifiers.fetch(normalized, [])
      removal = @removed_overrides[normalized]
      @detail_entries.delete(normalized)

      if @overrides.key?(normalized)
        override = @overrides[normalized]
        @detail_entries[normalized] = SolveResult.new(
          key: original,
          value: override[:value],
          status: SolveResult::SUCCESS,
          source: SolveResult::MANUAL,
          formula: expression,
          identifiers: identifiers,
          reason: override[:reason] || :manual,
          manual: true
        )
        return
      end

      if expression.nil?
        @detail_entries[normalized] = with_removal(
          SolveResult.new(
            key: original,
            value: nil,
            status: SolveResult::SUCCESS,
            formula: expression,
            identifiers: identifiers,
            reason: :formula
          ),
          removal
        )
        return
      end

      observed = []
      context = evaluation_context
      context[AST::Node::OBSERVED_DEPENDENCIES_KEY] = observed
      exception = nil

      value = evaluator.evaluate(@detail_asts[normalized] || expression, context) do |_expr, ex|
        exception = ex
        ex.assigned_to = original.to_s if ex.respond_to?(:assigned_to=)
        direct_failure_value(ex)
      end

      if exception.is_a?(Dentaku::UnboundVariableError)
        observed.concat(Array(exception.unbound_variables))
      end
      observed_dependencies = observed.map { |dependency| dependency_key(dependency) }.uniq

      if exception
        failed = failed_upstream(exception, observed)
        if failed.any?
          result = blocked_result(
            original,
            expression,
            identifiers,
            observed_dependencies,
            failed
          )
        else
          exception.assigned_to = original.to_s if exception.respond_to?(:assigned_to=)
          result = SolveResult.new(
            key: original,
            value: value,
            status: SolveResult::FAILURE,
            formula: expression,
            identifiers: identifiers,
            dependencies: observed_dependencies,
            causes: [SolveCause.new(key: original, exception: exception)],
            reason: exception
          )
        end
      else
        result = SolveResult.new(
          key: original,
          value: value,
          status: SolveResult::SUCCESS,
          formula: expression,
          identifiers: identifiers,
          dependencies: observed_dependencies,
          reason: :formula
        )
      end

      @detail_entries[normalized] = with_removal(result, removal)
    end

    def direct_failure_value(exception)
      @error_block ? @error_block.call(exception) : :undefined
    end

    def failed_upstream(exception, observed)
      candidates = observed.map { |identifier| normalized_name(identifier) }
      if exception.is_a?(Dentaku::UnboundVariableError)
        candidates.concat(Array(exception.unbound_variables).map { |item| normalized_name(item) })
      end

      candidates.uniq.select do |candidate|
        entry = @detail_entries[candidate]
        entry && !entry.success?
      end
    end

    def blocked_result(original, expression, identifiers, observed_dependencies, failed)
      causes = failed.flat_map do |dependency|
        @detail_entries[dependency].causes.map { |cause| cause.with_path(original) }
      end
      causes = causes.uniq { |cause| [cause.key, cause.exception.class, cause.exception.message] }
      upstream = failed.map { |dependency| @original_keys[dependency] || key_name(dependency) }
      reason = causes.map(&:exception).uniq
      reason = reason.first if reason.one?

      SolveResult.new(
        key: original,
        value: :undefined,
        status: SolveResult::BLOCKED,
        formula: expression,
        identifiers: identifiers,
        dependencies: observed_dependencies,
        causes: causes,
        upstream: upstream,
        reason: reason
      )
    end

    def with_removal(result, removal)
      return result unless removal

      result.class.new(
        key: result.key,
        value: result.value,
        status: result.status,
        source: result.source,
        formula: result.formula,
        causes: result.causes,
        dependencies: result.dependencies,
        identifiers: result.identifiers,
        cycle: result.cycle,
        reason: result.reason,
        upstream: result[:upstream],
        manual: result.manual?,
        override_removed: true,
        previous_override: removal,
        removal_reason: removal[:reason]
      )
    end

    def dependency_key(identifier)
      normalized = normalized_name(identifier)
      @original_keys[normalized] || identifier
    end

    def evaluation_context
      context = {}

      calculator.memory.each do |key, value|
        normalized = normalized_name(key)
        entry = @detail_entries[normalized]
        next if @detail_keys[normalized] && entry && !entry.success?

        context[normalized] = value
      end

      @detail_entries.each do |normalized, entry|
        next unless entry.success?

        context[normalized] = entry.value
      end

      context
    end

    def build_report
      prepare_detailed_state
      flat = @original_keys.each_with_object({}) do |(normalized, key), result|
        result[key] = @detail_entries[normalized] || missing_entry(normalized, key)
      end

      @last_report = SolveReport.new(
        FlatHash.expand(flat),
        flat,
        overrides: override_details,
        override_history: @override_history.dup
      )
    end

    def missing_entry(normalized, key)
      SolveResult.new(
        key: key,
        value: :undefined,
        status: SolveResult::FAILURE,
        formula: @original_expressions[normalized],
        identifiers: @detail_identifiers.fetch(normalized, []),
        reason: @cycle_exception
      )
    end

    def mark_cycle_failure(exception)
      @detail_keys.each_key do |normalized|
        next if @detail_entries.key?(normalized)

        key = @original_keys[normalized] || key_name(normalized)
        @detail_entries[normalized] = SolveResult.new(
          key: key,
          value: direct_failure_value(exception),
          status: SolveResult::FAILURE,
          formula: @original_expressions[normalized],
          identifiers: @detail_identifiers.fetch(normalized, []),
          causes: [SolveCause.new(key: key, exception: exception)],
          reason: exception
        )
      end
    end
  end

  BatchExpressionSolver = BulkExpressionSolver unless const_defined?(:BatchExpressionSolver, false)
end
