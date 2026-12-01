module Dentaku
  class SolveCause < Hash
    attr_reader :key, :exception, :path

    def initialize(key:, exception:, path: [key])
      @key = key
      @exception = exception
      @path = path

      super()
      self[:key] = key
      self[:exception] = exception
      self[:reason] = exception
      self[:path] = path
    end

    def reason
      exception
    end
    alias error reason

    def assigned_to
      exception.assigned_to if exception.respond_to?(:assigned_to)
    end

    def with_path(prefix)
      self.class.new(key: key, exception: exception, path: [prefix] + path)
    end
  end

  class SolveResult < Hash
    SUCCESS = :success
    FAILURE = :failure
    BLOCKED = :blocked

    FORMULA = :formula
    MANUAL = :manual

    attr_reader :key, :value, :status, :source, :formula, :causes,
                :dependencies, :identifiers, :cycle, :previous_override

    def initialize(key:, value:, status:, source: FORMULA, formula: nil,
                   causes: [], dependencies: [], identifiers: [], cycle: nil,
                   reason: nil, upstream: [], manual: false,
                   override_removed: false, previous_override: nil,
                   removal_reason: nil)
      @key = key
      @value = value
      @status = status
      @source = source
      @formula = formula
      @causes = causes.freeze
      @dependencies = dependencies.freeze
      @identifiers = identifiers.freeze
      @cycle = cycle&.freeze
      @previous_override = previous_override

      resolved_reason = reason || default_reason

      super()
      self[:key] = key
      self[:value] = value
      self[:result] = value
      self[:status] = status
      self[:state] = status
      self[:source] = source
      self[:manual] = manual
      self[:manual_source] = source == MANUAL
      self[:formula] = formula
      self[:expression] = formula
      self[:reason] = resolved_reason
      self[:reasons] = Array(causes.map(&:exception))
      self[:reason_keys] = causes.map(&:key).uniq
      self[:causes] = causes
      self[:cause] = causes.first
      self[:root_causes] = causes
      self[:root_failures] = causes
      blocked_keys = status == BLOCKED ? causes.map(&:key).uniq : []
      self[:blocked_by] = blocked_keys
      self[:failed_keys] = causes.map(&:key).uniq
      self[:dependencies] = dependencies
      self[:observed_dependencies] = dependencies
      self[:identifiers] = identifiers
      self[:static_dependencies] = identifiers
      self[:upstream] = upstream
      self[:direct_blocked_by] = upstream
      self[:upstream_keys] = upstream
      self[:pending] = status == BLOCKED
      self[:exception] = resolved_reason
      self[:error] = resolved_reason
      self[:cycle] = cycle if cycle
      self[:override_removed] = override_removed
      self[:previous_override] = previous_override if previous_override
      self[:removal_reason] = removal_reason if removal_reason
      self[:removal_note] = removal_reason if removal_reason
    end

    def success?
      status == SUCCESS
    end
    alias ok? success?
    alias succeeded? success?

    def failure?
      status == FAILURE
    end
    alias failed? failure?
    alias error? failure?

    def blocked?
      status == BLOCKED
    end
    alias blocked_by_upstream? blocked?
    alias pending? blocked?

    def manual?
      source == MANUAL || self[:manual] == true
    end
    alias overridden? manual?

    def override_removed?
      self[:override_removed] == true
    end

    def [](key)
      return super if key?(key)

      alternate = key.respond_to?(:to_sym) ? key.to_sym : nil
      alternate && key?(alternate) ? super(alternate) : super(key)
    end

    def fetch(key, *args, &block)
      return self[key] if key?(key)

      alternate = key.respond_to?(:to_sym) ? key.to_sym : nil
      return super(alternate, *args, &block) if alternate && key?(alternate)

      super
    end

    def dig(key, *identifiers)
      value = self[key]
      return value if identifiers.empty? || value.nil?

      value.dig(*identifiers)
    end

    def reason
      self[:reason]
    end

    def result
      value
    end

    def state
      status
    end

    def reasons
      self[:reasons]
    end

    def cause
      self[:cause]
    end

    def reason_keys
      self[:reason_keys]
    end

    def exception
      self[:exception]
    end

    def error
      self[:error]
    end

    def blocked_by
      self[:blocked_by]
    end

    def with_override_history(removed, reason = nil)
      self.class.new(
        key: key,
        value: value,
        status: status,
        source: source,
        formula: formula,
        causes: causes,
        dependencies: dependencies,
        identifiers: identifiers,
        cycle: cycle,
        reason: reason,
        upstream: self[:upstream],
        manual: manual?,
        override_removed: true,
        previous_override: removed,
        removal_reason: reason
      )
    end

    private

    def default_reason
      exceptions = causes.map(&:exception).uniq
      return nil if exceptions.empty?
      return exceptions.first if exceptions.one?

      exceptions
    end
  end

  class SolveReport < Hash
    attr_reader :flat, :overrides, :override_history, :results

    def initialize(expanded, flat, overrides: {}, override_history: [])
      @flat = flat
      @results = flat
      @overrides = overrides
      @override_history = override_history
      super()
      update(expanded)
    end

    def [](key)
      return super if key?(key)
      return @flat[key] if @flat.key?(key)

      normalized = key.to_s
      @flat.each do |flat_key, entry|
        return entry if flat_key.to_s == normalized
      end

      nil
    end

    def fetch(key, *args, &block)
      entry = self[key]
      return entry unless entry.nil? && !key?(key) && !@flat.key?(key)

      return args.first unless args.empty?
      return block.call(key) if block

      raise KeyError, "key not found: #{key.inspect}"
    end

    def dig(key, *identifiers)
      entry = self[key]
      return nil if entry.nil?
      return entry if identifiers.empty?

      entry.dig(*identifiers)
    end

    def entry(key)
      self[key]
    end

    def status_for(key)
      self[key]&.status
    end

    def value_for(key)
      self[key]&.value
    end

    def reason_for(key)
      self[key]&.reason
    end

    def source_for(key)
      self[key]&.source
    end

    def formula_for(key)
      self[key]&.formula
    end

    def overridden_keys
      @flat.select { |_key, entry| entry.manual? }.keys
    end
  end

  BatchResult = SolveReport
end
