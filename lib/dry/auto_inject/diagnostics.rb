# frozen_string_literal: true

module Dry
  module AutoInject
    # Declaration-aware provider resolution.
    #
    # When a provider (the container entry for a registry identifier) raises,
    # the error is re-raised with the same exception class but a message that
    # names the AutoInject declaration which requested the lookup. This lets
    # diagnostics tell apart two declarations that happen to share a public
    # alias (for example a parent's `repo` and an isolated child's `repo`).
    #
    # Errors raised by Ruby while actually constructing the object (such as
    # `ArgumentError` from an incompatible initializer) are never routed
    # through this helper, so their original type is preserved.
    #
    # @api private
    module Diagnostics
      module_function

      def resolve(container, identifier, label)
        container[identifier]
      rescue StandardError => error
        raise annotate(error, identifier, label)
      end

      def annotate(error, identifier, label)
        message = "#{label}: provider for registry id #{identifier.inspect} failed: #{error.message}"
        annotated =
          begin
            error.class.new(message)
          rescue StandardError
            # Some exception subclasses require extra constructor arguments;
            # enrich the original error in place and re-raise it unchanged in
            # class and backtrace.
            error.define_singleton_method(:message) { message }
            error
          end
        if annotated != error && annotated.respond_to?(:set_backtrace) && error.backtrace
          annotated.set_backtrace(error.backtrace)
        end
        annotated
      end
    end
  end
end
