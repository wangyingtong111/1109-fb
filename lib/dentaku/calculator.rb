require 'dentaku/bulk_expression_solver'
require 'dentaku/dependency_resolver'
require 'dentaku/exceptions'
require 'dentaku/flat_hash'
require 'dentaku/parser'
require 'dentaku/string_casing'
require 'dentaku/token'
require 'dentaku/humanize_visitor'
require_relative 'trial_scope'

module Dentaku
  # Write-ahead undo log for one transactional memory scope. The first write
  # to each key within the transaction records its before-image (including
  # absence), so rollback restores the exact state at scope entry while
  # mutating the same memory hash in place and keeping object identity.
  class MemoryTransaction
    def initialize
      @undo = {}
    end

    def record(key, memory)
      return if @undo.key?(key)

      @undo[key] = [memory.key?(key), memory[key]]
    end

    def rollback(memory)
      @undo.each do |key, (present, previous_value)|
        if present
          memory[key] = previous_value
        else
          memory.delete(key)
        end
      end
    end
  end

  class Calculator
    include StringCasing
    attr_reader :result, :memory, :tokenizer, :case_sensitive,
                :nested_data_support, :ast_cache, :raw_date_literals

    def initialize(case_sensitive: false, aliases: nil, nested_data_support: true,
                   raw_date_literals: true, ast_cache: {},
                   cache_ast: nil, cache_dependency_order: nil)
      clear
      @memory_transactions = []
      @trial_depth = 0
      @tokenizer = Tokenizer.new
      @case_sensitive = case_sensitive
      @aliases = aliases
      @nested_data_support = nested_data_support
      @raw_date_literals = raw_date_literals
      @ast_cache = ast_cache
      @cache_ast = cache_ast
      @cache_dependency_order = cache_dependency_order
      @disable_ast_cache = false
      @function_registry = Dentaku::AST::FunctionRegistry.new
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

    def add_functions(functions)
      functions.each { |(name, type, body, callback, volatile)| add_function(name, type, body, callback, volatile: !!volatile) }
      self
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

      if trial_active?
        bind_call_context(context) { evaluate_expression(expression) }
      else
        store(context) { evaluate_expression(expression) }
      end
    end

    private def evaluate_array!(expression, data = {}, &block)
      expression.map { |e| evaluate!(e, data, &block) }
    end

    private def evaluate_expression(expression)
      node = ast(expression)
      unbound = node.dependencies(memory)

      unless unbound.empty?
        raise UnboundVariableError.new(unbound),
              "no value provided for variables: #{unbound.uniq.join(', ')}"
      end

      node.value(memory)
    end

    # Inside an open trial each evaluation only binds the explicit data it
    # was handed; values a business function registers while evaluating are
    # tracked by the enclosing trial transaction and stay visible to later
    # rows of the same trial.
    private def bind_call_context(context)
      pairs = pairs_to_store(context, nil)
      undo = pairs.map { |key, _| [key, memory.key?(key), memory[key]] }
      pairs.each { |key, val| write_memory(key, val) }

      begin
        yield
      ensure
        undo.each { |key, present, val| present ? @memory[key] = val : @memory.delete(key) }
      end
    end

    private def trial_active?
      @trial_depth.positive?
    end

    # Every memory write routes through the active transaction log so that
    # keys registered by custom functions via {#store} participate in the
    # surrounding scope rollback instead of leaking into permanent memory.
    private def write_memory(key, value)
      transaction = @memory_transactions.last
      transaction.record(key, @memory) if transaction
      @memory[key] = value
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

      @ast_cache.fetch(expression) {
        options = {
          aliases: aliases,
          case_sensitive: case_sensitive,
          function_registry: @function_registry,
          raw_date_literals: raw_date_literals
        }

        tokens = tokenizer.tokenize(expression, options)
        Parser.new(tokens, options).parse.tap do |node|
          @ast_cache[expression] = node if cache_ast?
        end
      }
    end

    def load_cache(ast_cache)
      @ast_cache = ast_cache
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
        pairs.each { |key, val| write_memory(key, val) }
        return self
      end

      # The block form is a transaction boundary: it undoes every write made
      # during the block, including keys a custom function registers through
      # this same calculator for a later row. The undo log only records keys
      # that were actually touched and restores them in place, so cost stays
      # O(touched keys) and the memory hash object identity is preserved
      # (#336). The identifier cache writes resolved values straight into the
      # context hash, so when it is enabled we still snapshot the whole hash
      # to keep cached values scoped to a single evaluation.
      if Dentaku.cache_identifier?
        restore = Hash[memory]
        pairs.each { |key, val| memory[key] = val }

        begin
          yield
        ensure
          @memory = restore
        end
      else
        transaction = MemoryTransaction.new
        @memory_transactions.push(transaction)

        begin
          pairs.each { |key, val| write_memory(key, val) }
          yield
        ensure
          @memory_transactions.pop if @memory_transactions.last.equal?(transaction)
          transaction.rollback(@memory)
        end
      end
    end
    alias_method :bind, :store

    # Open a transactional trial (试算) over the permanently stored baseline
    # inputs. `inputs` are temporary overrides visible only inside the trial;
    # every write made while the block runs -- including keys a custom
    # business function registers for another row -- is isolated to this
    # trial and rolled back when it ends, on success or failure. Trials nest:
    # an inner trial's rollback leaves the outer trial's temporary records
    # readable. The block receives a {Dentaku::TrialScope}; return its
    # `export` hash (or pass `select:`/`export:` keys) to hand back only the
    # explicitly selected values, resolved at call time. The block-less
    # `store(key, value)` entry remains the permanent business-variable API.
    def trial(inputs = nil, select: nil, export: nil, **keyword_inputs, &block)
      scope = Dentaku::TrialScope.new(self)
      inputs = {} if inputs.nil?
      inputs = inputs.merge(keyword_inputs) unless keyword_inputs.empty?
      transaction = MemoryTransaction.new
      @memory_transactions.push(transaction)
      @trial_depth += 1

      begin
        store(inputs) unless inputs.empty?

        result = block_given? ? block.call(scope) : scope
        chosen = select || export
        chosen ? scope.export(*Array(chosen)) : result
      ensure
        @trial_depth -= 1
        @memory_transactions.pop if @memory_transactions.last.equal?(transaction)
        transaction.rollback(@memory)
      end
    end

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
