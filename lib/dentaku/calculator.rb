require 'dentaku/bulk_expression_solver'
require 'dentaku/dependency_resolver'
require 'dentaku/exceptions'
require 'dentaku/flat_hash'
require 'dentaku/parser'
require 'dentaku/string_casing'
require 'dentaku/token'
require 'dentaku/humanize_visitor'

module Dentaku
  class Calculator
    include StringCasing
    attr_reader :result, :memory, :tokenizer, :case_sensitive,
                :nested_data_support, :ast_cache, :raw_date_literals

    def initialize(case_sensitive: false, aliases: nil, nested_data_support: true,
                   raw_date_literals: true, ast_cache: {},
                   cache_ast: nil, cache_dependency_order: nil,
                   rule_version: nil)
      clear
      @tokenizer = Tokenizer.new
      @case_sensitive = case_sensitive
      @aliases = aliases
      @nested_data_support = nested_data_support
      @raw_date_literals = raw_date_literals
      @ast_cache = ast_cache
      @cache_ast = cache_ast
      @cache_dependency_order = cache_dependency_order
      @disable_ast_cache = false
      @rule_version = rule_version
      @function_registry = Dentaku::AST::FunctionRegistry.new
      @function_registry.rule_version = rule_version
    end

    # explicitly configured aliases win; otherwise the module-level default is
    # resolved lazily so it can be set after this calculator was created
    def aliases
      @aliases || Dentaku.aliases
    end

    def self.add_function(name, type, body, callback = nil, volatile: false)
      Dentaku::AST::FunctionRegistry.default.register(name, type, body, callback, volatile: volatile)
    end

    def self.add_functions(functions)
      functions.each { |(name, type, body, callback, volatile)| add_function(name, type, body, callback, volatile: !!volatile) }
    end

    def add_function(name, type, body, callback = nil, volatile: false)
      @function_registry.register(name, type, body, callback, volatile: volatile)
      self
    end

    # Register a specific rule version for a named function. Existing
    # bindings for the name are kept, so formulas saved under an older rule
    # can still be replayed. Returns self so calls stay chainable.
    def add_function_version(name, type, body, callback = nil, volatile: false, version:)
      @function_registry.register_version(
        name, type, body, callback, volatile: volatile, version: version
      )
      self
    end

    # Publish a new rule version of a function and return a receipt. The
    # receipt distinguishes the previous binding from the new one and lists
    # every cached formula that references the function. ASTs bound to the
    # old binding are snapshotted before the swap; if a new formula cannot be
    # parsed under the new rule, the whole update rolls back and the old
    # snapshots survive.
    def update_function(name, type, body, callback = nil, volatile: false, version: nil)
      key = standardize_function_name(name)
      previous_version = @function_registry.current_version(key)
      version = @function_registry.normalize_version(version) ||
                next_function_version(key)

      affected = affected_expressions(key)
      snapshots = freeze_affected_asts(affected, previous_version)

      begin
        @function_registry.register_version(
          key, type, body, callback, volatile: volatile, version: version
        )
        affected.each do |expression|
          node = parse_ast(expression, version)
          store_cache_entry(expression, node, version)
        end
      rescue StandardError
        rollback_function_update(key, version, affected, snapshots)
        raise
      end

      AST::FunctionUpdate.new(key, previous_version, version, affected)
    end

    def add_functions(functions)
      functions.each { |(name, type, body, callback, volatile)| add_function(name, type, body, callback, volatile: !!volatile) }
      self
    end

    # rule boundary applied to formulas parsed without an explicit version
    def rule_version
      @rule_version
    end

    def rule_version=(version)
      @rule_version = version
      @function_registry.rule_version = version
    end

    # Evaluate a formula against the rule version that was current when it was
    # saved. New inputs still flow through the expression, but every function
    # call inside it resolves to the binding pinned by that rule.
    def replay(expression, data = {}, rule_version:, &block)
      evaluate_version(expression, data, rule_version, :permissive, &block)
    end

    def replay!(expression, data = {}, rule_version:, &block)
      evaluate_version(expression, data, rule_version, :strict, &block)
    end

    # versions still available for a function name, newest last
    def function_versions(name)
      @function_registry.versions_for(name)
    end

    def function_version(name)
      @function_registry.current_version(name)
    end

    def disable_cache
      @disable_ast_cache = true
      yield(self) if block_given?
    ensure
      @disable_ast_cache = false
    end

    def evaluate(expression, data = {}, &block)
      context = evaluation_context(data, :permissive)
      return evaluate_array(expression, context, &block) if expression.is_a?(Array)
      return expression.transform_values { |e| evaluate(e, context, &block) } if expression.is_a?(Hash)

      evaluate!(expression, context)
    rescue Dentaku::Error => ex
      block.call(expression, ex) if block_given?
    end

    private def evaluate_array(expression, data = {}, &block)
      expression.map { |e| evaluate(e, data, &block) }
    end

    def evaluate!(expression, data = {}, &block)
      context = evaluation_context(data, :strict)
      return evaluate_array!(expression, context, &block) if expression.is_a? Array
      return expression.transform_values { |e| evaluate!(e, context, &block) } if expression.is_a? Hash

      store(context) do
        node = ast(expression)
        unbound = node.dependencies(memory)

        unless unbound.empty?
          raise UnboundVariableError.new(unbound),
                "no value provided for variables: #{unbound.uniq.join(', ')}"
        end

        node.value(memory)
      end
    end

    private def evaluate_array!(expression, data = {}, &block)
      expression.map { |e| evaluate!(e, data, &block) }
    end

    def solve!(expression_hash)
      BulkExpressionSolver.new(expression_hash, self).solve!
    end

    def solve(expression_hash, &block)
      BulkExpressionSolver.new(expression_hash, self).solve(&block)
    end

    def dependencies(expression, context = {})
      # dup inside the block: `store` now restores in place, so the caller
      # needs its own copy of the merged context rather than the live memory
      test_context = context.nil? ? {} : store(context) { memory.dup }

      case expression
      when Dentaku::AST::Node
        expression.dependencies(test_context)
      when Array
        expression.flat_map { |e| dependencies(e, context) }
      when Hash
        expression.values.flat_map { |e| dependencies(e, context) }
      else
        ast(expression).dependencies(test_context)
      end
    end

    # every identifier the expression could reference, regardless of
    # branching: purely syntactic, ignores stored memory, and never
    # evaluates guards or functions
    def identifiers(expression)
      case expression
      when Dentaku::AST::Node
        expression.dependencies(AST::Node::STATIC_CONTEXT).uniq
      when Array
        expression.flat_map { |e| identifiers(e) }.uniq
      when Hash
        expression.values.flat_map { |e| identifiers(e) }.uniq
      else
        ast(expression).dependencies(AST::Node::STATIC_CONTEXT).uniq
      end
    end

    def humanize(expression, data = {})
      HumanizeVisitor.new(ast(expression), data).to_s
    end

    def ast(expression)
      return expression if expression.is_a?(AST::Node)
      return expression.map { |e| ast(e) } if expression.is_a? Array
      return expression.transform_values { |e| ast(e) } if expression.is_a? Hash

      ast_for(expression, effective_rule_version)
    end

    def load_cache(ast_cache)
      @ast_cache = ast_cache
    end

    private def standardize_function_name(name)
      name.to_s.downcase
    end

    private def effective_rule_version
      @function_registry.normalize_version(@rule_version)
    end

    private def next_function_version(name)
      versions = @function_registry.versions_for(name)
      versions.empty? ? 1 : versions.last + 1
    end

    # cache entries are either a plain node (legacy/current bindings) or a
    # version => node map once a function has been re-versioned
    private def cache_entry(expression, version = effective_rule_version)
      return nil unless @ast_cache.is_a?(Hash) && @ast_cache.key?(expression)

      entry = @ast_cache[expression]
      return entry unless entry.is_a?(Hash)
      return nil if entry.empty?

      return entry[version] if version && entry.key?(version)

      # unpinned lookups must never resolve to a frozen historical snapshot:
      # they always re-parse against the live registry, and an older pinned
      # rule with no matching snapshot has nothing to reuse either
      nil
    end

    private def store_cache_entry(expression, node, version)
      return unless cache_ast?

      previous = @ast_cache[expression]
      if previous.is_a?(Hash)
        if version.nil?
          # current parse: replace the current binding while keeping snapshots
          current_key = current_cache_key(expression, node, previous)
          previous[current_key] = node
        else
          previous[version] = node
        end
      elsif previous.nil?
        @ast_cache[expression] = version.nil? ? node : { version => node }
      else
        @ast_cache[expression] = { pinned_version(expression, previous) => previous, version => node }
      end
    end

    # the live binding an unpinned parse resolved to, keyed by the rule
    # version of the newest function the formula calls
    private def current_cache_key(expression, node, previous)
      key = function_versions_in(node)
              .map { |name| @function_registry.current_version(name) }
              .compact.max
      key || previous.keys.max
    end

    private def pinned_version(expression, node)
      function_versions_in(node).map { |name| @function_registry.current_version(name) }.compact.min
    end

    private def function_versions_in(node)
      AST::FunctionUsageVisitor.function_names(node)
    end

    private def ast_for(expression, version)
      cached = cache_entry(expression, version)
      return cached unless cached.nil?

      parse_ast(expression, version).tap do |node|
        store_cache_entry(expression, node, version)
      end
    end

    private def parse_ast(expression, version)
      registry = versioned_registry(version)
      options = {
        aliases: aliases,
        case_sensitive: case_sensitive,
        function_registry: registry,
        raw_date_literals: raw_date_literals
      }

      tokens = tokenizer.tokenize(expression, options)
      Parser.new(tokens, options).parse
    end

    # a registry view pinned to one rule boundary, without mutating the
    # calculator's own registry
    private def versioned_registry(version)
      return @function_registry if version.nil? && effective_rule_version.nil?

      @function_registry.dup.tap { |registry| registry.rule_version = version }
    end

    private def evaluate_version(expression, data, version, mode, &block)
      previous_version = @rule_version
      @rule_version = version
      @function_registry.rule_version = version
      context = evaluation_context(data, mode)
      store(context) do
        node = ast_for(expression, version)
        unbound = node.dependencies(memory)
        unless unbound.empty?
          raise UnboundVariableError.new(unbound),
                "no value provided for variables: #{unbound.uniq.join(', ')}"
        end

        node.value(memory)
      end
    rescue Dentaku::Error => ex
      block.call(expression, ex) if block_given?
    ensure
      @rule_version = previous_version
      @function_registry.rule_version = previous_version
    end

    private def affected_expressions(name)
      return [] unless @ast_cache.is_a?(Hash)

      @ast_cache.keys.select do |expression|
        node = cached_node(expression)
        node && function_versions_in(node).include?(name)
      end
    end

    private def cached_node(expression)
      entry = @ast_cache[expression]
      entry.is_a?(Hash) ? entry.values.last : entry
    end

    # move current bindings of affected formulas into version-keyed snapshots
    # so the new rule cannot evict the binding a saved trial depends on
    private def freeze_affected_asts(expressions, version)
      expressions.each_with_object({}) do |expression, snapshots|
        node = cached_node(expression)
        next unless node

        snapshots[expression] = @ast_cache[expression]
        entry = @ast_cache[expression]
        unless entry.is_a?(Hash)
          # first re-version: freeze the current binding under the rule that
          # produced it; later re-versions keep accumulating snapshots
          @ast_cache[expression] = { version => node }
        end
      end
    end

    private def rollback_function_update(name, version, expressions, snapshots)
      @function_registry.unregister_version(name, version)
      expressions.each do |expression|
        if snapshots.key?(expression)
          @ast_cache[expression] = snapshots[expression]
        else
          @ast_cache.delete(expression)
        end
      end
    end

    def clear_cache(pattern = :all)
      case pattern
      when :all
        @ast_cache = {}
      when String
        @ast_cache.delete(pattern)
      when Regexp
        @ast_cache.delete_if { |k, _| k =~ pattern }
      else
        raise ::ArgumentError
      end
    end

    def evaluation_context(data, evaluation_mode)
      data.key?(:__evaluation_mode) ? data : data.merge(__evaluation_mode: evaluation_mode)
    end

    def store(key_or_hash, value = nil)
      pairs = pairs_to_store(key_or_hash, value)

      unless block_given?
        pairs.each { |key, val| memory[key] = val }
        return self
      end

      # `evaluate!` routes every call through here, so snapshotting the whole
      # memory hash makes each evaluation scale with the number of stored
      # variables (#336). Undoing just the keys this call touched is O(pairs)
      # instead of O(memory) -- but it is only equivalent while nothing else
      # writes into memory during the block. The identifier cache does exactly
      # that, so when it is enabled we still need the wholesale snapshot to
      # keep cached values scoped to a single evaluation.
      if Dentaku.cache_identifier?
        restore = Hash[memory]
        pairs.each { |key, val| memory[key] = val }

        begin
          yield
        ensure
          @memory = restore
        end
      else
        undo = pairs.map { |key, _| [key, memory.key?(key), memory[key]] }
        pairs.each { |key, val| memory[key] = val }

        begin
          yield
        ensure
          undo.each { |key, present, val| present ? memory[key] = val : memory.delete(key) }
        end
      end
    end
    alias_method :bind, :store

    private def pairs_to_store(key_or_hash, value)
      if value.nil?
        key_or_hash = FlatHash.from_hash_with_intermediates(key_or_hash) if nested_data_support && nested?(key_or_hash)
        key_or_hash.map { |key, val| [memory_key(key), val] }
      else
        [[memory_key(key_or_hash), value]]
      end
    end

    private def nested?(hash)
      hash.each_value { |v| return true if v.is_a?(Hash) }
      false
    end

    # Symbol#name returns the symbol's interned string, so symbol keys skip
    # the extra String that to_s would allocate
    private def memory_key(key)
      key.is_a?(Symbol) ? standardize_case(key).name : standardize_case(key.to_s)
    end

    def store_formula(key, formula)
      store(key, ast(formula))
    end

    def clear
      @memory = {}
    end

    def empty?
      memory.empty?
    end

    def cache_ast?
      return false if @disable_ast_cache

      @cache_ast.nil? ? Dentaku.cache_ast? : @cache_ast
    end

    def cache_dependency_order?
      @cache_dependency_order.nil? ? Dentaku.cache_dependency_order? : @cache_dependency_order
    end
  end
end
