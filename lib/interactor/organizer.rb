module Interactor
  # Public: Interactor::Organizer methods. Because Interactor::Organizer is a
  # module, custom Interactor::Organizer classes should include
  # Interactor::Organizer rather than inherit from it.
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

    # Internal: An organized interactor declared with a local fallback path.
    # A Interactor::Organizer::Fallback wraps an interactor class so the
    # organizer knows a failure of that interactor may be recovered locally
    # instead of failing the whole organizer.
    class Fallback
      # Internal: Gets the wrapped Interactor class.
      attr_reader :interactor

      # Internal: Initialize an Interactor::Organizer::Fallback.
      #
      # interactor - An Interactor class to be invoked with a local fallback
      #              path.
      #
      # Returns nothing.
      def initialize(interactor)
        @interactor = interactor
      end
    end

    # Internal: Interactor::Organizer class methods.
    module ClassMethods
      # Public: Declare Interactors to be invoked as part of the
      # Interactor::Organizer's invocation. These interactors are invoked in
      # the order in which they are declared.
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
        @organized = interactors.flatten
      end

      # Internal: An Array of declared Interactors to be invoked.
      #
      # Examples
      #
      #   class MyOrganizer
      #     include Interactor::Organizer
      #
      #     organize InteractorOne, InteractorTwo
      #   end
      #
      #   MyOrganizer.organized
      #   # => [InteractorOne, InteractorTwo]
      #
      # Returns an Array of Interactor classes or an empty Array.
      def organized
        @organized ||= []
      end

      # Public: Declare Interactors to be invoked with a local fallback path.
      # If such an interactor (or any interactor it organizes) fails, only the
      # interactors called during that attempt are rolled back, any fields set
      # during the attempt are discarded and the organizer continues with the
      # next organized interactor. The recovered error is recorded in the
      # context's "fallback_errors". If the attempt succeeds, its interactors
      # remain tracked and are rolled back as part of the whole invocation
      # should the organizer fail later.
      #
      # interactors - One or more (or an Array of) Interactor classes.
      #
      # Examples
      #
      #   class MyOrganizer
      #     include Interactor::Organizer
      #
      #     organize InteractorOne, fallback(SubsidizedInteractor), InteractorThree
      #   end
      #
      # Returns an Array of Interactor::Organizer::Fallback instances.
      def fallback(*interactors)
        interactors.flatten.map { |interactor| Fallback.new(interactor) }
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
        self.class.organized.each do |interactor|
          if interactor.is_a?(Fallback)
            call_with_fallback(interactor.interactor)
          else
            interactor.call!(context)
          end
        end
      end

      private

      # Internal: Invoke an interactor declared with a local fallback path.
      # Failures of the interactor are recovered locally (see
      # Interactor::Context#_recover_fallback) so the organizer may continue.
      # Errors belonging to a different context are re-raised, preserving the
      # existing failure and rollback contract.
      #
      # interactor - An Interactor class to be invoked.
      #
      # Returns nothing.
      def call_with_fallback(interactor)
        context._begin_fallback
        interactor.call!(context)
        context._commit_fallback
      rescue => e
        if e.is_a?(Failure) && !e.context.equal?(context)
          context._abandon_fallback
          raise
        end
        context._recover_fallback(e)
      end
    end
  end
end
