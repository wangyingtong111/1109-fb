module Interactor
  # Internal: Validates and orders the Interactor::Step declarations of an
  # Interactor::Organizer. Validation happens before any organized interactor
  # is invoked so that an invalid flow never performs business work.
  class Flow
    # Internal: Initialize an Interactor::Flow.
    #
    # steps - An Array of Interactor::Step declarations.
    def initialize(steps)
      @steps = steps
    end

    # Internal: The declared steps in their original declaration order.
    #
    # Returns an Array of Interactor::Step.
    attr_reader :steps

    # Internal: Validate the flow, raising on duplicate names, missing
    # dependencies or circular dependencies. Declaration names are used in the
    # diagnostics so that repeated classes remain distinguishable.
    #
    # Returns the validated ordered Array of Interactor::Step.
    # Raises Interactor::DuplicateDeclaration, Interactor::MissingDependency
    #   or Interactor::CircularDependency.
    def validate!
      validate_unique_names!
      validate_dependencies!
      validate_acyclic!
      ordered_steps
    end

    # Internal: Resolve a step by its declaration name.
    #
    # name - A declaration name Symbol.
    #
    # Returns the matching Interactor::Step or nil.
    def step_named(name)
      by_name[name.to_sym]
    end

    # Internal: The steps ordered so that every dependency precedes its
    # dependents. Ties preserve the original declaration order, which keeps
    # legacy lists on their entry order.
    #
    # Returns an Array of Interactor::Step.
    def ordered_steps
      remaining = steps.dup
      resolved = []
      resolved_names = []

      until remaining.empty?
        next_step = remaining.find { |step|
          (step.requires - resolved_names).empty?
        }

        raise Interactor::CircularDependency, cycle_message(remaining) unless next_step

        resolved << next_step
        resolved_names << next_step.name
        remaining.delete(next_step)
      end

      resolved
    end

    private

    # Internal: A Hash mapping declaration name Symbols to their steps.
    def by_name
      @by_name ||= steps.each_with_object({}) { |step, memo| memo[step.name] = step }
    end

    # Internal: Reject two steps sharing a declaration name.
    def validate_unique_names!
      seen = {}
      steps.each do |step|
        if seen.key?(step.name)
          raise Interactor::DuplicateDeclaration,
            "step declaration name #{step.name.inspect} is declared more than once"
        end
        seen[step.name] = true
      end
    end

    # Internal: Reject dependencies on names that were never declared.
    def validate_dependencies!
      steps.each do |step|
        step.requires.each do |dependency|
          next if by_name.key?(dependency)

          raise Interactor::MissingDependency,
            "step #{step.name.inspect} requires missing step #{dependency.inspect}"
        end
      end
    end

    # Internal: Detect cycles using depth-first traversal, tracking the
    # declaration names that participate in the back edge.
    def validate_acyclic!
      state = {}
      stack = []

      visit = lambda { |step|
        return if state[step.name] == :done

        if state[step.name] == :active
          start = stack.index(step.name)
          cycle = stack[start..] + [step.name]
          raise Interactor::CircularDependency,
            "circular dependency detected between steps #{cycle.map(&:inspect).join(" -> ")}"
        end

        state[step.name] = :active
        stack << step.name
        step.requires.each { |dependency| visit.call(by_name[dependency]) }
        stack.pop
        state[step.name] = :done
      }

      steps.each { |step| visit.call(step) }
    end

    # Internal: Build a fallback cycle message from the unresolved steps.
    def cycle_message(remaining)
      names = remaining.map { |step| step.name.inspect }.join(", ")
      "circular dependency detected among steps #{names}"
    end
  end
end
