# frozen_string_literal: true

require "active_support/core_ext/class/subclasses"
require "active_model/attribute_set"
require "active_model/attribute/user_provided_default"

module ActiveModel
  module AttributeRegistration # :nodoc:
    extend ActiveSupport::Concern

    included do
      @pending_attribute_modifications = []
    end

    module ClassMethods # :nodoc:
      def inherited(base)
        super
        base.instance_variable_set(:@pending_attribute_modifications, [])
      end

      # The registry used to resolve attribute types declared by symbol on
      # this class. Each class owns a local mapping layer that falls back
      # through its ancestors' registries and finally to the global
      # ActiveModel::Type registry. Registering a type on a subclass only
      # adds an entry to that subclass's layer, so the parent and sibling
      # classes are never changed; re-registering a name inherited from an
      # ancestor is a local override, while registering the same name twice
      # on one class is a conflict.
      def type_registry
        @type_registry ||= begin
          parent = superclass.respond_to?(:type_registry) ? superclass.type_registry : Type.registry
          Type::Registry.new(parent, strict: true)
        end
      end

      # Registers a type mapping local to this class. Symbol type names used in
      # +attribute+ declarations (including inherited ones) resolve against
      # this mapping before any ancestor or global mapping.
      #
      # Registering the same name twice raises an
      # ActiveModel::Type::Registry::Conflict, so ambiguous mappings are
      # reported before any attribute is read. Passing a type instance
      # directly to +attribute+ keeps working and is never routed through a
      # registry.
      def register_type(type_name, klass = nil, &block)
        type_registry.register(type_name, klass, &block)
      end

      # Freezes the local type registry. Already-resolved attribute types stay
      # bound to the mapping in force when they were declared, and further
      # local registrations are rejected.
      def freeze_type_registry
        type_registry.freeze
      end

      def attribute(name, type = nil, default: (no_default = true), **options)
        name = resolve_attribute_name(name)
        symbol_type_name = type.is_a?(Symbol) ? type : nil
        type = resolve_type_name(type, **options) if symbol_type_name
        type = hook_attribute_type(name, type) if type

        if symbol_type_name
          add_pending_attribute_modification(PendingSymbolType.new(name, symbol_type_name, options))
        elsif type || no_default
          add_pending_attribute_modification(PendingType.new(name, type))
        end
        add_pending_attribute_modification(PendingDefault.new(name, default)) unless no_default

        reset_default_attributes
      end

      def decorate_attributes(names = nil, &decorator) # :nodoc:
        names = names&.map { |name| resolve_attribute_name(name) }

        add_pending_attribute_modification(PendingDecorator.new(names, decorator))

        reset_default_attributes
      end

      #: () -> AttributeSet
      def _default_attributes # :nodoc:
        @default_attributes ||= AttributeSet.new(IndexedRow::Mutable[build_default_attributes({})])
      end

      def attribute_types # :nodoc:
        @attribute_types ||= _default_attributes.cast_types.tap do |hash|
          hash.default = Type.default_value
          ActiveSupport::Ractors.try_make_shareable(hash)
        end
      end

      def type_for_attribute(attribute_name, &block)
        attribute_name = resolve_attribute_name(attribute_name)

        if block
          attribute_types.fetch(attribute_name, &block)
        else
          attribute_types[attribute_name]
        end
      end

      # Applies this class's (and its ancestors') attribute declarations to
      # +attributes+, a hash of name => Attribute, and returns it.
      def apply_pending_attribute_modifications(attributes) # :nodoc:
        if superclass.respond_to?(:apply_pending_attribute_modifications, true)
          superclass.send(:apply_pending_attribute_modifications, attributes)
        end

        pending_attribute_modifications.each do |modification|
          modification.apply_to(attributes)
        end

        attributes
      end

      # Like apply_pending_attribute_modifications, but symbol-based type
      # declarations are resolved through this class's own registry. This lets
      # a subclass override an inherited symbol mapping while concrete type
      # instances and symbols the subclass did not override stay untouched.
      def build_default_attributes(attributes) # :nodoc:
        if superclass.respond_to?(:build_default_attributes, true)
          superclass.send(:build_default_attributes, attributes)
        end

        symbol_attributes = {}
        pending_attribute_modifications.each do |modification|
          modification.build_into(attributes, self)
          if modification.is_a?(PendingSymbolType)
            symbol_attributes[modification.name] = [modification.symbol, modification.options]
          end
        end
        resolve_inherited_symbol_overrides(attributes, symbol_attributes)

        attributes
      end

      def make_pending_attribute_modifications_shareable # :nodoc:
        if superclass.respond_to?(:make_pending_attribute_modifications_shareable, true)
          superclass.send(:make_pending_attribute_modifications_shareable)
        end

        @pending_attribute_modifications = ActiveSupport::Ractors.try_make_shareable(@pending_attribute_modifications)
      end

      private
        PendingType = Struct.new(:name, :type) do # :nodoc:
          def apply_to(attributes)
            attribute = attributes[name] || Attribute.null(name)
            attributes[name] = attribute.with_type(type || attribute.type)
          end

          def build_into(attributes, _klass)
            apply_to(attributes)
          end
        end

        # Keeps the symbol and its options instead of a resolved instance, so
        # the attribute can be (re)resolved against the class that is actually
        # building its default attribute set.
        PendingSymbolType = Struct.new(:name, :symbol, :options) do # :nodoc:
          def apply_to(attributes)
            # The legacy entrypoint only preserves declarations; per-class
            # symbol resolution happens in build_into via build_default_attributes.
            attribute = attributes[name] || Attribute.null(name)
            attributes[name] = attribute
          end

          def build_into(attributes, klass)
            attribute = attributes[name] || Attribute.null(name)
            # Always resolve through the class actually building the set. The
            # registry's parent chain preserves inherited mappings unless this
            # very class registered a local override for the symbol.
            type = klass.send(:resolve_type_name, symbol, **options)
            attributes[name] = attribute.with_type(type)
          end
        end

        PendingDefault = Struct.new(:name, :default) do # :nodoc:
          def apply_to(attributes)
            attribute = attributes[name] || Attribute.null(name)
            attributes[name] = attribute.with_user_default(default)
          end

          def build_into(attributes, _klass)
            apply_to(attributes)
          end
        end

        PendingDecorator = Struct.new(:names, :decorator) do # :nodoc:
          def apply_to(attributes)
            (names || attributes.keys.select { |name| attributes[name].initialized? }).each do |name|
              attribute = attributes[name] || Attribute.null(name)
              type = decorator.call(name, attribute.type)
              attributes[name] = attribute.with_type(type) if type
            end
          end

          def build_into(attributes, _klass)
            apply_to(attributes)
          end
        end

        attr_reader :pending_attribute_modifications

        def add_pending_attribute_modification(modification)
          @pending_attribute_modifications = [*@pending_attribute_modifications, modification]
        end

        def reset_default_attributes
          reset_default_attributes!
          subclasses.each { |subclass| subclass.send(:reset_default_attributes) }
        end

        def reset_default_attributes!
          @default_attributes = nil
          @attribute_types = nil
        end

        def resolve_attribute_name(name)
          name.to_s
        end

        # Handles attributes whose symbol declaration lives on an ancestor but
        # whose symbol this class remapped in its own registry. Attributes that
        # were redeclared in this class (already in +declared_here+) or bound to
        # a concrete type instance are left untouched.
        def resolve_inherited_symbol_overrides(attributes, declared_here)
          inherited_symbol_declarations.each do |name, symbol, options|
            next if declared_here.key?(name)
            next unless type_registry.registered_locally?(symbol)

            attribute = attributes[name]
            next unless attribute

            attributes[name] = attribute.with_type(resolve_type_name(symbol, **options))
          end
        end

        # Symbol declarations collected from ancestors only, nearest first, so
        # an ancestor's redeclaration wins over a more distant one.
        def inherited_symbol_declarations
          declarations = []
          klass = superclass
          while klass.respond_to?(:build_default_attributes, true)
            klass.send(:pending_attribute_modifications).each do |modification|
              if modification.is_a?(PendingSymbolType) && !declarations.any? { |name, _, _| name == modification.name }
                declarations << [modification.name, modification.symbol, modification.options]
              end
            end
            klass = klass.superclass
          end
          declarations
        end

        def resolve_type_name(name, **options)
          type_registry.lookup(name, **options)
        end

        # Hook for other modules to override. The attribute type is passed
        # through this method immediately after it is resolved, before any type
        # decorations are applied.
        def hook_attribute_type(attribute, type)
          type
        end
    end
  end
end
