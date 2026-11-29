# frozen_string_literal: true

module Grape
  module Validations
    module Validators
      class ValuesValidator < Base
        default_message_key :values

        def initialize(attrs, options, required, scope, opts)
          super
          @dependent = DependentValues.build(options)
          return if @dependent

          values = option_value

          # Zero-arity procs return a collection per-request (e.g. DB-backed lists).
          # Non-zero-arity procs are per-element predicates, called directly at validation time.
          # Anything else is the collection itself, held as it came rather than
          # behind a lambda that would only hand it back.
          if values.is_a?(Proc)
            @values_call = values
            @values_is_predicate = !values.arity.zero?
          else
            @values = values
            @values_is_predicate = false
          end
        end

        def validate_param!(attr_name, params)
          val = scrub(params[attr_name])

          return if val.nil? && !required?
          return if blank_and_allowed?(val)
          return if @dependent ? dependent_values_match?(val, attr_name, params) : check_values?(val, attr_name, params)

          validation_error!(attr_name)
        end

        private

        # +false+ is a value: AS's +blank?+ says otherwise.
        def blank_and_allowed?(val)
          val != false && val.blank? && allow_blank?
        end

        def check_values?(val, attr_name, params)
          param_array = param_array(val)
          return predicate_holds?(param_array, attr_name, @values_call, params) if @values_is_predicate

          values = @values_call ? @values_call.call : @values
          collection_holds?(param_array, values)
        end

        def dependent_values_match?(val, attr_name, params)
          state, rule, dependency_value = @dependent.selection(params)

          case state
          when :missing
            validation_error!(@dependent.dependency, translate(:presence))
          when :not_found
            false
          else
            dependent_rule_holds?(param_array(val), attr_name, rule, dependency_value, params)
          end
        end

        def dependent_rule_holds?(param_array, attr_name, rule, dependency_value, params)
          return collection_holds?(param_array, rule.call) if rule.is_a?(Proc) && rule.arity.zero?
          return predicate_holds?(param_array, attr_name, rule, dependency_value, params) if rule.is_a?(Proc)

          collection_holds?(param_array, rule)
        end

        def param_array(val)
          val.nil? ? [nil] : Array.wrap(val)
        end

        def collection_holds?(param_array, values)
          return true if values.nil?
          return false unless values.respond_to?(:include?)

          param_array.all? { |param| values.include?(param) }
        end

        def predicate_holds?(param_array, attr_name, predicate, *context)
          param_array.all? do |param|
            if predicate.arity > 1
              predicate.call(param, *context.first(predicate.arity - 1))
            else
              predicate.call(param)
            end
          end
        rescue StandardError => e
          warn "Error '#{e}' raised while validating attribute '#{attr_name}'"
          false
        end
      end
    end
  end
end
