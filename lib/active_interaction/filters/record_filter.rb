# frozen_string_literal: true

module ActiveInteraction
  class Base # rubocop:disable Lint/EmptyClass
    # @!method self.record(*attributes, options = {})
    #   Creates accessors for the attributes and ensures that values passed to
    #     the attributes are the correct class. Blank strings passed in will be
    #     treated as `nil` and the `finder` will not be called.

    #
    #   @!macro filter_method_params
    #   @option options [Class, String, Symbol] :class (use the attribute name)
    #     Class name used to ensure the value.
    #   @option options [Symbol, #call] :finder A symbol specifying the name of
    #     a class method of `:class` that is called when a new value is
    #     assigned to the object. A callable can be used instead. The finder is
    #     passed the single value that is used in the assignment and is only
    #     called if the new value is not an instance of `:class`. Any returned
    #     value that is not the correct class will be treated as invalid.
    #   @option options [Hash{Class => Symbol}] :errors Maps finder exceptions
    #     to validation error types. Exceptions that are not mapped keep the
    #     existing invalid-type behavior unless `:propagate` is `true`.
    #   @option options [Symbol, Proc] :not_found Overrides the error type used
    #     when the finder returns `nil`.
    #   @option options [Symbol, Proc] :invalid Overrides the error type used
    #     when the finder returns a value of the wrong class.
    #   @option options [Boolean] :propagate Re-raises finder exceptions that
    #     are not handled by the configured error mapping.
    #
    #   Successful lookups are reused inside one interaction instance when the
    #   value, class, finder, and any additional lookup options are the same.
    #   Failed lookups are not cached, so a temporary failure can be retried.
    #
    #   @example
    #     record :account
    #   @example
    #     record :account, class: User
  end

  # @private
  class RecordFilter < Filter
    register :record

    DEFAULT_ERROR = :invalid_type
    CACHE_IVAR = :@_interaction_record_filter_cache
    CACHE_MISS = Object.new.freeze
    CACHE_OPTIONS = %i[
      class default desc error error_mapping errors error_types finder
      finder_error invalid not_found on_error propagate raise raise_errors
      rescue_errors
    ].freeze
    MAPPING_OPTIONS = %i[
      error error_mapping errors error_types finder_error on_error rescue_errors
    ].freeze
    CATCH_ALL_OPTIONS = %i[error finder_error on_error].freeze

    private_constant :CACHE_IVAR, :CACHE_MISS, :CACHE_OPTIONS,
      :MAPPING_OPTIONS, :CATCH_ALL_OPTIONS

    private

    def klass
      klass_name = options.fetch(:class, name).to_s.camelize
      Object.const_get(klass_name)
    rescue NameError
      raise InvalidNameError, "class #{klass_name.inspect} does not exist"
    end

    def matches?(value)
      value.class <= klass
    rescue NoMethodError
      false
    end

    def convert(value)
      return [nil, nil] if blank_string?(value)

      convert_with_lookup(value, nil)
    end

    def convert_with_context(value, context)
      return [nil, nil] if blank_string?(value)

      convert_with_lookup(value, context)
    end

    # rubocop:disable Metrics/AbcSize, Metrics/CyclomaticComplexity, Metrics/MethodLength
    def convert_with_lookup(value, context)
      finder = options.fetch(:finder, :find)
      key = lookup_key(value, finder)
      cached = cached_lookup(context, key)

      return [cached, nil] unless cached.equal?(CACHE_MISS)

      result =
        begin
          find(klass, value, finder, context)
        rescue StandardError => e
          return [value, failure_for_exception(e, value, context)]
        end

      if result.is_a?(Filter::Error)
        [value, result]
      elsif result.is_a?(Input)
        [result.value, result.errors.first]
      elsif matches?(result)
        store_lookup(context, key, result)
        [result, nil]
      elsif result.is_a?(Exception)
        [value, failure_for_exception(result, value, context)]
      elsif result.is_a?(Array) && result.size == 2 && failure_result?(result.last)
        [result.first, failure_result(result.last)]
      elsif result.nil?
        [value, failure_for(:not_found, value, nil, context)]
      else
        [value, failure_for(:invalid, result, nil, context)]
      end
    end
    # rubocop:enable Metrics/AbcSize, Metrics/CyclomaticComplexity, Metrics/MethodLength

    def blank_string?(value)
      value.is_a?(String) && value.blank?
    rescue NoMethodError # BasicObject
      false
    end

    def find(klass, value, finder, context)
      return invoke_finder(finder, value, context) if finder.respond_to?(:call)

      klass.public_send(finder, value)
    end

    def lookup_key(value, finder)
      [klass, finder, cache_options, value]
    end

    def cache_options
      options.each_with_object({}) do |(key, value), result|
        result[key] = value unless CACHE_OPTIONS.include?(key)
      end
    end

    def cached_lookup(context, key)
      return CACHE_MISS unless context
      return CACHE_MISS unless context.instance_variable_defined?(CACHE_IVAR)

      context.instance_variable_get(CACHE_IVAR).fetch(key, CACHE_MISS)
    end

    def store_lookup(context, key, value)
      return unless context

      cache =
        if context.instance_variable_defined?(CACHE_IVAR)
          context.instance_variable_get(CACHE_IVAR)
        else
          context.instance_variable_set(CACHE_IVAR, {})
        end

      cache[key] = value
    end

    def failure_for_exception(error, value, context)
      handler = mapped_handler(error)
      return failure_for_handler(handler, value, error, context) if handler

      catch_all = catch_all_handler
      return failure_for_handler(catch_all, value, error, context) if catch_all

      classification = exception_classification(error)
      return Filter::Error.new(self, classification) if classification

      raise error if propagate_errors?

      Filter::Error.new(self, DEFAULT_ERROR)
    end

    def failure_result?(value)
      value.is_a?(Filter::Error) || value.is_a?(Exception)
    end

    def failure_result(value)
      return value if value.is_a?(Filter::Error)

      failure_for_exception(value, nil, nil)
    end

    def exception_classification(error)
      %i[error_type error_classification validation_error_type].each do |method|
        next unless error.respond_to?(method)

        classification = error.public_send(method)
        return classification if classification
      end

      nil
    end

    def failure_for(kind, value, exception, context)
      handler = options[kind]
      handler = catch_all_handler unless handler

      return Filter::Error.new(self, DEFAULT_ERROR) unless handler

      failure_for_handler(handler, value, exception, context)
    end

    def failure_for_handler(handler, value, exception, context)
      result = invoke(handler, value, context, exception)

      case result
      when Filter::Error
        result
      when Input
        result.errors.first || Filter::Error.new(self, DEFAULT_ERROR)
      when Exception
        raise result
      when nil
        Filter::Error.new(self, DEFAULT_ERROR)
      else
        Filter::Error.new(self, result)
      end
    end

    def mapped_handler(error)
      exception_mapping.each do |matcher, handler|
        return handler if exception_handled_by?(matcher, error)
      end

      nil
    end

    def exception_mapping
      MAPPING_OPTIONS.each_with_object({}) do |key, result|
        mapping = options[key]
        result.merge!(mapping) if mapping.is_a?(Hash)
      end
    end

    def exception_handled_by?(matcher, error)
      case matcher
      when Class
        error.is_a?(matcher)
      when Array
        matcher.any? { |item| exception_handled_by?(item, error) }
      when String
        error.class.name == matcher
      else
        false
      end
    end

    def catch_all_handler
      CATCH_ALL_OPTIONS.each do |key|
        handler = options[key]
        return handler if handler && !handler.is_a?(Hash)
      end

      MAPPING_OPTIONS.each do |key|
        handler = options[key]
        return handler if handler && !handler.is_a?(Hash)
      end

      nil
    end

    def propagate_errors?
      options.fetch(:propagate, options.fetch(:raise_errors, options.fetch(:raise, false)))
    end

    def invoke(callable, value, context, exception = nil)
      return callable unless callable.respond_to?(:call)

      case callable.arity
      when 0
        callable.call
      when 1
        callable.call(exception)
      when 2
        callable.call(exception, value)
      when 3
        callable.call(exception, value, context)
      else
        callable.call(exception, value, context, self)
      end
    end

    def invoke_finder(callable, value, context)
      case callable.arity
      when 0
        callable.call
      when 1
        callable.call(value)
      when 2
        callable.call(value, context)
      else
        callable.call(value, context, self)
      end
    end
  end
end
