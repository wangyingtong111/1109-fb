# frozen_string_literal: true

module Grape
  module DSL
    # Per-scope parameter replacement, included by Parameters so the
    # declaration and expansion code can share it.
    module ParameterOverrides
      # Replace a parameter declared earlier in this scope or inherited from
      # an enclosing one, leaving the other parameters alone. Requiredness is
      # inherited from the declaration being replaced unless +required:+ is
      # given. In a +version+ block, this changes only that version's routes.
      #
      # @example
      #
      #     params do
      #       optional :ref, type: Integer
      #     end
      #
      #     version 'v2' do
      #       params do
      #         override :ref, type: String
      #       end
      #       get { { ref: params[:ref] } }
      #     end
      def override(*attrs, using: nil, except: nil, as: nil, required: nil, **opts, &)
        return redispatch_legacy_options(:override, attrs, { using:, except:, as:, required: }.compact.merge(opts), &) if legacy_options?(attrs)

        names = param_names(attrs)
        required = inherited_required?(names) if required.nil?
        declare(names, opts, required:, using:, except:, as:, override: true, &)
      end

      private

      def expand_named_param(name, named_params, options, override)
        params_block = named_params[name]
        # An API's params are evaluated before it is mounted, and the scope it
        # is mounted in may define the name (see Grape::API.mount_instance).
        # The endpoint raises if it is still missing when it compiles.
        unless params_block
          @api.inheritable_setting.route_setting(:unresolved_named_param, name)
          return
        end

        expand_named_params(params_block, options, override)
      end

      def expand_named_params(params_block, options, override)
        return run_named_params(params_block, options) if override.nil?

        previous = @default_override
        begin
          @default_override = override
          run_named_params(params_block, options)
        ensure
          @default_override = previous
        end
      end

      def run_named_params(params_block, options)
        if options.empty?
          instance_exec(options, &params_block)
        else
          instance_exec(**options, &params_block)
        end
      end

      def apply_override_map(overrides)
        overrides&.each { |name, attrs| override(name, **(attrs || {})) }
      end

      def resolve_override(override, opts, attrs)
        override || opts.delete(:override) || opts.delete(:replace) || opts.delete(:overrides) || default_override?(attrs)
      end

      def default_override?(attrs)
        return true if @default_override == true
        return false unless @default_override.is_a?(Array)

        attrs.any? do |attr|
          name = first_hash_key_or_param(attr)
          @default_override.include?(name) ||
            @default_override.include?(::Grape::Validations::ParameterOverride.documentation_key(full_path + [name]))
        end
      end

      def inherited_required?(attrs)
        documentation = @api.inheritable_setting.params_documentation
        return false unless documentation

        attrs.each do |attr|
          key = ::Grape::Validations::ParameterOverride.documentation_key(full_path + [first_hash_key_or_param(attr)])
          details = documentation[key]
          return details[:required] if details&.key?(:required)
        end

        false
      end

      def register_parameter_overrides(attrs, validators, declared, documentation)
        attrs.each do |attr|
          @api.inheritable_setting.add_parameter_override(
            parameter_override_for(attr, validators, declared, documentation)
          )
        end
      end

      def parameter_override_for(attr, validators, declared, documentation)
        target = (full_path + [first_hash_key_or_param(attr)]).map(&:to_s).freeze
        doc_key = ::Grape::Validations::ParameterOverride.documentation_key(target)
        ::Grape::Validations::ParameterOverride.new(
          target:,
          validators: validators.select { |validator| validator.parameter_paths.include?(target) }.freeze,
          declared_params: matching_declared_params(declared, target),
          documentation: documentation&.key?(doc_key) ? { doc_key => documentation[doc_key] }.freeze : {}.freeze
        )
      end

      def matching_declared_params(declared, target)
        Array(declared).select do |entry|
          entry.is_a?(::Grape::Validations::ParamsScope::Attr) && entry.parameter_path == target
        end.freeze
      end
    end
  end
end
