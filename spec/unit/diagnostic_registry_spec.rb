# frozen_string_literal: true

require "dry/core/container"
require "dry/auto_inject/diagnostic_registry"

RSpec.describe Dry::AutoInject::DiagnosticRegistry do
  subject(:registry) { described_class.new(inner) }

  let(:inner) { {} }
  let(:calls) { Hash.new(0) }

  describe "#resolve" do
    it "resolves a single, zero-dependency path" do
      registry.register(:thing) { :thing_value }

      result = registry.resolve(:thing)

      expect(result.value).to eq :thing_value
      expect(result).to be_success
      expect(result.completed_providers).to eq [:thing]
      expect(result.invocation_count(:thing)).to eq 1
    end

    it "accepts a block as the provider" do
      registry.register(:thing) { :from_block }

      expect(registry.resolve(:thing).value).to eq :from_block
    end

    it "supports zero-arity providers and splat-argument providers" do
      registry.register(:zero, -> { :zero_value })
      registry.register(:splat, lambda { |*deps| deps.first[:zero] })

      expect(registry.resolve(:zero).value).to eq :zero_value
      expect(registry.resolve(:splat).value).to eq :zero_value
    end

    context "when two sibling dependencies share a value" do
      before do
        registry.register(:ready) { |_| calls[:ready] += 1; :ready_value }
        registry.register(:left) { |d| calls[:left] += 1; [:left, d[:ready]] }
        registry.register(:right) { |d| calls[:right] += 1; [:right, d[:ready]] }
        registry.register(:parent) do |d|
          calls[:parent] += 1
          [d[:left], d[:right]]
        end
      end

      it "builds the whole graph and reuses the already-ready shared value" do
        result = registry.resolve(:parent)

        expect(result.value).to eq [
          [:left, :ready_value],
          [:right, :ready_value]
        ]
      end

      it "invokes the shared provider exactly once during the run" do
        registry.resolve(:parent)

        expect(calls[:ready]).to eq 1
        expect(calls[:left]).to eq 1
        expect(calls[:right]).to eq 1
      end

      it "reports every provider that actually completed" do
        result = registry.resolve(:parent)

        expect(result.completed_providers).to eq [:ready, :left, :right, :parent]
        expect(result.invocations).to eq(
          ready: 1, left: 1, right: 1, parent: 1
        )
        expect(result).to be_completed(:ready)
      end

      it "hands the shared value the same object to both siblings" do
        seen = []
        registry.register(:left) { |d| seen << d[:ready] }
        registry.register(:right) { |d| seen << d[:ready] }

        registry.resolve(:parent)

        expect(seen.map(&:object_id).uniq.size).to eq 1
      end
    end

    context "when a dependency points back at a parent being built" do
      before do
        registry.register(:parent) { |d| d[:child] }
        registry.register(:child) { |d| d[:parent] }
      end

      it "raises a circular dependency error with the full dependency path" do
        expect { registry.resolve(:parent) }
          .to raise_error(described_class::CircularDependencyError) do |error|
            expect(error.path).to eq [:parent, :child, :parent]
            expect(error.message)
              .to eq "circular dependency detected while resolving :parent -> :child -> :parent"
          end
      end

      it "attaches a failed diagnostic snapshot to the error" do
        error = capture_cycle { registry.resolve(:parent) }

        expect(error.resolution).to be_failure
        expect(error.resolution.root).to eq :parent
        expect(error.resolution.completed_providers).to eq []
      end

      it "reports the providers that completed before the cycle closed" do
        deep = described_class.new({})
        deep.register(:parent) { |d| d[:middle] }
        deep.register(:middle) { |d| [d[:ready_leaf], d[:child]] }
        deep.register(:ready_leaf) { :leaf_value }
        deep.register(:child) { |d| d[:parent] }

        error = capture_cycle { deep.resolve(:parent) }

        expect(error.path).to eq [:parent, :middle, :child, :parent]
        expect(error.resolution.completed_providers).to eq [:ready_leaf]
        expect(error.resolution).to be_failure
      end

      it "does not keep the half-built run around once it aborts" do
        capture_cycle { registry.resolve(:parent) }

        # The registry exposes no run state between requests; a second run starts
        # from the same clean baseline and hits the same cycle, not stale state.
        expect { registry.resolve(:parent) }
          .to raise_error(described_class::CircularDependencyError)
      end
    end

    context "when the cycle is removed on the same registry" do
      before do
        registry.register(:parent) { |d| d[:child] }
        registry.register(:child) { |d| d[:parent] }
        capture_cycle { registry.resolve(:parent) }
      end

      it "starts a fresh, successful run even with the same registry id" do
        registry.register(:child) { :child_value }

        result = registry.resolve(:parent)

        expect(result).to be_success
        expect(result.value).to eq :child_value
      end
    end

    context "when a provider raises" do
      before do
        registry.register(:boom) { |_| raise "kaboom" }
        registry.register(:needs_boom) { |d| d[:boom] }
      end

      it "lets the original error bubble up" do
        expect { registry.resolve(:needs_boom) }
          .to raise_error(RuntimeError, "kaboom")
      end

      it "leaves no object behind for a later run to reuse" do
        expect { registry.resolve(:needs_boom) }.to raise_error("kaboom")

        # A fresh run rebuilds from scratch and fails again rather than returning
        # a cached partial object.
        expect { registry.resolve(:needs_boom) }.to raise_error("kaboom")
      end

      it "attaches a diagnostic snapshot of what completed before the failure" do
        registry.register(:ready_first) { :ok }
        registry.register(:needs_boom) { |d| [d[:ready_first], d[:boom]] }

        error = capture_error { registry.resolve(:needs_boom) }

        expect(error).to be_a(RuntimeError)
        expect(error.message).to eq "kaboom"
        expect(error.resolution).to be_failure
        expect(error.resolution.completed_providers).to eq [:ready_first]
        expect(error.resolution.invocation_count(:boom)).to eq 1
      end
    end

    context "when a key is missing" do
      it "raises a KeyError naming the key" do
        expect { registry.resolve(:missing) }
          .to raise_error(KeyError, /:missing/)
      end
    end

    context "when the stored value is not callable" do
      it "raises an ArgumentError explaining the contract" do
        inner[:static] = 5

        expect { registry.resolve(:static) }
          .to raise_error(ArgumentError, /not callable/)
      end
    end

    context "with concurrent runs for the same name" do
      it "treats the threads as independent runs instead of a cycle" do
        entered = 0
        registry.register(:shared) do |_|
          entered += 1
          sleep(0.05)
          :shared_value
        end

        results = 2.times.map { Thread.new { registry.resolve(:shared) } }
                     .map(&:join)
                     .map(&:value)

        expect(results).to all(be_success)
        expect(results.map(&:value)).to eq [:shared_value, :shared_value]
        expect(results.map { |r| r.invocation_count(:shared) }).to eq [1, 1]
        expect(entered).to eq 2
      end
    end
  end

  describe "#[] (plain lookup without diagnostics)" do
    it "delegates straight to the wrapped registry without resolving or caching" do
      registry.register(:thing) { :value }

      expect(registry[:thing]).to be(inner[:thing])
    end

    it "keeps working for an existing registry that only provides lookup" do
      plain = {one: 1, two: 2}
      decorated = described_class.new(plain)

      expect(decorated[:one]).to eq 1
      expect(decorated[:two]).to eq 2
    end

    it "does not share state with a diagnostic run" do
      registry.register(:thing) { :value }
      registry.resolve(:thing)

      expect(registry[:thing]).to be(inner[:thing])
    end

    it "resolves providers when the wrapped registry itself resolves on lookup" do
      container_registry = described_class.new(Dry::Core::Container.new)
      container_registry.register(:thing) { :value }

      expect(container_registry[:thing]).to eq :value
    end
  end

  describe "integration with Dry::AutoInject" do
    it "resolves dependencies through subscript lookup like any container" do
      container_registry = described_class.new(Dry::Core::Container.new)
      container_registry.register(:greeter) { :greeter_value }
      injector = Dry.AutoInject(container_registry)
      klass = Class.new do
        include injector[:greeter]
      end

      expect(klass.new.greeter).to eq :greeter_value
    end
  end

  def capture_cycle
    yield
    nil
  rescue described_class::CircularDependencyError => e
    e
  end

  def capture_error
    yield
    nil
  rescue ::Exception => e
    e
  end
end
