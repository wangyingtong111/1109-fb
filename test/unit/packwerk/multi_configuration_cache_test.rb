# typed: true
# frozen_string_literal: true

require "test_helper"

module Packwerk
  # Exercises the on-disk cache without booting a full run context: two project
  # configurations sharing a single cache root are represented by distinct
  # configuration fingerprints.
  class MultiConfigurationCacheTest < Minitest::Test
    include StubConst

    setup do
      @cache_root = ROOT.join("tmp", "multi_configuration_cache", name.gsub(/\W+/, "_"))
      FileUtils.rm_rf(@cache_root)
      FileUtils.mkdir_p(@cache_root)

      @source_file = @cache_root.join("app.rb")
      @source_file.write("class Order; Cart; end")
    end

    teardown do
      FileUtils.rm_rf(@cache_root)
    end

    test "keeps a reusable result per configuration without them colliding" do
      cache_a = build_cache("config-a")
      cache_b = build_cache("config-b")

      invocations = Hash.new(0)

      # Build A, then B, against the exact same source file.
      result_a = cache_a.with_cache(@source_file.to_s) { invocations[:a] += 1; references("FromA") }
      result_b = cache_b.with_cache(@source_file.to_s) { invocations[:b] += 1; references("FromB") }

      # Alternate queries keep resolving to the configuration that produced them.
      result_a_again = cache_a.with_cache(@source_file.to_s) { invocations[:a] += 1; references("FromA") }
      result_b_again = cache_b.with_cache(@source_file.to_s) { invocations[:b] += 1; references("FromB") }
      result_a_round_trip =
        build_cache("config-a").with_cache(@source_file.to_s) { invocations[:a] += 1; references("FromA") }

      assert_equal({ a: 1, b: 1 }, invocations)
      assert_equal ["FromA"], result_a.map(&:constant_name)
      assert_equal ["FromB"], result_b.map(&:constant_name)
      assert_equal result_a, result_a_again
      assert_equal result_b, result_b_again
      assert_equal result_a, result_a_round_trip

      assert_equal ["config-a", "config-b"].sort, config_namespaces.sort
    end

    test "an entry that was never finished is not treated as an existing result" do
      cache_a = build_cache("config-a")
      entry_path = entry_path_for("config-a")

      # While a parse is still building its result, only a temporary file
      # exists and no completed entry can be read yet.
      FileUtils.mkdir_p(entry_path.dirname)
      temp_path = File.join(entry_path.dirname, ".packwerk-cache20260101-120000-abc123")
      File.write(temp_path, "{\"unfinished\":")

      invocations = 0
      result = build_cache("config-a").with_cache(@source_file.to_s) do
        invocations += 1
        references("Rebuilt")
      end

      assert_equal 1, invocations, "an unfinished temporary entry must not be read as a result"
      assert_equal ["Rebuilt"], result.map(&:constant_name)
      assert entry_path.exist?

      # A subsequent round now hits the completed entry; no temp files linger.
      hit_invocations = 0
      build_cache("config-a").with_cache(@source_file.to_s) do
        hit_invocations += 1
        references("Rebuilt")
      end

      assert_equal 0, hit_invocations
      assert entry_path.exist?
      # The successful parse produces its own completed entry and leaves no
      # temporary files of its own behind.
      own_temp_files = Dir.children(entry_path.dirname).grep(/^\.packwerk-cache\d{8}-/) - [File.basename(temp_path)]
      assert_equal [], own_temp_files
    end

    test "a failed write cleans up its temporary file and leaves no entry behind" do
      entry_path = entry_path_for("config-a")
      FileUtils.mkdir_p(entry_path.dirname)

      Tempfile.stubs(:new).returns(FailingTempfile.new(entry_path.dirname))

      assert_raises(StandardError) do
        build_cache("config-a").with_cache(@source_file.to_s) { references("FromA") }
      end

      refute entry_path.exist?
      assert_equal [], Dir.children(entry_path.dirname).grep(/^\.packwerk-cache\d{8}-/)
    end

    test "a corrupted entry falls back to a fresh parse instead of being reused" do
      cache_a = build_cache("config-a")
      cache_a.with_cache(@source_file.to_s) { references("FromA") }

      File.write(entry_path_for("config-a"), "{not valid json")

      invocations = 0
      result = build_cache("config-a").with_cache(@source_file.to_s) do
        invocations += 1
        references("Rebuilt")
      end

      assert_equal 1, invocations
      assert_equal ["Rebuilt"], result.map(&:constant_name)
      assert entry_path_for("config-a").exist?
    end

    test "updating one configuration only invalidates that configuration" do
      cache_a = build_cache("config-a")
      cache_b = build_cache("config-b")
      cache_a.with_cache(@source_file.to_s) { references("FromA") }
      cache_b.with_cache(@source_file.to_s) { references("FromB") }

      # Configuration A changes its reference discovery rules and gets a new fingerprint.
      cache_a_updated = build_cache("config-a-v2")
      switched_invocations = 0
      updated_result = cache_a_updated.with_cache(@source_file.to_s) do
        switched_invocations += 1
        references("FromAUpdated")
      end

      # B is still active and unaffected by A's update.
      b_invocations = 0
      b_result = build_cache("config-b").with_cache(@source_file.to_s) do
        b_invocations += 1
        references("FromB")
      end

      assert_equal 1, switched_invocations
      assert_equal 0, b_invocations
      assert_equal ["FromAUpdated"], updated_result.map(&:constant_name)
      assert_equal ["FromB"], b_result.map(&:constant_name)
      assert_equal ["config-a", "config-a-v2", "config-b"].sort, config_namespaces.sort
    end

    test "the automatic fingerprint changes with config contents and rule version" do
      config_one = @cache_root.join("one.yml")
      config_two = @cache_root.join("two.yml")
      config_one.write("cache: true\n")
      config_two.write("cache: true\nparallel: false\n")

      digest_one = digest_for(config_path: config_one.to_s)
      digest_one_duplicate = digest_for(config_path: config_one.to_s)
      digest_two = digest_for(config_path: config_two.to_s)

      assert_equal digest_one, digest_one_duplicate
      refute_equal digest_one, digest_two

      with_stubbed_const(Packwerk, :VERSION, "9.9.9") do
        digest_new_rules = digest_for(config_path: config_one.to_s)
        refute_equal digest_one, digest_new_rules
      end
    end

    test "a disabled cache always recomputes and writes nothing" do
      cache = Cache.new(
        enable_cache: false,
        cache_directory: @cache_root,
        config_path: nil,
        config_digest: "config-a",
      )

      invocations = 0
      block = -> { invocations += 1; references("FromA") }
      cache.with_cache(@source_file.to_s, &block)
      cache.with_cache(@source_file.to_s, &block)

      assert_equal 2, invocations
      assert_equal [], config_namespaces
    end

    private

    #: (String digest) -> Cache
    def build_cache(digest)
      Cache.new(
        enable_cache: true,
        cache_directory: @cache_root,
        config_path: nil,
        config_digest: digest,
      )
    end

    #: (config_path: String?) -> String
    def digest_for(config_path:)
      Cache.new(
        enable_cache: true,
        cache_directory: @cache_root,
        config_path: config_path,
      ).config_digest
    end

    #: (String digest) -> Pathname
    def entry_path_for(digest)
      cache = build_cache(digest)
      @cache_root.join(digest, cache.digest_for_string(@source_file.to_s))
    end

    #: -> Array[String]
    def config_namespaces
      Dir.children(@cache_root).select { |entry| File.directory?(@cache_root.join(entry)) }
    end

    #: (String constant_name) -> Array[UnresolvedReference]
    def references(constant_name)
      [
        UnresolvedReference.new(
          constant_name: constant_name,
          namespace_path: [],
          relative_path: "app.rb",
          source_location: Node::Location.new(1, 13),
        ),
      ]
    end

    # Stand-in for a Tempfile whose write never completes, mirroring a parse
    # interrupted while its cache entry is still being written.
    class FailingTempfile
      #: (Pathname dir) -> void
      def initialize(dir)
        @path = File.join(dir, ".packwerk-cache20260101-120000-failing")
        File.write(@path, "partial")
        @closed = false #: bool
      end

      #: -> String
      attr_reader :path

      #: (String _contents) -> void
      def write(_contents)
        raise StandardError, "write interrupted"
      end

      #: -> void
      def flush; end

      #: -> bool
      def closed?
        @closed
      end

      #: -> void
      def close
        @closed = true
      end
    end
  end
end
