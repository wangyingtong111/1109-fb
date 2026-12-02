# frozen_string_literal: true

module Dry
  class Struct
    # Raised when given input doesn't conform schema and constructor type
    Error = Class.new(::Dry::Types::CoercionError)

    # Raised when a changeset assigns incompatible values to attributes
    # linked as aliases of the same identity (see ClassInterface#link_attributes)
    class ConflictingAliasesError < Error
      # @return [Array<Array<Array<Symbol>>>] groups of conflicting attribute paths
      attr_reader :conflicts

      # @param [Class] klass struct class the changeset was applied to
      # @param [Array<Array<Array<Symbol>>>] conflicts groups of conflicting paths
      def initialize(klass, conflicts)
        @conflicts = conflicts
        details = conflicts
                  .map { |group| group.map { |path| path.join(".") }.join(" vs ") }
                  .join(", ")
        super("[#{klass}.new] conflicting values for aliased attributes: #{details}")
      end
    end

    # Raised when defining duplicate attributes
    class RepeatedAttributeError < ::ArgumentError
      # @param [Symbol] key
      #   attribute name that is the same as previously defined one
      def initialize(key)
        super("Attribute :#{key} has already been defined")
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
