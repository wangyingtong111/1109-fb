module Interactor
  # Public: A declared step within an Interactor::Organizer. Every step is
  # identified by an independent declaration name even when the same
  # Interactor class is declared more than once. A step may declare a condition
  # that must be met for it to run and the declaration names of other steps it
  # depends on.
  class Step
    # Public: Gets the unique declaration name of the step as a Symbol.
    attr_reader :name

    # Public: Gets the Interactor class invoked by the step.
    attr_reader :interactor

    # Public: Gets the condition evaluated against the context to decide
    # whether the step is eligible to run, or nil when there is no condition.
    attr_reader :condition

    # Public: Gets the Array of declaration name Symbols the step explicitly
    # depends on.
    attr_reader :requires

    # Public: Whether the declaration name was provided explicitly. Implicit
    # names derived from the interactor class may be disambiguated by an
    # organizer; explicit names are validated as unique.
    attr_reader :explicit

    # Public: Initialize an Interactor::Step.
    #
    # interactor - The Interactor class to invoke.
    # name       - The independent declaration name as a Symbol. When nil, a
    #              name is derived from the interactor class. (default: nil)
    # if         - A callable receiving the context. The step only runs when
    #              the callable returns a truthy value. (default: nil)
    # requires   - A Symbol or Array of Symbols naming the explicit
    #              dependencies of the step. (default: [])
    def initialize(interactor, name: nil, if: nil, requires: [], explicit: nil)
      @interactor = interactor
      @explicit = explicit.nil? ? !name.nil? : explicit
      @name = (name || default_name).to_sym
      @condition = binding.local_variable_get(:if)
      @requires = Array(requires).map(&:to_sym)
    end

    # Public: Whether the step was given an explicit declaration name.
    #
    # Returns true when a name was provided or false when derived.
    def explicit?
      @explicit
    end

    # Public: Whether the step declares any explicit condition.
    #
    # Returns true when a condition was given or false otherwise.
    def conditional?
      !condition.nil?
    end

    # Internal: Whether the declared condition is met for the given context.
    # Steps without a condition are always eligible on the condition axis.
    #
    # context - The Interactor::Context shared by the organizer.
    #
    # Returns true when the step may run or false when it must be skipped.
    def condition_met?(context)
      return true unless conditional?

      condition.call(context) ? true : false
    end

    private

    # Internal: Derive a stable declaration name from the interactor class.
    #
    # Returns a Symbol.
    def default_name
      label = interactor.respond_to?(:name) && interactor.name ? interactor.name : interactor.inspect
      label.to_s.split("::").last.gsub(/([^a-zA-Z0-9_]+)/, "_").sub(/_+\z/, "")
    end
  end
end
