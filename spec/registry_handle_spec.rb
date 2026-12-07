# frozen_string_literal: true
require "tmpdir"

RSpec.describe YARD::RegistryHandle do
  # Builds a complete yardoc index on disk from +source+ and returns its path.
  def build_index(dir, name, source, single_db: false)
    file = File.join(dir, "#{name}.yardoc")
    Registry.clear
    Registry.single_object_db = single_db
    YARD.parse_string(source)
    Registry.save(false, file)
    Registry.clear
    file
  end

  let(:version_one) do
    <<~RUBY
      class Worker
        # Read version one
        def read
          other
        end
      end
    RUBY
  end

  let(:version_two) do
    <<~RUBY
      class Worker
        # Read version two
        def read
          other
        end

        # The newly added helper in version two
        def other
        end
      end
    RUBY
  end

  around do |example|
    Dir.mktmpdir("yard-handle") do |dir|
      @dir = dir
      described_class.reset!
      example.run
      described_class.reset!
    end
  end

  let(:v1) { build_index(@dir, "v1", version_one) }
  let(:v2) { build_index(@dir, "v2", version_two) }

  describe ".open / #at" do
    it "reads objects from the index the handle was opened on" do
      handle = described_class.open(v1)
      expect(handle.at("Worker#read").docstring).to eq "Read version one"
      handle.close
    end

    it "keeps an open handle pinned to its index after the default switches" do
      described_class.switch_default(v1)
      request_one = described_class.open_default
      expect(request_one.at("Worker#read").docstring).to eq "Read version one"
      expect(request_one.at("Worker#other")).to be_nil

      described_class.switch_default(v2)

      expect(request_one.at("Worker#other")).to be_nil
      expect(request_one.at("Worker#read").docstring).to eq "Read version one"

      request_two = described_class.open_default
      expect(request_two.file).to eq v2
      expect(request_two.at("Worker#read").docstring).to eq "Read version two"
      expect(request_two.at("Worker#other")).not_to be_nil

      request_one.close
      request_two.close
    end

    it "resolves through each handle's own index independently" do
      described_class.switch_default(v1)
      request_one = described_class.open_default
      described_class.switch_default(v2)
      request_two = described_class.open_default

      expect(request_one.resolve(nil, "Worker#read").docstring).to eq "Read version one"
      expect(request_two.resolve(nil, "Worker#read").docstring).to eq "Read version two"

      request_one.close
      request_two.close
    end

    it "does not leak handle objects into the global registry" do
      handle = described_class.open(v2)
      handle.at("Worker#read")
      expect(Registry.at("Worker#read")).to be_nil
      handle.close
    end

    it "closes automatically when given a block" do
      returned = described_class.open(v1) do |handle|
        handle.at("Worker#read").docstring
      end
      expect(returned).to eq "Read version one"
      expect(described_class.instance_variable_get(:@entries)).to be_empty
    end

    it "is available through Registry.open_handle" do
      handle = Registry.open_handle(v1)
      expect(handle).to be_a(described_class)
      expect(handle.at("Worker#read").docstring).to eq "Read version one"
      handle.close
    end
  end

  describe "reference counting" do
    it "shares one store between handles on the same path" do
      first = described_class.open(v1)
      second = described_class.open(v1)
      entry = described_class.instance_variable_get(:@entries)[v1]
      expect(entry[:references]).to eq 2
      expect(first.send(:store)).to be second.send(:store)
      first.close
      expect(described_class.instance_variable_get(:@entries)).to have_key(v1)
      second.close
      expect(described_class.instance_variable_get(:@entries)).to be_empty
    end

    it "keeps both version resources alive until every handle closes" do
      request_one = described_class.open(v1)
      described_class.switch_default(v2)
      request_two = described_class.open_default
      entries = described_class.instance_variable_get(:@entries)
      expect(entries.keys.sort).to eq [v1, v2].sort

      request_one.close
      expect(entries).not_to have_key(v1)
      expect(entries).to have_key(v2)
      request_two.close
      expect(entries).to be_empty
    end

    it "treats closing twice as a no-op" do
      handle = described_class.open(v1)
      handle.close
      handle.close
      expect(described_class.instance_variable_get(:@entries)).to be_empty
    end

    it "raises IOError when reading from a closed handle" do
      handle = described_class.open(v1)
      handle.close
      expect { handle.at("Worker#read") }.to raise_error(IOError)
    end
  end

  describe "read errors" do
    it "raises Errno::ENOENT for a missing index" do
      expect { described_class.open(File.join(@dir, "missing.yardoc")) }
        .to raise_error(Errno::ENOENT)
    end

    it "raises IncompleteIndexError when the index lacks a completion lock" do
      incomplete = File.join(@dir, "incomplete.yardoc")
      FileUtils.mkdir_p(File.join(incomplete, "objects"))
      expect { described_class.open(incomplete) }
        .to raise_error(YARD::IncompleteIndexError)
    end

    it "raises when a processing lock marks the index as still being written" do
      building = build_index(@dir, "building", version_one)
      FileUtils.touch(File.join(building, "processing"))
      expect { described_class.open(building) }
        .to raise_error(YARD::IncompleteIndexError)
    end
  end

  describe ".open_default / last good index" do
    it "falls back to the last good index when the new default is unreadable" do
      described_class.switch_default(v2)
      good = described_class.open_default
      expect(good.file).to eq v2
      good.close

      incomplete = File.join(@dir, "broken.yardoc")
      FileUtils.mkdir_p(File.join(incomplete, "objects"))
      described_class.switch_default(incomplete)

      fallback = described_class.open_default
      expect(fallback.file).to eq v2
      expect(described_class.last_good_file).to eq v2
      fallback.close
    end

    it "raises the underlying error when no good index exists" do
      described_class.switch_default(File.join(@dir, "never.yardoc"))
      expect { described_class.open_default }.to raise_error(Errno::ENOENT)
    end
  end

  describe "cross-object references" do
    it "binds deserialized stubs to the handle in a single object db" do
      source = <<~RUBY
        module MixinOne
          def shared; end
        end

        class Base
          include MixinOne
        end
      RUBY
      file = build_index(@dir, "cross", source, :single_db => true)
      handle = described_class.open(file)
      expect(handle.at("Base").instance_mixins.map(&:path)).to eq ["MixinOne"]
      handle.close
    end

    it "isolates stub references between concurrently open indexes" do
      first_source = <<~RUBY
        module ModA; end
        class Base; include ModA; end
      RUBY
      second_source = <<~RUBY
        module ModB; end
        class Base; include ModB; end
      RUBY
      first = build_index(@dir, "a", first_source, :single_db => true)
      second = build_index(@dir, "b", second_source, :single_db => true)

      handle_a = described_class.open(first)
      handle_b = described_class.open(second)
      expect(handle_a.at("Base").instance_mixins.map(&:path)).to eq ["ModA"]
      expect(handle_b.at("Base").instance_mixins.map(&:path)).to eq ["ModB"]
      handle_a.close
      handle_b.close
    end
  end

  describe "ordinary single-index workflow" do
    it "leaves Registry.load_yardoc behavior unchanged" do
      Registry.load_yardoc(v1)
      expect(Registry.at("Worker#read").docstring).to eq "Read version one"
      Registry.clear
    end
  end
end
