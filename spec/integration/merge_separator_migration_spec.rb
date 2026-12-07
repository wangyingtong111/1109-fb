# frozen_string_literal: true

RSpec.describe "Dry::Container#merge separator migration" do
  def container_with_separator(separator, name = nil)
    klass = Class.new { include Dry::Container::Mixin }
    klass.configure { |config| config.namespace_separator = separator }
    container = klass.new
    container.container_name = name if name
    container
  end

  describe "the plugin service migration scenario" do
    let(:source) { container_with_separator(":", "worker-plugin") }
    let(:flat_plugin) { container_with_separator(":", "flat-plugin") }
    let(:target) { container_with_separator("-", "receiving-table") }

    before do
      startup_params = { env: "production", workers: 2 }
      source.namespace("worker") do
        register("stats", memoize: true) do
          "worker-stats-#{startup_params[:env]}-#{startup_params[:workers]}"
        end
      end

      source.register("worker:legacy.full", "legacy-full-key-value")

      flat_plugin.register("worker:stats") { "flat-plugin-value" }

      target.merge(source)
      target.merge(flat_plugin)
    end

    it "imports hierarchical keys using the receiver separator" do
      expect(target.keys).to include("worker-stats")
      expect(target.resolve("worker-stats")).to eq("worker-stats-production-2")
    end

    it "keeps a directly registered full key's original characters" do
      expect(target.keys).to include("worker:legacy.full")
      expect(target.resolve("worker:legacy.full")).to eq("legacy-full-key-value")
      expect(target.key?("worker-legacy.full")).to be(false)
    end

    it "keeps another plugin's separator-containing full name intact" do
      expect(target.keys).to include("worker:stats")
      expect(target.resolve("worker:stats")).to eq("flat-plugin-value")
    end

    it "does not swap values between the projected and literal keys" do
      hierarchical_item = source._container["worker:stats"]
      literal_item = source._container["worker:legacy.full"]
      flat_item = flat_plugin._container["worker:stats"]

      expect(target._container["worker-stats"]).to be(hierarchical_item)
      expect(target._container["worker:legacy.full"]).to be(literal_item)
      expect(target._container["worker:stats"]).to be(flat_item)

      expect(target.resolve("worker-stats")).to eq("worker-stats-production-2")
      expect(target.resolve("worker:legacy.full")).to eq("legacy-full-key-value")
      expect(target.resolve("worker:stats")).to eq("flat-plugin-value")
    end

    it "leaves the source containers usable under their old names" do
      expect(source.resolve("worker:stats")).to eq("worker-stats-production-2")
      expect(source.resolve("worker:legacy.full")).to eq("legacy-full-key-value")
      expect(flat_plugin.resolve("worker:stats")).to eq("flat-plugin-value")
      expect(source.keys).to include("worker:stats", "worker:legacy.full")
      expect(flat_plugin.keys).to include("worker:stats")
    end

    it "preserves the original lazy factory and registration options" do
      migrated = target._container["worker-stats"]

      expect(migrated).to be_a(Dry::Container::Item::Memoizable)
      expect(migrated.options[:memoize]).to be(true)
      expect(migrated.item).to be(source._container["worker:stats"].item)

      expect(target.resolve("worker-stats")).to eq("worker-stats-production-2")
      expect(target.resolve("worker-stats")).to eq("worker-stats-production-2")
    end

    it "records original declarations and imported addresses for troubleshooting" do
      hierarchical = target.declarations["worker-stats"]
      literal = target.declarations["worker:legacy.full"]
      flat = target.declarations["worker:stats"]

      expect(hierarchical).to be_a(Dry::Container::Declaration)
      expect(hierarchical.kind).to eq(:hierarchical)
      expect(hierarchical.segments).to eq(%w[worker stats])
      expect(hierarchical.original_key).to eq("worker:stats")
      expect(hierarchical.key).to eq("worker-stats")
      expect(hierarchical.source).to eq("worker-plugin")

      expect(literal.kind).to eq(:literal)
      expect(literal.segments).to be_nil
      expect(literal.original_key).to eq("worker:legacy.full")
      expect(literal.key).to eq("worker:legacy.full")
      expect(literal.source).to eq("worker-plugin")

      expect(flat.kind).to eq(:literal)
      expect(flat.original_key).to eq("worker:stats")
      expect(flat.key).to eq("worker:stats")
      expect(flat.source).to eq("flat-plugin")
    end
  end

  describe "conflict handling" do
    let(:target) { container_with_separator("-", "receiving-table") }
    let(:source) { container_with_separator(":", "conflicting-plugin") }

    before do
      target.register("worker-stats", "existing-value")
      source.namespace("worker") { register("stats") { "incoming-value" } }
    end

    it "rejects a real collision by default with source-attributed details" do
      expect { target.merge(source) }.to raise_error(Dry::Container::MergeConflictError) do |error|
        expect(error.conflicts.size).to eq(1)
        expect(error.message).to include('imported address "worker-stats"')
        expect(error.message).to include('declaration="worker:stats"')
        expect(error.message).to include('source="conflicting-plugin"')
        expect(error.message).to include('source="receiving-table"')
      end

      expect(target.resolve("worker-stats")).to eq("existing-value")
      expect(source.resolve("worker:stats")).to eq("incoming-value")
    end

    it "supports keeping the existing entry with on_conflict: :keep" do
      target.merge(source, on_conflict: :keep)

      expect(target.resolve("worker-stats")).to eq("existing-value")
      expect(target.declaration_for("worker-stats").source).to eq("receiving-table")
      expect(source.resolve("worker:stats")).to eq("incoming-value")
    end

    it "supports replacing with on_conflict: :overwrite" do
      target.merge(source, on_conflict: :overwrite)

      expect(target.resolve("worker-stats")).to eq("incoming-value")
      expect(target.declaration_for("worker-stats").source).to eq("conflicting-plugin")
    end

    it "accepts policy aliases" do
      expect { target.merge(source, conflict: :reject) }.to raise_error(Dry::Container::MergeConflictError)

      kept = container_with_separator("-")
      kept.register("worker-stats", "kept")
      kept.merge(source, strategy: :preserve)
      expect(kept.resolve("worker-stats")).to eq("kept")

      replaced = container_with_separator("-")
      replaced.register("worker-stats", "old")
      replaced.merge(source, strategy: :replace)
      expect(replaced.resolve("worker-stats")).to eq("incoming-value")
    end

    it "keeps the block-based conflict entry working" do
      target.merge(source) { |_key, existing, _incoming| existing }

      expect(target.resolve("worker-stats")).to eq("existing-value")
    end

    it "attributes a collision across two imported plugins to both sources" do
      plugin_a = container_with_separator(":", "plugin-a")
      plugin_a.namespace("worker") { register("stats") { "A" } }

      plugin_b = container_with_separator("|", "plugin-b")
      plugin_b.namespace("worker") { register("stats") { "B" } }

      table = container_with_separator("-", "core-table")
      table.merge(plugin_a)

      expect { table.merge(plugin_b) }.to raise_error(Dry::Container::MergeConflictError) do |error|
        expect(error.message).to include('source="plugin-a"')
        expect(error.message).to include('source="plugin-b"')
        expect(error.message).to include('declaration="worker:stats"')
        expect(error.message).to include('declaration="worker|stats"')
        expect(error.message).to include('address="worker-stats"')
      end
    end
  end

  describe "same-separator merge compatibility" do
    let(:source) { container_with_separator(".") }
    let(:target) { container_with_separator(".") }

    before do
      source.namespace("one") { register("two", 2) }
      source.register("flat", "flat-value")
    end

    it "keeps the existing namespace prefix habit" do
      target.merge(source, namespace: "items")

      expect(target.resolve("items.one.two")).to eq(2)
      expect(target.resolve("items.flat")).to eq("flat-value")
    end

    it "still resolves full keys registered directly with dots" do
      target.merge(source)

      expect(target.resolve("one.two")).to eq(2)
      expect(target.resolve("flat")).to eq("flat-value")
    end

    it "keeps block conflict resolution with a namespace prefix" do
      target.register("items.flat", "original")

      target.merge(source, namespace: "items") { |_key, left, _right| left }

      expect(target.resolve("items.flat")).to eq("original")
      expect(target.resolve("items.one.two")).to eq(2)
    end
  end

  describe "lazy factories" do
    it "does not call factories while merging or listing keys" do
      calls = 0
      source = Dry::Container.new
      source.register("lazy") { calls += 1; "lazy-value" }
      source.namespace("worker") { register("stats") { calls += 1; 42 } }
      target = Dry::Container.new

      target.merge(source)
      expect(calls).to be(0)

      expect(target.keys).to include("lazy", "worker.stats")
      target.each_key { |_key| }
      expect(calls).to be(0)

      expect(target.resolve("lazy")).to eq("lazy-value")
      expect(target.resolve("worker.stats")).to eq(42)
      expect(calls).to be(2)
    end

    it "carries call: false procs across unchanged" do
      deferred = -> { "still a proc" }
      source = Dry::Container.new
      source.register("deferred", deferred, call: false)
      target = Dry::Container.new

      target.merge(source)

      item = target._container["deferred"]
      expect(item).to be_a(Dry::Container::Item::Callable)
      expect(item.options[:call]).to be(false)
      expect(target.resolve("deferred")).to be(deferred)
    end
  end

  describe "explicit separator options" do
    it "honors source_separator/target_separator and separator_map" do
      source = container_with_separator(":")
      source.namespace("alpha") { register("beta") { 1 } }
      target = container_with_separator("/")

      target.merge(source, separator_map: { ":" => "-" })
      expect(target.key?("alpha-beta")).to be(true)
      expect(target.resolve("alpha-beta")).to eq(1)

      other = container_with_separator(":")
      other.namespace("gamma") { register("delta") { 2 } }
      explicit = container_with_separator("/")
      explicit.merge(other, source_separator: ":", target_separator: "_")
      expect(explicit.resolve("gamma_delta")).to eq(2)
    end

    it "rejects unknown conflict policies" do
      expect { Dry::Container.new.merge(Dry::Container.new, on_conflict: :bogus) }
        .to raise_error(ArgumentError, /Unknown conflict policy/)
    end
  end

  describe "container copies" do
    it "copies declaration provenance through dup and clone" do
      source = container_with_separator(":")
      source.namespace("worker") { register("stats") { 1 } }

      duplicated = source.dup
      expect(duplicated.declaration_for("worker:stats")).to be_a(Dry::Container::Declaration)

      cloned = source.clone
      expect(cloned.declaration_for("worker:stats")).to be_a(Dry::Container::Declaration)

      duplicated.register("other", 2)
      expect(source.key?("other")).to be(false)
    end
  end
end
