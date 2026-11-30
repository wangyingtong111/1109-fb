# frozen_string_literal: true

module ActiveModel
  module Type
    class Registry # :nodoc:
      def initialize(parent = nil, strict: false)
        @parent = parent
        @strict = strict
        @registrations = {}
      end

      def initialize_copy(other)
        @parent = other.instance_variable_get(:@parent)
        @strict = other.instance_variable_get(:@strict)
        @registrations = @registrations.dup
        super
      end

      def register(type_name, klass = nil, &block)
        if frozen?
          raise FrozenError, "can't modify frozen #{self.class}"
        end

        if strict? && registered_locally?(type_name)
          raise Registry::Conflict, "Type #{type_name.inspect} was already registered for this registry"
        end

        block ||= proc { |_, *args, **kwargs| klass.new(*args, **kwargs) }
        registrations[type_name] = block
      end

      def lookup(symbol, ...)
        registration = registrations[symbol]

        if registration
          registration.call(symbol, ...)
        elsif parent
          parent.lookup(symbol, ...)
        else
          raise ArgumentError, "Unknown type #{symbol.inspect}"
        end
      end

      def registered?(symbol)
        registered_locally?(symbol) || (parent && parent.registered?(symbol))
      end

      # Returns true only when +symbol+ has a mapping in this registry's own
      # layer, ignoring mappings inherited through the parent chain.
      def registered_locally?(symbol)
        registrations.key?(symbol)
      end

      # Resolves +symbol+ against this registry without falling back to any
      # parent registry. Returns nil when nothing is registered locally.
      def lookup_local(symbol, ...)
        registration = registrations[symbol]
        registration&.call(symbol, ...)
      end

      def freeze
        registrations.freeze
        super
      end

      private
        attr_reader :registrations
        attr_reader :parent

        def strict?
          @strict
        end
    end

    class Registry::Conflict < StandardError # :nodoc:
    end
  end
end
