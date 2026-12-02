# frozen_string_literal: true

module Dry
  class Struct
    # Raised when given input doesn't conform schema and constructor type
    Error = Class.new(::Dry::Types::CoercionError)

    # Raised when defining duplicate attributes
    class RepeatedAttributeError < ::ArgumentError
      # @return [Symbol] name of the duplicated attribute
      attr_reader :key

      # @param [Symbol] key
      #   attribute name that is the same as previously defined one
      # @param [Dry::Struct, nil] source
      #   struct the attribute was originally projected from
      def initialize(key, source: nil)
        @key = key
        message = +"Attribute :#{key} has already been defined"
        message << " (projected from #{source})" if source
        super(message)
      end
    end

    # Raised when a projection references attributes the source struct
    # doesn't define
    class ProjectionError < ::ArgumentError
      # @param [Array<Symbol>] keys
      #   attribute names missing on the source struct
      # @param [Dry::Struct] source
      #   struct the projection was generated from
      def initialize(keys, source)
        list = keys.map { |key| ":#{key}" }.join(", ")
        super("Cannot project #{list}: not defined on #{source}")
      end
    end

    # Raised when a struct doesn't have an attribute
    class MissingAttributeError < ::KeyError
      def initialize(attribute:, klass:)
        super("Missing attribute: #{attribute.inspect} on #{klass}")
      end
    end

    # When struct class stored in ast was garbage collected because no alive objects exists
    # This shouldn't happen in a working application
    class RecycledStructError < ::RuntimeError
      def initialize
        super("Reference to struct class was garbage collected")
      end
    end
  end
end
