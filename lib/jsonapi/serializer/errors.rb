# frozen_string_literal: true

module JSONAPI
  module Serializer
    class Error < ArgumentError; end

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

    class KeyCollisionError < Error
      attr_reader :serializer, :key, :existing, :conflicting

      def initialize(serializer:, key:, existing:, conflicting:)
        @serializer = serializer
        @key = key
        @existing = existing
        @conflicting = conflicting
        super(
          "#{serializer}: #{conflicting} generates public key #{key.inspect}, " \
          "which conflicts with #{existing}"
        )
      end
    end
  end
end
