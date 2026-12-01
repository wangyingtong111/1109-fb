# frozen_string_literal: true

require 'active_support/inflector'

module ActiveInteraction
  class Filter
    # A validation error that occurs while processing the filter.
    class Error
      # @private
      # @param filter [Filter] The filter the error occurred on.
      # @param type [Symbol] The error type.
      # @param name [Symbol, nil] The attribute name (may include an index).
      # @param options [Hash] Extra options forwarded to the ActiveModel error.
      #   Candidate dispatch stores the originating `:source`, `:role`, `:rule`
      #   and `:index` here. The positional `name`/`type` contract is
      #   unchanged for existing callers.
      def initialize(filter, type, name: nil, **options)
        @filter = filter
        @name = name || filter.name
        @type = type

        @options = options.dup
        return unless type == :invalid_type && !@options.key?(:type)

        @options[:type] = I18n.translate("#{Base.i18n_scope}.types.#{filter.class.slug}")
      end

      # The filter the error occured on.
      #
      # @return [ActiveInteraction::Filter]
      attr_reader :filter

      # The name of the error.
      #
      # @return [Symbol]
      attr_reader :name

      # Options passed to the error for error message creation.
      #
      # @return [Hash]
      attr_reader :options

      # The type of error.
      #
      # @return [Symbol]
      attr_reader :type

      # The business rule/source that produced the error when candidate
      # dispatch was used (`:explicit`, `:group_default` or `:shape`).
      #
      # @return [Symbol, nil]
      def source
        @options[:source]
      end
    end
  end
end
