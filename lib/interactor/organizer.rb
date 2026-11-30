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

      # Public: Declare a parallel branch group as one of the organized steps.
      # A fresh Interactor::Parallel class is built from the block and appended
      # to the organized list, so existing shared-context steps keep their
      # sequential behavior. Inside the block, use "branch" to declare each
      # isolated branch.
      #
      # block - A block evaluated against the new Parallel class in which
      #         branches are declared.
      # before: - An optional Interactor class already present in the
      #           organized list before which the group should be inserted. By
      #           default the group is appended after the current steps.
      #
      # Examples
      #
      #   class ReviewOrganizer
      #     include Interactor::Organizer
      #
      #     organize LoadApplication, ArchiveApplication
      #
      #     parallel(before: ArchiveApplication) do
      #       branch :source_review,
      #              inputs: [:application],
      #              outputs: [:source_checks],
      #              organize: [VerifySources]
      #
      #       branch :material_list,
      #              inputs: [:application],
      #              outputs: [:materials],
      #              organize: [CompileMaterials]
      #     end
      #   end
      #
      # Returns the generated Interactor::Parallel class.
      def parallel(before: nil, &block)
        group = Class.new.send(:include, Interactor::Parallel)
        group.class_eval(&block) if block
        if before && (index = organized.index(before))
          organized.insert(index, group)
        else
          organized << group
        end
        group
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
          interactor.call!(context)
        end
      end
    end
  end
end
