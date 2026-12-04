# frozen_string_literal: true

RSpec.describe "kwargs / inheritance / explicit dependency isolation" do
  # Two independent AutoInject setups stand in for two libraries that each
  # declare a public dependency named `repo`, backed by different sources.
  let(:library_a) { Dry::AutoInject({ "one" => "source-a" }) }
  let(:library_b) { Dry::AutoInject({ "two" => "source-b" }) }

  def build_base(inject)
    Class.new do
      include inject[repo: "one"]

      # The base library's own internal behavior reads the member populated
      # by its own declaration.
      def from_base
        @repo
      end
    end
  end

  def build_isolated_child(base, inject)
    Class.new(base) { include inject.isolated[repo: "two"] }
  end

  describe "the explicit isolation opt-in" do
    let(:base) { build_base(library_a) }
    let(:child) { build_isolated_child(base, library_b) }

    specify "the parent's behavior reads its own source and the child's public reader reads its source" do
      instance = child.new

      expect(instance.from_base).to eq "source-a"
      expect(instance.repo).to eq "source-b"
    end

    specify "the parent's generated reader still resolves its own member on a child instance" do
      instance = child.new

      expect(base.instance_method(:repo).bind(instance).call).to eq "source-a"
      expect(instance.repo).to eq "source-b"
    end

    specify "an explicit value passed for the child's repo only overrides the child slot" do
      instance = child.new(repo: "explicit-child")

      expect(instance.repo).to eq "explicit-child"
      expect(instance.from_base).to eq "source-a"
      expect(base.instance_method(:repo).bind(instance).call).to eq "source-a"
    end

    specify "explicit falsy values are honored as the child override" do
      instance = child.new(repo: false)

      expect(instance.repo).to be(false)
      expect(instance.from_base).to eq "source-a"
    end
  end

  describe "equivalent explicit entry points" do
    it "accepts the isolated option when building the injector" do
      base = build_base(library_a)
      child = Class.new(base) do
        include Dry::AutoInject({ "two" => "source-b" }, isolated: true)[repo: "two"]
      end

      instance = child.new
      expect(instance.repo).to eq "source-b"
      expect(instance.from_base).to eq "source-a"
    end

    it "accepts `.isolated` on the builder" do
      base = build_base(library_a)
      inject_b = library_b
      child = Class.new(base) { include inject_b.isolated[repo: "two"] }

      expect(child.new.repo).to eq "source-b"
      expect(child.new.from_base).to eq "source-a"
    end

    it "accepts `.kwargs.isolated` and `.isolated.kwargs`" do
      base = build_base(library_a)
      child_one = Class.new(base) do
        include Dry::AutoInject("two" => "source-b").kwargs.isolated[repo: "two"]
      end
      child_two = Class.new(base) do
        include Dry::AutoInject("two" => "source-b").isolated.kwargs[repo: "two"]
      end

      expect(child_one.new.repo).to eq "source-b"
      expect(child_one.new.from_base).to eq "source-a"
      expect(child_two.new.repo).to eq "source-b"
      expect(child_two.new.from_base).to eq "source-a"
    end

    it "accepts the `isolation` and `isolate` modifier aliases" do
      base = build_base(library_a)
      inject_b = library_b
      child_isolation = Class.new(base) { include inject_b.isolation[repo: "two"] }
      child_isolate = Class.new(base) { include inject_b.isolate[repo: "two"] }

      expect(child_isolation.new.repo).to eq "source-b"
      expect(child_isolate.new.repo).to eq "source-b"
    end
  end

  describe "the default inheritance contract is unchanged" do
    specify "a derived declaration still intentionally overrides the shared parent alias" do
      base = build_base(library_a)
      inject_b = library_b
      child = Class.new(base) { include inject_b[repo: "two"] }
      instance = child.new

      expect(instance.repo).to eq "source-b"
      expect(instance.from_base).to eq "source-b"
    end

    specify "overlapping aliases keep the child's resolved value in the legacy flow" do
      inject = Dry::AutoInject(one: "dep 1", two: "dep 2")
      parent = Class.new { include inject[:one, :two] }
      child = Class.new(parent) { include inject[one: :two] }

      instance = child.new
      expect(instance.one).to eq "dep 2"
      expect(instance.two).to eq "dep 2"
    end

    specify "non-overlapping parent and child dependencies remain both available" do
      inject = Dry::AutoInject(one: "dep 1", two: "dep 2")
      parent = Class.new { include inject[:one] }
      child = Class.new(parent) { include inject[:two] }

      instance = child.new
      expect(instance.one).to eq "dep 1"
      expect(instance.two).to eq "dep 2"
    end
  end

  describe "a constructor module sandwiched between the classes" do
    let(:keyword_module) do
      Module.new do
        def initialize(view: nil, **kwargs)
          @view = view
          super(**kwargs)
        end

        attr_reader :view
      end
    end

    it "keeps using the normal super path when the module is included in the child" do
      base = build_base(library_a)
      inject_b = library_b
      sandwich = keyword_module
      child = Class.new(base) do
        include sandwich
        include inject_b.isolated[repo: "two"]
      end

      instance = child.new(view: "sandwich-view")
      expect(instance.view).to eq "sandwich-view"
      expect(instance.repo).to eq "source-b"
      expect(instance.from_base).to eq "source-a"
    end

    it "keeps using the normal super path when the module is included in the parent" do
      inject_a = library_a
      sandwich = keyword_module
      parent = Class.new do
        include sandwich
        include inject_a[repo: "one"]

        def from_base
          @repo
        end
      end
      inject_b = library_b
      child = Class.new(parent) { include inject_b.isolated[repo: "two"] }

      instance = child.new(view: "parent-sandwich")
      expect(instance.view).to eq "parent-sandwich"
      expect(instance.repo).to eq "source-b"
      expect(instance.from_base).to eq "source-a"
    end
  end

  describe "provider calls and diagnostics" do
    it "invokes both providers for their own declarations" do
      calls = []
      resolver = Object.new
      resolver.define_singleton_method(:[]) do |key|
        calls << key
        { "one" => "source-a", "two" => "source-b" }.fetch(key)
      end
      inject_a = Dry::AutoInject(resolver)
      inject_b = Dry::AutoInject(resolver)
      parent = Class.new do
        include inject_a[repo: "one"]
        def from_base; @repo; end
      end
      child = Class.new(parent) { include inject_b.isolated[repo: "two"] }

      child.new

      expect(calls).to contain_exactly("one", "two")
    end

    it "attributes a failing child provider to the child declaration while keeping the error class" do
      module Test
        ChildFailureResolver = Object.new
        ChildFailureResolver.define_singleton_method(:[]) do |key|
          raise RuntimeError, "child provider boom: #{key}"
        end
        ChildFailureInject = Dry::AutoInject(ChildFailureResolver)
        ChildFailureBase = Class.new do
          include Dry::AutoInject("one" => "source-a")[repo: "one"]
          def from_base; @repo; end
        end
        ChildFailure = Class.new(ChildFailureBase) do
          include ChildFailureInject.isolated[repo: "two"]
        end
      end

      expect { Test::ChildFailure.new }.to raise_error(RuntimeError) do |error|
        expect(error.message).to include("Test::ChildFailure")
        expect(error.message).to include("repo")
        expect(error.message).to include('"two"')
        expect(error.message).to include("child provider boom: two")
      end
    end

    it "attributes a failing parent provider to the parent declaration while keeping the error class" do
      module Test
        ParentFailureResolver = Object.new
        ParentFailureResolver.define_singleton_method(:[]) do |key|
          raise RuntimeError, "parent provider boom: #{key}"
        end
        ParentFailureInject = Dry::AutoInject(ParentFailureResolver)
        ParentFailureBase = Class.new do
          include ParentFailureInject[repo: "one"]
          def from_base; @repo; end
        end
        ParentFailureChild = Class.new(ParentFailureBase) do
          include Dry::AutoInject("two" => "source-b").isolated[repo: "two"]
        end
      end

      expect { Test::ParentFailureChild.new }.to raise_error(RuntimeError) do |error|
        expect(error.message).to include("Test::ParentFailureBase")
        expect(error.message).to include("repo")
        expect(error.message).to include('"one"')
        expect(error.message).to include("parent provider boom: one")
      end
    end

    it "preserves the original ArgumentError when a required keyword is missing" do
      strict_module = Module.new do
        def initialize(required_key:, **kwargs)
          @required_key = required_key
          super(**kwargs)
        end
      end
      inject_a = library_a
      inject_b = library_b
      parent = Class.new do
        include inject_a[repo: "one"]
        include strict_module
        def from_base; @repo; end
      end
      child = Class.new(parent) { include inject_b.isolated[repo: "two"] }

      expect { child.new }.to raise_error(ArgumentError, /required_key/)
    end

    it "preserves the original ArgumentError for unexpected keywords" do
      base = build_base(library_a)
      child = build_isolated_child(base, library_b)

      expect { child.new(unexpected_keyword: true) }.to raise_error(ArgumentError)
    end
  end

  describe "when both declarations opt into isolation" do
    let(:parent) do
      inject = Dry::AutoInject({ "one" => "source-a" }, isolated: true)
      Class.new { include inject[repo: "one"] }
    end
    let(:child) do
      inject = Dry::AutoInject({ "two" => "source-b" }, isolated: true)
      parent_class = parent
      Class.new(parent_class) { include inject[repo: "two"] }
    end

    specify "each declaration reads its own provider" do
      instance = child.new

      expect(instance.repo).to eq "source-b"
      expect(parent.new.repo).to eq "source-a"
      expect(parent.instance_method(:repo).bind(instance).call).to eq "source-a"
    end

    specify "overriding the child does not change the parent's slot" do
      instance = child.new(repo: "child-override")

      expect(instance.repo).to eq "child-override"
      expect(parent.instance_method(:repo).bind(instance).call).to eq "source-a"
    end
  end
end
