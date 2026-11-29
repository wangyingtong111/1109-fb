# frozen_string_literal: true

module Grape
  module Validations
    module Validators
      class MultipleParamsBase < Base
        def initialize(attrs, options, required, scope, opts)
          super
          @group = @attrs.uniq.freeze
          @source_input = options_key?(:source) && options[:source]
          ParamScopeTracker.track_defaults! if @source_input
        end

        # Group rules check their attributes together, so they cannot take
        # Base's per-attribute fast paths (@direct / @direct_elements).
        def validate!(params)
          validate_iterated!(params)
        end

        private

        attr_reader :group

        def validate_element_attributes(element, array_errors)
          begin
            validate_params!(element)
          rescue Grape::Exceptions::Validation => e
            (array_errors ||= []) << e
          end
          array_errors
        end

        def present_attrs(params)
          return [] unless hash_like?(params)

          tracker = ParamScopeTracker.current if @source_input
          group.select do |name|
            params.key?(name) && !tracker&.defaulted_key?(params, name)
          end
        end

        def full_names(names) = names.map { |name| scope.full_name(name) }

        def all_keys = full_names(group)
      end
    end
  end
end
