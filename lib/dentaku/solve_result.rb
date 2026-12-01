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
    OK = SUCCESS
    FAILED = FAILURE
    UPSTREAM_BLOCKED = BLOCKED

    attr_reader :key, :value, :status, :causes, :dependencies, :cycle

    def initialize(key:, value:, status:, causes: [], dependencies: [], cycle: nil,
                   reason: nil, upstream: [])
      @key = key
      @value = value
      @status = status
      @causes = causes.freeze
      @dependencies = dependencies.freeze
      @cycle = cycle&.freeze

      resolved_reason = reason || default_reason

      super()
      self[:key] = key
      self[:value] = value
      self[:result] = value
      self[:status] = status
      self[:state] = status
      self[:reason] = resolved_reason
      self[:reasons] = causes.map(&:exception).uniq
      self[:reason_keys] = causes.map(&:key).uniq
      self[:causes] = causes
      self[:cause] = causes.first
      self[:root_causes] = causes
      self[:root_failures] = causes
      self[:blocked_by] = causes.map(&:key).uniq
      self[:failed_keys] = causes.map(&:key).uniq
      self[:dependencies] = dependencies
      self[:upstream] = upstream
      self[:direct_blocked_by] = upstream
      self[:upstream_keys] = upstream
      self[:exception] = resolved_reason
      self[:error] = resolved_reason
      self[:cycle] = cycle if cycle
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

    private

    def default_reason
      exceptions = causes.map(&:exception).uniq
      return nil if exceptions.empty?
      return exceptions.first if exceptions.one?

      exceptions
    end
  end

  class SolveReport < Hash
    def initialize(expanded, flat)
      @flat = flat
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

    def flat
      @flat.dup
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
  end
end
