module AASM

  class UnknownStateMachineError < RuntimeError; end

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
  class AmbiguousEvent < NoMethodError
    attr_reader :state_machine_names

    def initialize(method_name, state_machine_names)
      @state_machine_names = state_machine_names
      super(
        "undefined method `#{method_name}' for an AASM event defined in multiple " \
        "state machines (#{state_machine_names.join(', ')}). " \
        "Use aasm(:machine_name).fire(:event_name) or a namespaced event method.",
        method_name.to_sym
      )
    end
  end
  class NoDirectAssignmentError < RuntimeError; end
end
