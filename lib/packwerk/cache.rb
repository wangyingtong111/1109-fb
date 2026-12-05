# typed: strict
# frozen_string_literal: true

require "digest"
require "tempfile"

module Packwerk
  class Cache
    class CacheContents
      #: String
      attr_reader :file_contents_digest

      #: Array[UnresolvedReference]
      attr_reader :unresolved_references

      #: (file_contents_digest: String, unresolved_references: Array[UnresolvedReference]) -> void
      def initialize(file_contents_digest:, unresolved_references:)
        @file_contents_digest = file_contents_digest
        @unresolved_references = unresolved_references
      end

      class << self
        #: (String serialized_cache_contents) -> CacheContents
        def deserialize(serialized_cache_contents)
          cache_contents_json = JSON.parse(serialized_cache_contents)
          unresolved_references = cache_contents_json["unresolved_references"].map do |json|
            UnresolvedReference.new(
              constant_name: json["constant_name"],
              namespace_path: json["namespace_path"],
              relative_path: json["relative_path"],
              source_location: Node::Location.new(json["source_location"]["line"], json["source_location"]["column"],)
            )
          end

          CacheContents.new(
            file_contents_digest: cache_contents_json["file_contents_digest"],
            unresolved_references: unresolved_references,
          )
        end
      end

      #: (*untyped _args) -> String
      def to_json(*_args)
        JSON.generate({
          file_contents_digest: @file_contents_digest,
          unresolved_references: @unresolved_references.map do |ref|
            source_location = ref.source_location #: as !nil

            {
              constant_name: ref.constant_name,
              namespace_path: ref.namespace_path,
              relative_path: ref.relative_path,
              source_location: { line: source_location.line, column: source_location.column },
            }
          end,
        })
      end

      #: -> String
      def serialize
        to_json
      end
    end

    #: type cache_shape = Hash[String, CacheContents]

    #: (enable_cache: bool, cache_directory: Pathname, config_path: String?, ?config_digest: String?) -> void
    def initialize(enable_cache:, cache_directory:, config_path:, config_digest: nil)
      @enable_cache = enable_cache
      @cache = {} #: cache_shape
      @files_by_digest = {} #: Hash[String, String]
      @config_path = config_path
      @cache_directory = cache_directory
      @config_digest_override = config_digest

      if @enable_cache
        create_cache_directory!
      end
    end

    #: -> void
    def bust_cache!
      FileUtils.rm_rf(@cache_directory)
    end

    #: (String file_path) { -> Array[UnresolvedReference] } -> Array[UnresolvedReference]
    def with_cache(file_path, &block)
      return yield unless @enable_cache

      cache_location = cache_location_for(file_path)

      cache_contents = if cache_location.exist?
        begin
          CacheContents.deserialize(cache_location.read) #: CacheContents
        rescue JSON::ParserError
          # A partially written or corrupted entry must never be treated as a
          # valid result, so treat it the same as a cache miss.
          nil
        end
      end

      file_contents_digest = digest_for_file(file_path)

      if !cache_contents.nil? && cache_contents.file_contents_digest == file_contents_digest
        Debug.out("Cache hit for #{file_path}")

        cache_contents.unresolved_references
      else
        Debug.out("Cache miss for #{file_path}")

        unresolved_references = yield

        cache_contents = CacheContents.new(
          file_contents_digest: file_contents_digest,
          unresolved_references: unresolved_references,
        )
        write_cache_contents(cache_location, cache_contents)

        unresolved_references
      end
    end

    #: (String file) -> String
    def digest_for_file(file)
      digest_for_string(File.read(file))
    end

    #: (String str) -> String
    def digest_for_string(str)
      # MD5 appears to be the fastest
      # https://gist.github.com/morimori/1330095
      Digest::MD5.hexdigest(str)
    end

    # A fingerprint of everything that can change the references discovered for
    # a given source file. Each distinct set of parsing rules gets its own
    # namespace inside the shared cache directory, so results produced under
    # different project configurations are kept side by side and never collide.
    #
    # The Packwerk version is included so that when an upstream release changes
    # the reference discovery rules, entries written by the older code are
    # clearly separated from the new results instead of being mistaken for them.
    #: -> String
    def config_digest
      @config_digest_override || digest_for_string(
        [
          Packwerk::VERSION,
          @config_path.nil? ? nil : File.read(@config_path),
          YAML.dump(ActiveSupport::Inflector.inflections),
       ].join("\u0000")
      )
    end

    #: -> void
    def create_cache_directory!
      FileUtils.mkdir_p(@cache_directory)
    end

    private

    #: (String file_path) -> Pathname
    def cache_location_for(file_path)
      config_cache_directory.join(digest_for_string(file_path))
    end

    #: -> Pathname
    def config_cache_directory
      @cache_directory.join(config_digest)
    end

    # Write to a unique temporary file and atomically rename it into place. A
    # parse whose result is still being written therefore never exposes a
    # partial entry: other readers keep seeing no result (a miss) until the
    # rename completes. The temp file is removed if writing fails midway.
    #: (Pathname cache_location, CacheContents cache_contents) -> void
    def write_cache_contents(cache_location, cache_contents)
      FileUtils.mkdir_p(cache_location.dirname)

      tempfile = Tempfile.new(".packwerk-cache", cache_location.dirname)
      begin
        tempfile.write(cache_contents.serialize)
        tempfile.flush
        tempfile.close
        if cache_location.exist?
          # Another process may have produced the same entry while we were
          # parsing. Keep the existing result and discard our temp file rather
          # than overwriting it (on Windows, rename cannot replace a file).
          FileUtils.rm_f(tempfile.path)
        else
          File.rename(tempfile.path, cache_location.to_s)
        end
      rescue StandardError
        tempfile.close unless tempfile.closed?
        FileUtils.rm_f(tempfile.path)
        raise
      ensure
        tempfile.close unless tempfile.closed?
      end
    end
  end

  class Debug
    class << self
      #: (String out) -> void
      def out(out)
        if ENV["DEBUG_PACKWERK_CACHE"]
          puts(out)
        end
      end
    end
  end

  private_constant :Cache
  private_constant :Debug
end
