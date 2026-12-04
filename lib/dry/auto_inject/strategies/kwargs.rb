# frozen_string_literal: true

module Dry
  module AutoInject
    class Strategies
      # @api private
      class Kwargs < Constructor
        private

        def define_new
          if dependency_map.isolated?
            define_isolated_new
          else
            define_default_new
          end
        end

        def define_default_new
          resolver = method(:resolve_dependency)
          class_mod.class_exec(container, dependency_map, resolver) do |container, dependency_map, resolver|
            map = dependency_map.to_h

            define_method :new do |*args, **kwargs, &block|
              map.each do |name, identifier|
                kwargs[name] = resolver.call(container, identifier, name) unless kwargs.key?(name)
              end

              super(*args, **kwargs, &block)
            end
          end
        end

        # Isolated declarations resolve their own values (honoring an explicit
        # override passed under the public alias) and transport them to the
        # generated initializer through a private per-declaration channel.
        # The public alias keys are removed from the ordinary keyword flow so
        # that ancestor declarations (which may share the alias name) resolve
        # and populate their own contract through the normal `super` chain.
        def define_isolated_new
          map = dependency_map.to_h
          channel_key = dependency_map.isolation_channel_key
          resolver = method(:resolve_dependency)

          class_mod.class_exec(map, channel_key, resolver, container) do |map, channel_key, resolver, container|
            define_method :new do |*args, **kwargs, &block|
              channel = {}

              map.each do |name, identifier|
                if kwargs.key?(name)
                  channel[name] = kwargs.delete(name)
                else
                  channel[name] = resolver.call(container, identifier, name)
                end
              end

              kwargs[channel_key] = channel

              super(*args, **kwargs, &block)
            end
          end
        end

        def define_initialize(klass)
          super_parameters = MethodParameters.of(klass, :initialize).each do |ps|
            # Look upwards past methods that only forward arguments, stopping at the
            # first instance of explicit parameters. So `foo(**kwargs)` is
            # skipped, but `foo(bar:, **kwargs)` is not. `foo(...)` is used by ROM as
            # a delegation pattern, so it is not skipped.
            break ps unless ps.pass_through?
          end

          if dependency_map.isolated?
            define_isolated_initialize(super_parameters)
            return self
          end

          if super_parameters.splat? || super_parameters.sequential_arguments?
            define_initialize_with_splat(super_parameters)
          else
            define_initialize_with_keywords(super_parameters)
          end

          self
        end

        # Generated initializer for an isolated declaration. It stores the
        # declaration's values in its private slots and forwards the remaining
        # keywords untouched through the normal `super` path, so colliding
        # alias keys that were (re)populated by ancestor declarations reach
        # those ancestors exactly as in the non-isolated flow.
        def define_isolated_initialize(super_parameters)
          assign_isolated = method(:assign_isolated_dependencies)
          channel_key = dependency_map.isolation_channel_key

          if super_parameters.splat? || super_parameters.sequential_arguments?
            instance_mod.class_exec(assign_isolated, channel_key) do |assign_isolated, channel_key|
              define_method :initialize do |*args, **__auto_inject_kwargs__, &block|
                channel = __auto_inject_kwargs__.delete(channel_key) || {}
                assign_isolated.call(channel, self)

                super(*args, **__auto_inject_kwargs__, &block)
              end
            end
          else
            instance_mod.class_exec(assign_isolated, channel_key) do |assign_isolated, channel_key|
              define_method :initialize do |**__auto_inject_kwargs__, &block|
                channel = __auto_inject_kwargs__.delete(channel_key) || {}
                assign_isolated.call(channel, self)

                super(**__auto_inject_kwargs__, &block)
              end
            end
          end

          self
        end

        # rubocop:disable Lint/UnderscorePrefixedVariableName
        def define_initialize_with_keywords(super_parameters)
          assign_dependencies = method(:assign_dependencies)
          slice_kwargs = method(:slice_kwargs)

          instance_mod.class_exec do
            # The choice of `__auto_inject_kwargs__` here is intentional, and used
            # by MethodParameters#pass_through? to detect an injected initialize.
            define_method :initialize do |**__auto_inject_kwargs__, &block|
              assign_dependencies.(__auto_inject_kwargs__, self)

              super_kwargs = slice_kwargs.(__auto_inject_kwargs__, super_parameters)

              if super_kwargs.any?
                super(**super_kwargs, &block)
              else
                super(&block)
              end
            end
          end
        end

        def define_initialize_with_splat(super_parameters)
          assign_dependencies = method(:assign_dependencies)
          slice_kwargs = method(:slice_kwargs)

          instance_mod.class_exec do
            define_method :initialize do |*args, **__auto_inject_kwargs__, &block|
              assign_dependencies.(__auto_inject_kwargs__, self)

              if super_parameters.splat?
                super(*args, **__auto_inject_kwargs__, &block)
              else
                super_kwargs = slice_kwargs.(__auto_inject_kwargs__, super_parameters)

                if super_kwargs.any?
                  super(*args, **super_kwargs, &block)
                else
                  super(*args, &block)
                end
              end
            end
          end
        end
        # rubocop:enable Lint/UnderscorePrefixedVariableName

        def assign_dependencies(kwargs, destination)
          dependency_map.names.each do |name|
            # Assign instance variables, but only if the ivar is not
            # previously defined (this improves compatibility with objects
            # initialized in unconventional ways)
            if kwargs.key?(name) || !destination.instance_variable_defined?(:"@#{name}")
              destination.instance_variable_set :"@#{name}", kwargs[name]
            end
          end
        end

        def assign_isolated_dependencies(channel, destination)
          dependency_map.names.each do |name|
            destination.instance_variable_set(
              dependency_map.isolated_ivar(name),
              channel[name]
            )
          end
        end

        def slice_kwargs(kwargs, super_parameters)
          kwargs.select do |key|
            !dependency_map.names.include?(key) || super_parameters.keyword?(key)
          end
        end
      end
    end
  end
end
