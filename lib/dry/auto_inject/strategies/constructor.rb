# frozen_string_literal: true

require "dry/auto_inject/diagnostics"

module Dry
  module AutoInject
    class Strategies
      class Constructor < ::Module
        ClassMethods = ::Class.new(::Module)
        InstanceMethods = ::Class.new(::Module)

        attr_reader :container
        attr_reader :dependency_map
        attr_reader :instance_mod
        attr_reader :class_mod

        def initialize(container, *dependency_names, isolated: false)
          super()
          @container = container
          @isolated = isolated
          @dependency_map = DependencyMap.new(*dependency_names, isolated: isolated)
          @instance_mod = InstanceMethods.new
          @class_mod = ClassMethods.new
          @owner_class = nil
        end

        # @api private
        def isolated? = @isolated

        # The class that included this declaration; used for diagnostics.
        #
        # @api private
        attr_accessor :owner_class

        def included(klass)
          @owner_class = klass

          define_readers

          define_new
          define_initialize(klass)

          klass.send(:include, instance_mod)
          klass.extend(class_mod)

          super
        end

        private

        def define_readers
          if dependency_map.isolated?
            define_isolated_readers
            return self
          end

          readers = dependency_map.names.map { ":#{_1}" }
          instance_mod.class_eval <<-RUBY, __FILE__, __LINE__ + 1
            attr_reader #{readers.join(", ")} # attr_reader :dep1, :dep2
          RUBY
          self
        end

        # Isolated declarations expose the same public alias names, but each
        # reader is backed by this declaration's own private slot rather than
        # the shared `@<alias>` member that an ancestor declaration may also
        # occupy.
        def define_isolated_readers
          dependency_map.names.each do |name|
            ivar = dependency_map.isolated_ivar(name)
            instance_mod.define_method(name) { instance_variable_get(ivar) }
          end
          self
        end

        # Resolve one registry identifier through the configured container,
        # attributing any failure to this declaration.
        def resolve_dependency(container, identifier, _name)
          Diagnostics.resolve(container, identifier, dependency_map.declaration_label(@owner_class))
        end

        def declaration_label
          dependency_map.declaration_label(@owner_class)
        end

        def define_new
          raise NotImplementedError, "must be implemented by a subclass"
        end

        def define_initialize(_klass)
          raise NotImplementedError, "must be implemented by a subclass"
        end
      end
    end
  end
end
