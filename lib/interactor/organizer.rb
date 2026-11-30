module Interactor
  # Public: Interactor::Organizer methods. Because Interactor::Organizer is a
  # module, custom Interactor::Organizer classes should include
  # Interactor::Organizer rather than inherit it.
  #
  # Examples
  #
  #   class MyOrganizer
  #     include Interactor::Organizer
  #
  #     organize InteractorOne, InteractorTwo
  #   end
  module Organizer
    # Internal: Install Interactor::Organizer's behavior in the given class.
    def self.included(base)
      base.class_eval do
        include Interactor

        extend ClassMethods
        include InstanceMethods
      end
    end

    # Internal: Interactor::Organizer class methods.
    module ClassMethods
      # Public: Declare Interactors to be invoked as part of the
      # Interactor::Organizer's invocation. These interactors are invoked in
      # the order in which they are declared and rolled back in reverse order.
      # A plain list declares no conditions or dependencies.
      #
      # interactors - Zero or more (or an Array of) Interactor classes.
      #
      # Examples
      #
      #   class MyFirstOrganizer
      #     include Interactor::Organizer
      #
      #     organize InteractorOne, InteractorTwo
      #   end
      #
      #   class MySecondOrganizer
      #     include Interactor::Organizer
      #
      #     organize [InteractorThree, InteractorFour]
      #   end
      #
      # Returns nothing.
      def organize(*interactors)
        interactors.flatten.each do |interactor|
          register_step(Interactor::Step.new(interactor))
        end
      end

      # Public: Declare a single step with an independent declaration name,
      # an optional condition and optional explicit dependencies.
      #
      # interactor - The Interactor class to invoke.
      # name       - The independent declaration name. When omitted a name is
      #              derived from the interactor class. (default: nil)
      # if         - A callable receiving the context. The step is recorded
      #              as :skipped_condition when it returns a falsey value.
      #              (default: nil)
      # requires   - A Symbol or Array of Symbols naming explicit
      #              dependencies. The step is recorded as
      #              :skipped_dependency when a dependency did not succeed
      #              during this run. (default: [])
      #
      # Examples
      #
      #   class PlaceOrder
      #     include Interactor::Organizer
      #
      #     step RegisterGuarantee, name: :guarantee,
      #          if: ->(ctx) { ctx.guarantee_enabled? }
      #     step CalculateLimit, requires: :guarantee
      #   end
      #
      # Returns the registered Interactor::Step.
      def step(interactor, name: nil, if: nil, requires: [])
        register_step(
          Interactor::Step.new(
            interactor,
            name: name,
            if: binding.local_variable_get(:if),
            requires: requires
          )
        )
      end

      # Internal: An Array of declared Interactor::Step objects in declaration
      # order.
      #
      # Examples
      #
      #   class MyOrganizer
      #     include Interactor::Organizer
      #
      #     organize InteractorOne, InteractorTwo
      #   end
      #
      #   MyOrganizer.organized.map(&:interactor)
      #   # => [InteractorOne, InteractorTwo]
      #
      # Returns an Array of Interactor::Step or an empty Array.
      def organized
        @organized ||= []
      end

      private

      # Internal: Append a step, disambiguating derived names so legacy lists
      # and repeated classes remain valid. Explicitly named duplicates keep
      # their name and are rejected by flow validation.
      def register_step(step)
        if !step.explicit? && organized.any? { |existing| existing.name == step.name }
          unique_name = step.name
          suffix = 2
          while organized.any? { |existing| existing.name == unique_name }
            unique_name = :"#{step.name}_#{suffix}"
            suffix += 1
          end
          step = Interactor::Step.new(
            step.interactor,
            name: unique_name,
            if: step.condition,
            requires: step.requires,
            explicit: false
          )
        end

        organized << step
        step
      end
    end

    # Internal: Interactor::Organizer instance methods.
    module InstanceMethods
      # Internal: Invoke the organized Interactors. An Interactor::Organizer is
      # expected not to define its own "#call" method in favor of this default
      # implementation.
      #
      # Returns nothing.
      def call
        flow.validate!.each do |declared_step|
          run_step(declared_step)
        end
      end

      private

      # Internal: Build a Flow from the declared steps.
      def flow
        Interactor::Flow.new(self.class.organized)
      end

      # Internal: Whether an explicit dependency failed to succeed during this
      # run. Only recorded step results are consulted, never same-named
      # context fields.
      def unmet_dependency?(declared_step)
        declared_step.requires.any? { |dependency|
          !context.step_succeeded?(dependency)
        }
      end

      # Internal: Record a step outcome without invoking its interactor.
      def skip_step(declared_step, status)
        context.record_step!(declared_step.name,
          status: status,
          interactor: declared_step.interactor,
          requires: declared_step.requires)
      end

      # Internal: Invoke a single step or record why it is skipped. A failure
      # is re-raised so the existing failure and rollback strategy is
      # preserved; later steps therefore follow the organizer's existing
      # fail-fast behavior.
      def run_step(declared_step)
        if unmet_dependency?(declared_step)
          skip_step(declared_step, :skipped_dependency)
          return
        end

        unless declared_step.condition_met?(context)
          skip_step(declared_step, :skipped_condition)
          return
        end

        context.track_step_order!(declared_step.name)
        declared_step.interactor.call!(context)
        context.record_step!(declared_step.name,
          status: :success,
          interactor: declared_step.interactor,
          requires: declared_step.requires)
      rescue Failure => e
        raise unless e.context.equal?(context)

        context.record_step!(declared_step.name,
          status: :failed,
          interactor: declared_step.interactor,
          requires: declared_step.requires,
          error: e)
        raise
      end
    end
  end
end
