# frozen_string_literal: true

require "cases/helper"

module ActiveModel
  module Type
    class RegistryTest < ActiveModel::TestCase
      test "a class can be registered for a symbol" do
        registry = Type::Registry.new
        registry.register(:foo, ::String)
        registry.register(:bar, ::Array)

        assert_equal "", registry.lookup(:foo)
        assert_equal [], registry.lookup(:bar)
        assert_equal [:a, :a], registry.lookup(:bar, 2, :a) # Array.new(2, :a)
        assert_equal [{}, {}], registry.lookup(:bar, 2, {}) # Array.new(2, {})
      end

      test "a block can be registered" do
        registry = Type::Registry.new
        registry.register(:foo) do |type, *args|
          [type, args, "block for foo"]
        end
        registry.register(:bar) do |type, *args|
          [type, args, "block for bar"]
        end
        registry.register(:baz) do |type, **kwargs|
          [type, kwargs, "block for baz"]
        end

        assert_equal [:foo, [1], "block for foo"], registry.lookup(:foo, 1)
        assert_equal [:foo, [2], "block for foo"], registry.lookup(:foo, 2)
        assert_equal [:bar, [1, 2, 3], "block for bar"], registry.lookup(:bar, 1, 2, 3)
        assert_equal [:baz, { kw: 1 }, "block for baz"], registry.lookup(:baz, kw: 1)
      end

      test "a reasonable error is given when no type is found" do
        registry = Type::Registry.new

        e = assert_raises(ArgumentError) do
          registry.lookup(:foo)
        end

        assert_equal "Unknown type :foo", e.message
      end

      test "lookup falls back through the parent registry" do
        parent = Type::Registry.new
        parent.register(:foo, ::String)
        child = Type::Registry.new(parent)

        assert_equal "", child.lookup(:foo)
        assert_not child.registered_locally?(:foo)
        assert child.registered?(:foo)
      end

      test "a local registration shadows the parent without mutating it" do
        parent = Type::Registry.new
        parent.register(:foo, ::String)
        child = Type::Registry.new(parent)
        child.register(:foo, ::Array)

        assert_equal [], child.lookup(:foo)
        assert_equal "", parent.lookup(:foo)
        assert child.registered_locally?(:foo)
      end

      test "registering the same name twice is allowed by default" do
        registry = Type::Registry.new
        registry.register(:foo, ::String)

        assert_nothing_raised do
          registry.register(:foo, ::Array)
        end
        assert_equal [], registry.lookup(:foo)
      end

      test "a strict registry raises a conflict on duplicate registration" do
        registry = Type::Registry.new(strict: true)
        registry.register(:foo, ::String)

        assert_raises(Type::Registry::Conflict) do
          registry.register(:foo, ::Array)
        end
      end

      test "a name inherited from the parent can be registered locally" do
        parent = Type::Registry.new
        parent.register(:foo, ::String)
        child = Type::Registry.new(parent, strict: true)

        assert_nothing_raised do
          child.register(:foo, ::Array)
        end
        assert_equal [], child.lookup(:foo)
      end

      test "lookup_local ignores the parent registry" do
        parent = Type::Registry.new
        parent.register(:foo, ::String)
        child = Type::Registry.new(parent)

        assert_nil child.lookup_local(:foo)
        child.register(:bar, ::Array)
        assert_equal [], child.lookup_local(:bar)
      end

      test "a frozen registry cannot be modified but still resolves" do
        registry = Type::Registry.new(strict: true)
        registry.register(:foo, ::String)
        registry.freeze

        assert_predicate registry, :frozen?
        assert_equal "", registry.lookup(:foo)
        assert_raises(FrozenError) do
          registry.register(:bar, ::Array)
        end
      end

      test "dup keeps the parent chain and an independent mapping" do
        parent = Type::Registry.new
        parent.register(:foo, ::String)
        registry = Type::Registry.new(parent, strict: true)
        copy = registry.dup
        copy.register(:bar, ::Array)

        assert_equal "", copy.lookup(:foo)
        assert_equal [], copy.lookup(:bar)
        assert_not registry.registered?(:bar)

        assert_raises(Type::Registry::Conflict) do
          copy.register(:bar, ::String)
        end
      end
    end
  end
end
