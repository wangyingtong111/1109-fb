module AASM

  class UnknownStateMachineError < RuntimeError; end

  # Attached to an exception raised from an :ensure callback so that callers
  # can tell which lifecycle phase produced it.
  module CallbackErrorInfo
    attr_accessor :aasm_phase

    def phase
      @aasm_phase
    end
    alias_method :callback_phase, :phase
    alias_method :error_phase, :phase
  end

  # Attached to the exception that is ultimately raised for an event when one
  # or more :ensure callbacks also failed. The primary event error remains the
  # raised exception (and therefore keeps its class, message and backtrace);
  # cleanup failures are available in declaration order through #errors,
  # #primary_error and #cleanup_errors.
  module CallbackErrorAggregate
    include CallbackErrorInfo

    attr_accessor :aasm_primary_error, :aasm_cleanup_errors

    def primary_error
      @aasm_primary_error
    end

    def cleanup_errors
      Array(@aasm_cleanup_errors)
    end

    def cleanup_error
      cleanup_errors.first
    end

    def errors
      [@aasm_primary_error, *cleanup_errors].compact
    end

    def error_messages
      errors.map(&:message)
    end
  end

  def self.annotate_callback_error(error, phase)
    error.extend(CallbackErrorInfo) unless error.is_a?(CallbackErrorInfo)
    error.aasm_phase = phase
    error
  end

  def self.annotate_callback_failure(error, primary_error, cleanup_errors)
    error.extend(CallbackErrorAggregate) unless error.is_a?(CallbackErrorAggregate)
    error.aasm_primary_error = primary_error
    error.aasm_cleanup_errors = cleanup_errors
    error.aasm_phase = primary_error ? :event : cleanup_errors.first.phase
    error
  end

  # Make +cause+ the cause of +error+ without changing error's class, message
  # or existing backtrace.
  def self.link_exception_cause(error, cause)
    return error if error.cause.equal?(cause)

    begin
      raise error, cause: cause
    rescue StandardError
      error
    end
  end

  def self.exception_cause_chain_includes?(error, target)
    seen = {}
    current = error

    while current
      return true if current.equal?(target)
      break if seen[current.object_id]

      seen[current.object_id] = true
      current = current.cause
    end

    false
  end

  # Cleanup callbacks run while the primary error is active, so Ruby
  # automatically points every cleanup exception at it. Reusing those objects
  # as the cause of the primary error would create a circular cause chain.
  # Keep the cleanup error's class, message, backtrace and custom attributes
  # while detaching that automatic cause.
  def self.detach_callback_error(error)
    copy = error.class.new(error.message)
    error.instance_variables.each do |ivar|
      copy.instance_variable_set(ivar, error.instance_variable_get(ivar))
    end
    copy.set_backtrace(error.backtrace)
    annotate_callback_error(copy, error.phase) if error.respond_to?(:phase) && error.phase
    copy
  rescue StandardError
    error
  end

  # Raise a single failure carrying both the primary event error and every
  # cleanup error in declaration order. Ruby only supports one value for
  # Exception#cause, so the cleanup errors are chained there as well.
  def self.raise_callback_failure(primary_error, cleanup_errors)
    return if cleanup_errors.empty?

    original_primary_cause = primary_error&.cause
    cleanup_errors = cleanup_errors.map do |error|
      if primary_error && exception_cause_chain_includes?(error, primary_error)
        detach_callback_error(error)
      else
        error
      end
    end

    cleanup_errors.each_cons(2) do |error, next_error|
      link_exception_cause(error, next_error)
    end

    if original_primary_cause &&
       !cleanup_errors.include?(original_primary_cause) &&
       !exception_cause_chain_includes?(original_primary_cause, primary_error)
      link_exception_cause(cleanup_errors.last, original_primary_cause)
    end

    raised_error = primary_error || cleanup_errors.first
    annotate_callback_failure(raised_error, primary_error, cleanup_errors)

    if primary_error
      raise primary_error, cause: cleanup_errors.first
    elsif cleanup_errors.length == 1
      raise cleanup_errors.first
    else
      raise cleanup_errors.first, cause: cleanup_errors[1]
    end
  end

  class InvalidTransition < RuntimeError
    attr_reader :object, :event_name, :originating_state, :failures, :state_machine_name

    def initialize(object, event_name, state_machine_name, failures = [])
      @object, @event_name, @originating_state, @failures = object, event_name, object.aasm(state_machine_name).current_state, failures
      @state_machine_name = state_machine_name
      super("Event '#{event_name}' cannot transition from '#{originating_state}'.#{reasoning}")
    end

    def reasoning
      " Failed callback(s): #{failures}." unless failures.empty?
    end
  end

  class UndefinedState < RuntimeError; end
  class UndefinedEvent < UndefinedState; end
  class NoDirectAssignmentError < RuntimeError; end
end
