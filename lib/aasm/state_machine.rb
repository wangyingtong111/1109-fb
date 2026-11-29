module AASM
  class StateMachine
    # the following four methods provide the storage of all state machines

    attr_accessor :states, :events, :initial_state, :config, :name, :global_callbacks

    def initialize(name)
      @initial_state = nil
      @states = []
      @events = {}
      @global_callbacks = {}
      @config = AASM::Configuration.new
      @name = name
      @state_index = nil
      @alias_index = nil
      @state_object_index = nil
    end

    # called internally by Ruby 1.9 after clone()
    def initialize_copy(orig)
      super
      @states = orig.states.collect { |state| state.clone }
      @events = {}
      orig.events.each_pair { |name, event| @events[name] = event.clone }
      @global_callbacks = @global_callbacks.dup
      reset_state_indexes
    end

    def add_state(state_name, klass, options)
      set_initial_state(state_name, options)

      # allow reloading, extending or redefining a state
      @states.delete(state_name) if @states.include?(state_name)

      @states << AASM::Core::State.new(state_name, klass, self, options)
      reset_state_indexes
    end

    # Look up the canonical state name for a persisted value.
    #
    # Historical aliases (declared with the +:aliases+ option) are mapped back
    # to their canonical state name. Values that already name a state are
    # returned unchanged and anything undefined is returned as-is so callers
    # can still see and report it. This never raises and never writes.
    def canonical_state_name(value)
      return value if value.nil?

      symbol = value.to_sym
      state_index[symbol] || alias_index[symbol] || value
    end

    # Returns the persisted values (canonical name plus historical aliases)
    # that should match when looking records up for the given state.
    def lookup_values_for(state_name)
      state = states_by_name[state_name.to_sym]
      return [state_name.to_s] unless state

      ([state.name] + state.aliases).map(&:to_s)
    end

    def states_by_name
      @state_object_index ||= states.each_with_object({}) { |state, index| index[state.name] = state }
    end

    def add_event(name, options, &block)
      @events[name] = AASM::Core::Event.new(name, self, options, &block)
    end

    def add_global_callbacks(name, *callbacks, &block)
      @global_callbacks[name] ||= []
      callbacks.each do |callback|
        @global_callbacks[name] << callback unless @global_callbacks[name].include? callback
      end
      @global_callbacks[name] << block if block
    end

    private

    def set_initial_state(name, options)
      @initial_state = name if options[:initial] || !initial_state
    end

    def reset_state_indexes
      @state_index = nil
      @alias_index = nil
      @state_object_index = nil
    end

    def state_index
      @state_index ||= states.each_with_object({}) { |state, index| index[state.name] = state.name }
    end

    def alias_index
      @alias_index ||= states.each_with_object({}) do |state, index|
        state.aliases.each { |alias_name| index[alias_name] = state.name }
      end
    end

  end # StateMachine
end # AASM
