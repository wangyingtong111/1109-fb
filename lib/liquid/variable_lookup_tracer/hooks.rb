# frozen_string_literal: true

module Liquid
  # Render-time integration for {VariableLookupTracer}. Hooks are only active
  # when a tracer is attached to the context, so ordinary renders are unchanged.
  module VariableLookupTracerHooks
    module ContextHook
      attr_accessor :variable_lookup_tracer

      # Keep the tracer attached across isolated sub-contexts, e.g. those
      # created by the `render` tag, so a single render is recorded end to end.
      def new_isolated_subcontext
        subcontext = super
        subcontext.variable_lookup_tracer = variable_lookup_tracer
        subcontext
      end
    end
    Context.prepend(ContextHook)

    module VariableLookupHook
      def evaluate(context)
        tracer = context.variable_lookup_tracer
        return super unless tracer

        traced_evaluate(context, tracer)
      end

      private

      def traced_evaluate(context, tracer)
        event = tracer.start_lookup(self, context)

        name = context.evaluate(@name)
        # `self` resolves through a SelfDrop rather than an environment key, so
        # it is defined even though no scope/environment carries that name.
        base_found = name == Liquid::Expression::SELF || context.variable_defined?(name)
        object = resolve_base(context, name, base_found)
        tracer.record_base(event, name, base_found, object)
        unless base_found
          return nil unless context.strict_variables

          raise Liquid::UndefinedVariable, "undefined variable #{name}"
        end

        # Mirror VariableLookup#evaluate: a missing base in lax mode resolves
        # to nil and the remaining segments are still walked against nil.
        @lookups.each_index do |i|
          key = context.evaluate(@lookups[i])
          key = Liquid::Utils.to_liquid_value(key)
          dynamic = dynamic_segment?(@lookups[i])

          found = object.respond_to?(:[]) &&
            ((object.respond_to?(:key?) && object.key?(key)) ||
             (object.respond_to?(:fetch) && key.is_a?(Integer)))

          if found
            value = context.lookup_and_evaluate(object, key).to_liquid
            tracer.record_key(event, key, true, value, dynamic: dynamic)
            object = value
          elsif lookup_command?(i) && object.respond_to?(key)
            value = object.send(key).to_liquid
            tracer.record_command(event, key, value)
            object = value
          elsif lookup_command?(i) && object.is_a?(String) && (key == 'first' || key == 'last')
            value = key == 'first' ? (object[0] || '') : (object[-1] || '')
            tracer.record_command(event, key, value)
            object = value
          else
            tracer.record_key(event, key, false, nil, dynamic: dynamic)
            return nil unless context.strict_variables

            raise Liquid::UndefinedVariable, "undefined variable #{key}"
          end

          object.context = context if object.respond_to?(:context=)
        end

        object
      end

      def dynamic_segment?(segment)
        segment.is_a?(VariableLookup) || segment.is_a?(RangeLookup)
      end

      # Resolves the base object without letting strict-mode lookup errors escape
      # before the missing base has been recorded.
      def resolve_base(context, name, base_found)
        return context.find_variable(name) if base_found || !context.strict_variables

        context.find_variable(name, raise_on_not_found: false)
      end
    end
    VariableLookup.prepend(VariableLookupHook)

    module TemplateHook
      def apply_options_to_context(context, options)
        super
        # Only override when the caller explicitly passes a tracer. Partial
        # renders call this with an empty options hash, which would otherwise
        # wipe out the tracer inherited via the sub-context.
        if options.key?(:variable_lookup_tracer)
          context.variable_lookup_tracer = options[:variable_lookup_tracer]
        end
      end
    end
    Template.prepend(TemplateHook)
  end
end
