require 'declarative/definitions'
require 'representable/pipeline'

module Representable
  autoload :Option, 'representable/option'

  # Stores Definitions from ::property. It preserves the adding order (1.9+).
  # Same-named properties get overridden, just like in a Hash.
  #
  # Overwrite definition_class if you need a custom Definition object (helpful when using
  # representable in other gems).
  class Config < ::Declarative::Definitions
    FILTER_OPTIONS = [:parse_filter, :render_filter].freeze

    def initialize(*)
      super
      @wrap = nil
    end

    # A filter-only redefinition updates the existing filter chains without
    # replacing the property's other configuration. This keeps the order of
    # inherited steps and lets sibling definitions continue using their own
    # copies.
    def add(name, options={}, &block)
      options = options.dup

      if (parent = get(name)) && filter_update?(options)
        options = parent.merge(options)
        options.delete(:inherit)
      elsif filter_update?(options, include_steps: false)
        validate_filter_update_without_parent!(name, options)
      elsif block.nil? && filter_patch?(name, options)
        options = get(name).merge(options)
        options.delete(:inherit)
      end

      super
    end

    def remove(name)
      delete(name.to_s)
    end

    def options # FIXME: this is not inherited.
      @options ||= {}
    end

    def wrap=(value)
      value = value.to_s if value.is_a?(Symbol)
      @wrap = ::Representable::Option(value)
    end

    # Computes the wrap string or returns false.
    def wrap_for(represented, options = {}, &block)
      return unless @wrap

      value = @wrap.(exec_context: represented, keyword_arguments: options.to_hash)

      return value if value != true

      infer_name_for(represented.class.name)
    end

  private
    def filter_patch?(name, options)
      return false unless get(name)
      return false unless options.keys.any? { |key| FILTER_OPTIONS.include?(key) }

      internal_keys = [:_defaults, :_base, :_nested_builder, :_features, :inherit]
      property_keys = options.keys - internal_keys - FILTER_OPTIONS

      property_keys.empty?
    end

    def filter_update?(options, include_steps: true)
      FILTER_OPTIONS.any? do |key|
        next false unless options.key?(key)

        operations = Representable::Pipeline.operations_for(options[key])
        operations.any? do |operation|
          operation.is_a?(Representable::Pipeline::Replace) ||
            operation.is_a?(Representable::Pipeline::Delete) ||
            operation.is_a?(Representable::Pipeline::Append) ||
            (include_steps && operation.is_a?(Representable::Pipeline::Step))
        end
      end
    end

    def validate_filter_update_without_parent!(name, options)
      key = FILTER_OPTIONS.find { |filter| options.key?(filter) }

      raise Representable::Pipeline::StepNotFound,
        "Representable: :#{key} for property #{name.to_s.inspect} has no inherited pipeline to update."
    end

    def infer_name_for(name)
      name.to_s.split('::').last.
       gsub(/([A-Z]+)([A-Z][a-z])/,'\1_\2').
       gsub(/([a-z\d])([A-Z])/,'\1_\2').
       downcase
    end
  end
end
