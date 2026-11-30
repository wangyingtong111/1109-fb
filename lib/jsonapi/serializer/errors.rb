# frozen_string_literal: true

module JSONAPI
  module Serializer
    class Error < StandardError; end

    class UnsupportedIncludeError < Error
      attr_reader :include_item, :klass

      def initialize(include_item, klass)
        super()
        @include_item = include_item
        @klass = klass
      end

      def message
        "#{include_item} is not specified as a relationship on #{klass}"
      end
    end

    # Raised when two distinct records of the same type declare the same
    # document-local identifier (`lid`) within a single JSON:API document.
    class LidConflictError < Error
      attr_reader :lid, :record_type

      def initialize(lid, record_type)
        super()
        @lid = lid
        @record_type = record_type
      end

      def message
        "local identifier '#{lid}' is already declared by another " \
          "#{record_type} record in this document"
      end
    end
  end
end
