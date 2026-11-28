require "interactor/context"
require "interactor/error"
require "interactor/hooks"
require "interactor/organizer"

# Public: Interactor methods. Because Interactor is a module, custom Interactor
# classes should include Interactor rather than inherit from it.
#
# Examples
#
#   class MyInteractor
#     include Interactor
#
#     def call
#       puts context.foo
#     end
#   end
module Interactor
  # Internal: Install Interactor's behavior in the given class.
  def self.included(base)
    base.class_eval do
      extend ClassMethods
      include Hooks

      # Public: Gets the Interactor::Context of the Interactor instance.
      attr_reader :context
    end
  end

  # Internal: Interactor class methods.
  module ClassMethods

    # Public: Declare context values that must remain fixed for an instance's
    # rollback. Because every interactor invoked by an organizer shares one
    # Context, values read during "rollback" may have been overwritten by a
    # later interactor. Declaring a key snapshots the current value when the
    # instance is successfully registered, so "rollback" always observes the
    # value that was present when this instance ran.
    #
    # Only the explicitly declared keys are captured; every other value keeps
    # being read live from the shared context during rollback. The shared
    # context itself (including the failure reason and the final business
    # input) is never duplicated.
    #
    # keys - Zero or more Symbol (or String) context keys to pin per instance.
    #
    # Examples
    #
    #   class ReserveQuota
    #     include Interactor
    #
    #     rollback_with :quota_id
    #
    #     def call
    #       context.quota_id = service.reserve
    #     end
    #
    #     def rollback
    #       service.release(rollback_context.quota_id)
    #     end
    #   end
    #
    # Returns nothing.
    def rollback_with(*keys)
      own_rollback_keys.concat(keys.flatten.map(&:to_sym))
      own_rollback_keys.uniq!
    end

    # Internal: An Array of context keys whose values are pinned on each
    # instance when it is registered for rollback.
    # Declarations are inherited: a subclass observes its own keys followed by
    # those declared on its interactor ancestors, without either list mutating
    # the other.
    #
    # Returns an Array of Symbols.
    def rollback_keys
      ancestor = ancestors.drop(1).find { |klass|
        klass.respond_to?(:rollback_keys) &&
          klass.instance_variable_defined?(:@rollback_keys)
      }
      inherited = ancestor ? ancestor.rollback_keys : []
      (inherited + own_rollback_keys).uniq
    end

    # Internal: The context keys declared directly on this class, excluding any
    # inherited declarations.
    #
    # Returns an Array of Symbols.
    def own_rollback_keys
      @rollback_keys ||= []
    end

    # Public: Invoke an Interactor. This is the primary public API method to an
    # interactor.
    #
    # context - A Hash whose key/value pairs are used in initializing a new
    #           Interactor::Context object. An existing Interactor::Context may
    #           also be given. (default: {})
    #
    # Examples
    #
    #   MyInteractor.call(foo: "bar")
    #   # => #<Interactor::Context foo="bar">
    #
    #   MyInteractor.call
    #   # => #<Interactor::Context>
    #
    # Returns the resulting Interactor::Context after manipulation by the
    #   interactor.
    def call(context = {})
      new(context).tap(&:run).context
    end

    # Public: Invoke an Interactor. The "call!" method behaves identically to
    # the "call" method with one notable exception. If the context is failed
    # during invocation of the interactor, the Interactor::Failure is raised.
    #
    # context - A Hash whose key/value pairs are used in initializing a new
    #           Interactor::Context object. An existing Interactor::Context may
    #           also be given. (default: {})
    #
    # Examples
    #
    #   MyInteractor.call!(foo: "bar")
    #   # => #<Interactor::Context foo="bar">
    #
    #   MyInteractor.call!
    #   # => #<Interactor::Context>
    #
    #   MyInteractor.call!(foo: "baz")
    #   # => Interactor::Failure: #<Interactor::Context foo="baz">
    #
    # Returns the resulting Interactor::Context after manipulation by the
    #   interactor.
    # Raises Interactor::Failure if the context is failed.
    def call!(context = {})
      new(context).tap(&:run!).context
    end
  end

  # Internal: Initialize an Interactor.
  #
  # context - A Hash whose key/value pairs are used in initializing the
  #           interactor's context. An existing Interactor::Context may also be
  #           given. (default: {})
  #
  # Examples
  #
  #   MyInteractor.new(foo: "bar")
  #   # => #<MyInteractor @context=#<Interactor::Context foo="bar">>
  #
  #   MyInteractor.new
  #   # => #<MyInteractor @context=#<Interactor::Context>>
  def initialize(context = {})
    @context = Context.build(context)
  end

  # Internal: Invoke an interactor instance along with all defined hooks. The
  # "run" method is used internally by the "call" class method. The following
  # are equivalent:
  #
  #   MyInteractor.call(foo: "bar")
  #   # => #<Interactor::Context foo="bar">
  #
  #   interactor = MyInteractor.new(foo: "bar")
  #   interactor.run
  #   interactor.context
  #   # => #<Interactor::Context foo="bar">
  #
  # After successful invocation of the interactor, the instance is tracked
  # within the context. If the context is failed or any error is raised, the
  # context is rolled back.
  #
  # Returns nothing.
  def run
    run!
  rescue Failure => e
    if context.object_id != e.context.object_id
      raise
    end
  end

  # Internal: Invoke an Interactor instance along with all defined hooks. The
  # "run!" method is used internally by the "call!" class method. The following
  # are equivalent:
  #
  #   MyInteractor.call!(foo: "bar")
  #   # => #<Interactor::Context foo="bar">
  #
  #   interactor = MyInteractor.new(foo: "bar")
  #   interactor.run!
  #   interactor.context
  #   # => #<Interactor::Context foo="bar">
  #
  # After successful invocation of the interactor, the instance is tracked
  # within the context. If the context is failed or any error is raised, the
  # context is rolled back.
  #
  # The "run!" method behaves identically to the "run" method with one notable
  # exception. If the context is failed during invocation of the interactor,
  # the Interactor::Failure is raised.
  #
  # Returns nothing.
  # Raises Interactor::Failure if the context is failed.
  def run!
    with_hooks do
      call
      snapshot_rollback_context
      context.called!(self)
    end
  rescue
    context.rollback!
    raise
  end

  # Public: Invoke an Interactor instance without any hooks, tracking, or
  # rollback. It is expected that the "call" instance method is overwritten for
  # each interactor class.
  #
  # Returns nothing.
  def call
  end

  # Public: Reverse prior invocation of an Interactor instance. Any interactor
  # class that requires undoing upon downstream failure is expected to overwrite
  # the "rollback" instance method.
  #
  # Returns nothing.
  def rollback
  end

  # Public: Gets the context values fixed for this instance at the moment it
  # was registered for rollback. Only keys declared through the class-level
  # "rollback_with" are present. Mutable values (Arrays and Hashes) are
  # duplicated, so later mutating the original object cannot change what
  # rollback observes. Keys that were not present when the instance ran are
  # simply omitted.
  #
  # Returns an Interactor::Context containing the pinned values.
  def rollback_context
    @rollback_context ||= Context.new
  end

  private

  # Internal: Capture the declared context values as they exist when this
  # instance is registered for rollback.
  #
  # Returns nothing.
  def snapshot_rollback_context
    snapshot = self.class.rollback_keys.each_with_object({}) { |key, values|
      next unless context.respond_to?(key)

      values[key] = copy_rollback_value(context.public_send(key))
    }
    @rollback_context = Context.new(snapshot)
  end

  # Internal: Duplicate mutable snapshot values so callers cannot swap the
  # pinned data by mutating the objects they passed into the context.
  #
  # value - The context value being captured.
  #
  # Returns the value itself for immutable objects or a duplicate otherwise.
  def copy_rollback_value(value)
    case value
    when Array, Hash
      value.dup
    else
      value
    end
  end
end
