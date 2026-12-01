module Dentaku
  # The visible handle for a {Calculator#trial} rehearsal.
  #
  # A trial has its own input and calculation visibility backed by the
  # calculator's transactional memory boundary. Values registered by business
  # functions during the trial stay visible to later rows of the same trial
  # and are discarded when the trial ends. The scope never leaks its whole
  # memory to the application: callers explicitly pick the values they want
  # to submit with {#export} (or the `select:` option of {Calculator#trial}).
  class TrialScope
    attr_reader :calculator

    def initialize(calculator)
      @calculator = calculator
    end

    def evaluate(expression, data = {}, &block)
      calculator.evaluate(expression, data, &block)
    end

    def evaluate!(expression, data = {}, &block)
      calculator.evaluate!(expression, data, &block)
    end

    def store(key_or_hash, value = nil, &block)
      calculator.store(key_or_hash, value, &block)
    end
    alias_method :bind, :store

    # Read one business value through the normal formula evaluator. Dotted
    # namespaces therefore resolve to their leaf (e.g. `shop.rate` -> 0.5)
    # instead of returning the entire namespace group as a simple key.
    def read(key)
      calculator.evaluate!(key.to_s)
    end
    alias_method :[], :read

    # Build the application-facing result from exactly the selected keys,
    # resolved at call time against the trial's current visible scope.
    def export(*keys)
      keys.flatten.each_with_object({}) do |key, result|
        result[key] = read(key)
      end
    end
    alias_method :select_values, :export
    alias_method :selected, :export
    alias_method :submit, :export

    # Open a nested trial. The child's overrides and registrations roll back
    # when it ends; the parent trial keeps reading its own temporary records.
    def trial(inputs = {}, **options, &block)
      calculator.trial(inputs, **options, &block)
    end
  end
end
