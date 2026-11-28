# frozen_string_literal: true

module Grape
  module Util
    # Parameter readers that apply the per-scope overrides recorded by
    # +params ... override: true+. Included by InheritableSetting; the methods
    # walk the same parent chain as the plain stack readers they replace.
    module ParameterOverrideSetting
      # Validator instances registered by +params+ and +contract+ blocks,
      # outermost scope first. Record them with #add_validation; the backing
      # store is an internal detail.
      def validations
        all = stacked(:validations)
        overrides = latest_parameter_overrides
        return all if overrides.empty?

        kept = overrides.each_value.flat_map(&:validators)
        all.select do |validator|
          kept.include?(validator) ||
            validator.parameter_paths.none? { |path| overrides.key?(path) }
        end
      end

      # Declared-params entries registered by +params+ blocks, one Array per
      # scope, outermost scope first. Record them with #add_declared_params;
      # the backing store is an internal detail.
      def declared_params
        all = stacked(:declared_params)
        overrides = latest_parameter_overrides
        return all if overrides.empty?

        kept = overrides.each_value.flat_map(&:declared_params)
        filter_declared_params(all, overrides.keys, kept)
      end

      # Param documentation recorded by +params+ blocks (see
      # Validations::ParamsDocumentation) as one attribute-name => details
      # Hash per scope, deep-merged on read; nil when nothing is documented.
      # Record entries with #add_params_documentation; the backing store is
      # an internal detail.
      def params_documentation
        all = stacked(:params)
        overrides = latest_parameter_overrides
        return namespace_stackable_with_hash(:params) if overrides.empty?

        overridden_keys = overrides.keys.map { |path| Validations::ParameterOverride.documentation_key(path) }
        documented = documentation_without(all, overridden_keys)
        overrides.each_value { |override| documented.deep_merge!(override.documentation) }
        documented.presence
      end

      # Parameter declarations that replace an earlier declaration of the same
      # path, outermost scope first. Record one with #add_parameter_override;
      # the backing store is an internal detail.
      def parameter_overrides
        stacked(:parameter_overrides)
      end

      def add_parameter_override(override)
        own = @stackable_values&.[](:parameter_overrides)
        if own&.any? { |existing| existing.target == override.target }
          raise ArgumentError,
                "conflicting parameter override for `#{override.target.join('.')}` in the same scope"
        end

        stack(:parameter_overrides, override)
      end

      # Fold a mounting parent scope's accumulated validations and declared
      # params into this endpoint copy's per-route snapshots (see
      # Endpoint#inherit_settings). Both are appended, so the parent's entries
      # follow the ones already seeded from the surrounding scopes.
      def inherit_route_params(parent)
        parent_validations = parent.validations
        parent_declared_params = parent.declared_params
        overrides = latest_parameter_overrides
        unless overrides.empty?
          parent_validations = without_overridden_validations(parent_validations, overrides)
          parent_declared_params = filter_declared_params(parent_declared_params, overrides.keys, [])
        end

        route_validations.concat(parent_validations) unless parent_validations.empty?

        route_declared_params.concat(parent_declared_params.flatten) unless parent_declared_params.empty?
      end

      private

      def documentation_without(scopes, excluded_keys)
        scopes.each_with_object({}) do |scope_docs, result|
          scope_docs.each do |key, details|
            result.deep_merge!(key => details) unless excluded_keys.include?(key)
          end
        end
      end

      def without_overridden_validations(validators, overrides)
        validators.reject do |validator|
          validator.parameter_paths.any? { |path| overrides.key?(path) }
        end
      end

      # One record per overridden path, the innermost declaration winning.
      def latest_parameter_overrides
        parameter_overrides.to_h { |override| [override.target, override] }
      end

      def filter_declared_params(declared, targets, kept)
        declared.filter_map { |entry| filter_declared_entry(entry, targets, kept) }
      end

      def filter_declared_entry(entry, targets, kept)
        return filter_declared_params(entry, targets, kept) if entry.is_a?(Array)
        return entry unless entry.is_a?(Validations::ParamsScope::Attr)

        filter_declared_attr(entry, targets, kept)
      end

      def filter_declared_attr(entry, targets, kept)
        path = entry.parameter_path
        return entry if targets.include?(path) && kept.include?(entry)
        return if targets.include?(path) && !entry.key.is_a?(Hash)
        return entry unless entry.key.is_a?(Hash)

        children = entry.key.transform_values { |value| filter_declared_params(value, targets, kept) }
        Validations::ParamsScope::Attr.new(children, entry.scope)
      end
    end
  end
end
