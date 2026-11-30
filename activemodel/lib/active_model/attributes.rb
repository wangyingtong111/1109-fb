# frozen_string_literal: true

module ActiveModel
  # Active \Model \Attributes
  # =========================
  #
  # The Attributes module allows models to define attributes beyond simple Ruby
  # readers and writers. Similar to Active Record attributes, which are
  # typically inferred from the database schema, Active Model Attributes are
  # aware of data types, can have default values, and can handle casting and
  # serialization.
  #
  # To use Attributes, include the module in your model class and define your
  # attributes using the `attribute` macro. It accepts a name, a type, a default
  # value, and any other options supported by the attribute type.
  #
  # #### Examples
  #
  # ```
  # class Person
  #   include ActiveModel::Attributes
  #
  #   attribute :name, :string
  #   attribute :active, :boolean, default: true
  # end
  #
  # person = Person.new
  # person.name = "Volmer"
  #
  # person.name # => "Volmer"
  # person.active # => true
  # ```
  module Attributes
    extend ActiveSupport::Autoload

    autoload :Normalization

    extend ActiveSupport::Concern
    include ActiveModel::AttributeRegistration
    include ActiveModel::AttributeMethods

    included do
      attribute_method_suffix "=", parameters: "value"
    end

    module ClassMethods
      ##
      # :call-seq: attribute(name, cast_type = nil, default: nil, **options)
      #
      # Defines a model attribute. In addition to the attribute name, a cast
      # type and default value may be specified, as well as any options
      # supported by the given cast type.
      #
      # ```
      # class Person
      #   include ActiveModel::Attributes
      #
      #   attribute :name, :string
      #   attribute :active, :boolean, default: true
      # end
      #
      # person = Person.new
      # person.name = "Volmer"
      #
      # person.name   # => "Volmer"
      # person.active # => true
      # ```
      def attribute(name, ...)
        super
        define_attribute_method(name)
      end

      ##
      # :call-seq: register_type(type_name, klass = nil, &block)
      #
      # Registers a type mapping that is local to this class. Symbol type
      # names passed to +attribute+ resolve against the class's own mapping
      # before any mapping inherited from an ancestor class or the global
      # ActiveModel::Type registry. This lets two models reuse the same type
      # symbol while interpreting it differently, without touching the global
      # registry.
      #
      # A type can be registered either with a class:
      #
      # ```
      # class ContractA
      #   include ActiveModel::Attributes
      #
      #   register_type :work_unit, ContractA::WorkUnit
      #   attribute :work_unit, :work_unit
      # end
      # ```
      #
      # or with a block, which receives the symbol and any options passed to
      # +attribute+:
      #
      # ```
      # class ContractB
      #   include ActiveModel::Attributes
      #
      #   register_type(:work_unit) { |symbol, **options| WorkUnitType.new(**options) }
      #   attribute :work_unit, :work_unit
      # end
      # ```
      #
      # Each class keeps its own mapping layer, and subclasses inherit it
      # through a fallback chain. Registering a name on a subclass only
      # affects that subclass, so a parent class and sibling classes are left
      # unchanged; re-registering a name that was inherited is a local
      # override. Registering the same name twice on one class raises an
      # ActiveModel::Type::Registry::Conflict when the registration happens,
      # before any attribute is read.
      #
      # Passing a type instance directly to +attribute+ keeps working and is
      # never routed through a registry, so existing callers that build a type
      # explicitly are unaffected.
      def register_type(...)
        super
      end

      ##
      # :call-seq: type_registry()
      #
      # Returns the ActiveModel::Type::Registry used to resolve symbol type
      # names for this class. The registry falls back through the registries
      # of the class's ancestors and finally to the global
      # ActiveModel::Type registry.
      def type_registry
        super
      end

      ##
      # :call-seq: freeze_type_registry()
      #
      # Freezes the type mapping local to this class. Attribute types are
      # resolved to concrete type instances when an attribute is declared, so
      # already declared attributes (including inherited ones) stay bound to
      # the mapping in force at declaration time; after freezing, further
      # local registrations raise FrozenError.
      def freeze_type_registry
        super
      end

      # Returns an array of attribute names as strings.
      #
      # ```
      # class Person
      #   include ActiveModel::Attributes
      #
      #   attribute :name, :string
      #   attribute :age, :integer
      # end
      #
      # Person.attribute_names # => ["name", "age"]
      # ```
      #: () -> Array[String]
      def attribute_names
        attribute_types.keys
      end

      ##
      # :method: type_for_attribute
      # :call-seq: type_for_attribute(attribute_name, &block)
      #
      # Returns the type of the specified attribute after applying any
      # modifiers. This method is the only valid source of information for
      # anything related to the types of a model's attributes. The return value
      # of this method will implement the interface described by
      # ActiveModel::Type::Value (though the object itself may not subclass it).
      #--
      # Implemented by ActiveModel::AttributeRegistration::ClassMethods#type_for_attribute.

      ##
      private
        def define_method_attribute=(canonical_name, owner:, as: canonical_name)
          ActiveModel::AttributeMethods::AttrNames.define_attribute_accessor_method(
            canonical_name, writer: true,
          ) do |temp_method_name, attr_name_expr|
            owner.define_cached_method(temp_method_name, as: "#{as}=", namespace: :active_model) do |batch|
              batch <<
                "def #{temp_method_name}(value)" <<
                "  _write_attribute(#{attr_name_expr}, value)" <<
                "end"
            end
          end
        end
    end

    def initialize(...) # :nodoc:
      @attributes = self.class._default_attributes.deep_dup
      super
    end

    def initialize_dup(other) # :nodoc:
      @attributes = @attributes.deep_dup
      super
    end

    # Returns a hash of all the attributes with their names as keys and the
    # values of the attributes as values.
    #
    # ```
    # class Person
    #   include ActiveModel::Attributes
    #
    #   attribute :name, :string
    #   attribute :age, :integer
    # end
    #
    # person = Person.new
    # person.name = "Francesco"
    # person.age = 22
    #
    # person.attributes # => { "name" => "Francesco", "age" => 22}
    # ```
    #: () -> Hash[String, untyped]
    def attributes
      @attributes.to_hash
    end

    # Returns an array of attribute names as strings.
    #
    # ```
    # class Person
    #   include ActiveModel::Attributes
    #
    #   attribute :name, :string
    #   attribute :age, :integer
    # end
    #
    # person = Person.new
    # person.attribute_names # => ["name", "age"]
    # ```
    #: () -> Array[String]
    def attribute_names
      @attributes.keys
    end

    def freeze # :nodoc:
      @attributes = @attributes.clone.freeze unless frozen?
      super
    end

    private
      def _write_attribute(attr_name, value)
        @attributes.write_from_user(attr_name, value)
      end
      alias :attribute= :_write_attribute

      def attribute(attr_name)
        @attributes.fetch_value(attr_name)
      end

      def attribute_method?(attr_name)
        @attributes&.key?(attr_name)
      end
  end
end
