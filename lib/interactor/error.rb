module Interactor
  # Internal: Error raised during Interactor::Context failure. The error stores
  # a copy of the failed context for debugging purposes.
  class Failure < StandardError
    # Internal: Gets the Interactor::Context of the Interactor::Failure
    # instance.
    attr_reader :context

    # Internal: Initialize an Interactor::Failure.
    #
    # context - An Interactor::Context to be stored within the
    #           Interactor::Failure instance. (default: nil)
    #
    # Examples
    #
    #   Interactor::Failure.new
    #   # => #<Interactor::Failure: Interactor::Failure>
    #
    #   context = Interactor::Context.new(foo: "bar")
    #   # => #<Interactor::Context foo="bar">
    #   Interactor::Failure.new(context)
    #   # => #<Interactor::Failure: #<Interactor::Context foo="bar">>
    #
    #   raise Interactor::Failure, context
    #   # => Interactor::Failure: #<Interactor::Context foo="bar">
    def initialize(context = nil)
      @context = context
      super
    end
  end

  # Public: Base class for errors raised while validating the declarations of
  # an Interactor::Organizer before any organized interactor is invoked.
  class FlowError < StandardError
  end

  # Public: Raised when a declared step depends on a declaration name that was
  # never declared by the organizer.
  class MissingDependency < FlowError
  end

  # Public: Raised when the declared dependencies form a cycle.
  class CircularDependency < FlowError
  end

  # Public: Raised when two declared steps share the same declaration name.
  class DuplicateDeclaration < FlowError
  end
end
