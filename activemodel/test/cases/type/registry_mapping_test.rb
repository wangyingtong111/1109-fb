# frozen_string_literal: true

require "cases/helper"

module ActiveModel
  class TypeRegistryMappingTest < ActiveModel::TestCase
    class ScaledInteger < Type::Value
      def initialize(factor: 1, **options)
        super(**options)
        @factor = factor
      end

      attr_reader :factor

      def cast(value)
        return if value.nil?
        value.to_i * factor
      end

      def serialize(value)
        value
      end

      def type
        :scaled_integer
      end
    end

    class ContractA
      include Model
      include Attributes

      register_type(:work_unit) { |_symbol, **options| ScaledInteger.new(factor: 1, **options) }
      attribute :work_unit, :work_unit
    end

    class ContractB
      include Model
      include Attributes

      register_type(:work_unit) { |_symbol, **options| ScaledInteger.new(factor: 10, **options) }
      attribute :work_unit, :work_unit
    end

    test "the same symbol resolves to a different type per class" do
      assert_equal 4, ContractA.new(work_unit: "4").work_unit
      assert_equal 40, ContractB.new(work_unit: "4").work_unit
    end

    test "each class keeps its own registry instance" do
      assert_not_same ContractA.type_registry, ContractB.type_registry
      assert_equal 1, ContractA.type_for_attribute(:work_unit).factor
      assert_equal 10, ContractB.type_for_attribute(:work_unit).factor
    end

    test "re-reading a saved value uses the same mapping" do
      contract = ContractA.new
      contract.work_unit = "4"

      assert_equal 4, contract.work_unit
      assert_equal 4, ContractA.type_for_attribute(:work_unit).serialize(contract.work_unit)
    end

    test "classes without a local mapping keep the global lookup behavior" do
      klass = Class.new do
        include Model
        include Attributes

        attribute :work_unit, :integer
      end

      assert_instance_of Type::Integer, klass.type_for_attribute(:work_unit)
      assert_equal 7, klass.new(work_unit: "7").work_unit
    end

    test "registering a name twice on one class raises before reading any attribute" do
      error = assert_raises(Type::Registry::Conflict) do
        Class.new do
          include Model
          include Attributes

          register_type(:work_unit) { ScaledInteger.new(factor: 1) }
          register_type(:work_unit) { ScaledInteger.new(factor: 10) }
        end
      end

      assert_match(/:work_unit/, error.message)
    end

    test "subclasses inherit the ancestor's mapping without overriding it" do
      child = Class.new(ContractA)

      assert_equal 4, child.new(work_unit: "4").work_unit
      assert_equal 4, ContractA.new(work_unit: "4").work_unit
    end

    test "a subclass can locally override an inherited mapping" do
      child = Class.new(ContractA) do
        register_type(:work_unit) { |_symbol, **options| ScaledInteger.new(factor: 10, **options) }
      end

      assert_equal 40, child.new(work_unit: "4").work_unit
      assert_equal 4, ContractA.new(work_unit: "4").work_unit
    end

    test "overriding a mapping before the subclass is materialized resolves to the override" do
      child = Class.new(ContractA)
      child.register_type(:work_unit) { |_symbol, **options| ScaledInteger.new(factor: 11, **options) }

      assert_equal 44, child.new(work_unit: "4").work_unit
    end

    test "a type bound before a later registration stays stable" do
      parent = Class.new do
        include Model
        include Attributes

        register_type(:work_unit) { ScaledInteger.new(factor: 1) }
        attribute :work_unit, :work_unit
      end
      bound = parent.type_for_attribute(:work_unit)
      instance = parent.new(work_unit: "4")

      Class.new do
        include Model
        include Attributes

        register_type(:work_unit) { ScaledInteger.new(factor: 10) }
      end

      assert_same bound, parent.type_for_attribute(:work_unit)
      assert_equal 4, instance.work_unit
    end

    test "a subclass registration never changes sibling classes" do
      sibling = Class.new(ContractA) do
        register_type(:work_unit) { |_symbol, **options| ScaledInteger.new(factor: 99, **options) }
      end
      bound = ContractA.type_for_attribute(:work_unit)

      assert_equal 4, ContractA.new(work_unit: "4").work_unit
      assert_equal 40, ContractB.new(work_unit: "4").work_unit

      # Discarding the sibling's ineffective mapping leaves every other
      # object's already-bound type untouched.
      sibling.type_registry.instance_variable_get(:@registrations).delete(:work_unit)
      assert_same bound, ContractA.type_for_attribute(:work_unit)
      assert_equal 4, ContractA.new(work_unit: "4").work_unit
    end

    test "a frozen registry rejects new registrations but keeps declared attributes" do
      klass = Class.new do
        include Model
        include Attributes

        register_type(:work_unit) { ScaledInteger.new(factor: 1) }
        attribute :work_unit, :work_unit
        freeze_type_registry
      end

      assert_predicate klass.type_registry, :frozen?
      assert_equal 4, klass.new(work_unit: "4").work_unit
      assert_raises(FrozenError) do
        klass.register_type(:other, ScaledInteger)
      end
    end

    test "a type instance passed directly bypasses registries" do
      bound_type = ScaledInteger.new(factor: 3)
      klass = Class.new do
        include Model
        include Attributes

        attribute :work_unit, bound_type
      end

      assert_same bound_type, klass.type_for_attribute(:work_unit)
      assert_equal 12, klass.new(work_unit: "4").work_unit
    end

    test "two objects built in the same request resolve through their own class" do
      first = ContractA.new(work_unit: "4")
      second = ContractB.new(work_unit: "4")

      assert_equal 4, first.work_unit
      assert_equal 40, second.work_unit
    end

    test "later global and sibling registrations do not rebind a declared attribute" do
      parent = Class.new do
        include Model
        include Attributes

        register_type(:work_unit) { ScaledInteger.new(factor: 1) }
        attribute :work_unit, :work_unit
      end
      instance = parent.new(work_unit: "4")

      Class.new do
        include Model
        include Attributes

        register_type(:work_unit) { ScaledInteger.new(factor: 10) }
      end
      # Registrations added elsewhere must not rebind the already resolved
      # type held by the parent class.
      original = parent.type_for_attribute(:work_unit)
      assert_same original, parent.type_for_attribute(:work_unit)
      assert_equal 4, instance.work_unit
    end

    test "a lazily constructed nested type keeps the binding of its originating class" do
      plugin = Class.new do
        include Model
        include Attributes

        def self.build(registry, factor:)
          nested = Class.new do
            include Model
            include Attributes
          end
          nested.attribute :work_unit, registry.lookup(:work_unit, factor: factor)
          nested
        end
      end

      parent = Class.new do
        include Model
        include Attributes

        register_type(:work_unit) { |_symbol, factor: 1, **| ScaledInteger.new(factor: factor) }
        attribute :work_unit, :work_unit

        define_singleton_method(:nested_class) do
          @nested_class ||= plugin.build(type_registry, factor: 1)
        end
      end
      instance = parent.new(work_unit: "4")

      Class.new do
        include Model
        include Attributes

        register_type(:work_unit) { ScaledInteger.new(factor: 10) }
      end

      nested = parent.nested_class.new
      nested.work_unit = "4"

      assert_equal 4, instance.work_unit
      assert_equal 4, nested.work_unit
      assert_equal 1, parent.nested_class.type_for_attribute(:work_unit).factor
    end

    test "a subclass can replace only its nested field while keeping the inherited one" do
      parent = Class.new do
        include Model
        include Attributes

        register_type(:work_unit) { ScaledInteger.new(factor: 1) }
        attribute :work_unit, :work_unit
      end

      child = Class.new(parent) do
        def self.nested_type
          registry = Type::Registry.new(type_registry)
          registry.register(:work_unit) { ScaledInteger.new(factor: 7) }
          registry.lookup(:work_unit)
        end
      end

      nested_class = Class.new do
        include Model
        include Attributes

        attribute :work_unit, child.nested_type
      end
      nested = nested_class.new
      nested.work_unit = "4"

      assert_equal 28, nested.work_unit
      assert_equal 4, child.new(work_unit: "4").work_unit
      assert_equal 4, parent.new(work_unit: "4").work_unit
    end

    test "reflection reports the concrete bound type rather than the symbol" do
      type = ContractA.type_for_attribute(:work_unit)

      assert_instance_of ScaledInteger, type
      assert_equal :scaled_integer, type.type
    end
  end
end
