# typed: strict
# frozen_string_literal: true

require "digest"
require "fileutils"
require "json"
require "objspace"
require "pathname"
require "securerandom"
require "time"

module Packwerk
  # Recoverable per-file progress for a batch dependency check.
  #
  # The ledger is the single authority for whether a planned file already has a
  # confirmed result. Completion is never inferred from the number of offenses
  # a previous run reported: a file that was checked and found clean is just as
  # completed as a file that produced violations.
  #
  # A confirmed entry is reused on a later run only when the verifiable source
  # identity (content digest of the actual file) and the relevant configuration
  # fingerprint (packwerk.yml plus every package.yml) are still the same valid
  # version. Changing one source file invalidates only that file's entry;
  # changing configuration invalidates the whole plan.
  module CheckProgress
    STATUS_PASSED = "passed"
    STATUS_INCOMPLETE = "incomplete"
    STATUS_FAILED = "failed"
    STATUS_PENDING = "pending"

    STORE_FILE_NAME = "check-progress.json"
    SCHEMA_VERSION = 1

    # Identity of one analyzed input and the configuration it was analyzed under.
    Identity = Struct.new(:source_digest, :config_digest, keyword_init: true)

    # One ledger entry for a planned file. `result` holds the exact array
    # returned by the file processor in memory; the persistent store encodes
    # reportable offense data as JSON.
    Entry = Struct.new(
      :path,
      :status,
      :source_digest,
      :config_digest,
      :result,
      :error_class,
      :error_message,
      :updated_at,
      keyword_init: true
    ) do
      #: (CheckProgress::Identity identity) -> bool
      def reusable?(identity)
        status == CheckProgress::STATUS_PASSED &&
          source_digest == identity.source_digest &&
          config_digest == identity.config_digest
      end
    end

    # In-memory per-plan state machine. A ledger can be shared between several
    # {ParseRun} instances that drive the same run context (the in-process
    # resume path), or backed by a {Store} for recovery across processes.
    class Ledger
      #: String?
      attr_reader :config_digest

      #: Hash[String, Entry]
      attr_reader :entries

      #: (?config_digest: String?) -> void
      def initialize(config_digest: nil)
        @config_digest = config_digest
        @entries = {}
        @store = nil #: Store?
      end

      #: (Store store) -> Ledger
      def attach_store(store)
        @store = store
        self
      end

      #: (String path, Entry entry) -> void
      def restore(path, entry)
        @entries[path] = entry
      end

      #: (String relative_file) -> Identity
      def identity_for(relative_file)
        Identity.new(
          source_digest: SourceIdentity.digest(relative_file),
          config_digest: @config_digest
        )
      end

      #: (String path) -> Entry?
      def entry_for(path)
        @entries[path]
      end

      #: (String path) -> String
      def status_for(path)
        @entries[path]&.status || CheckProgress::STATUS_PENDING
      end

      #: (String path, Identity identity) -> bool
      def reusable?(path, identity)
        @entries[path]&.reusable?(identity) || false
      end

      #: (String path) -> untyped
      def result_for(path)
        @entries[path]&.result
      end

      #: (String path, result: Array[untyped], identity: Identity) -> void
      def record_passed(path, result:, identity:)
        entry = Entry.new(
          path: path,
          status: CheckProgress::STATUS_PASSED,
          source_digest: identity.source_digest,
          config_digest: identity.config_digest,
          result: result,
          updated_at: now_iso
        )
        upsert(entry)
      end

      #: (String path, ?error: Exception?) -> void
      def mark_incomplete(path, error: nil)
        previous = @entries[path]
        identity = identity_for(path)
        entry = Entry.new(
          path: path,
          status: CheckProgress::STATUS_INCOMPLETE,
          source_digest: identity.source_digest || previous&.source_digest,
          config_digest: identity.config_digest,
          result: nil,
          error_class: error&.class&.name || previous&.error_class,
          error_message: error&.message || previous&.error_message,
          updated_at: now_iso
        )
        upsert(entry)
      end

      #: (String path, error: Exception) -> void
      def mark_failed(path, error:)
        identity = identity_for(path)
        entry = Entry.new(
          path: path,
          status: CheckProgress::STATUS_FAILED,
          source_digest: identity.source_digest,
          config_digest: identity.config_digest,
          result: nil,
          error_class: error.class.name,
          error_message: error.message,
          updated_at: now_iso
        )
        upsert(entry)
      end

      #: (Array[String] paths) -> Hash[String, String]
      def statuses_for(paths)
        paths.each_with_object({}) { |path, statuses| statuses[path] = status_for(path) }
      end

      #: (Array[String] paths) -> Hash[String, Integer]
      def counts(paths)
        counts = Hash.new(0) #: Hash[String, Integer]
        paths.each { |path| counts[status_for(path)] += 1 }
        counts
      end

      #: (Array[String] paths) -> bool
      def all_passed?(paths)
        paths.all? { |path| status_for(path) == CheckProgress::STATUS_PASSED }
      end

      #: () -> void
      def persist!
        @store&.save(self)
      end

      private

      #: (Entry entry) -> void
      def upsert(entry)
        @entries[entry.path] = entry
        persist!
      end

      #: () -> String
      def now_iso
        Time.now.utc.iso8601
      end
    end

    # Verifiable identity of a planned source file. Real files are identified by
    # their content digest; synthetic/relative inputs that do not exist on
    # disk fall back to a stable digest of the plan path so in-process probes
    # still get consistent identities.
    module SourceIdentity
      class << self
        #: (String relative_file) -> String
        def digest(relative_file)
          absolute_path = File.expand_path(relative_file)
          if File.file?(absolute_path)
            "sha256:#{Digest::SHA256.file(absolute_path).hexdigest}"
          else
            "path:#{Digest::SHA256.hexdigest(relative_file)}"
          end
        end
      end
    end

    # JSON-backed durable ledger. Writes are atomic (temp file + rename) so an
    # operator cancel or a crash never leaves a half-written progress file.
    class Store
      #: Pathname
      attr_reader :path

      #: (String | Pathname path) -> void
      def initialize(path)
        @path = Pathname.new(path)
      end

      #: () -> bool
      def exists?
        File.file?(@path)
      end

      #: (?config_digest: String?) -> Ledger
      def load_ledger(config_digest: nil)
        ledger = Ledger.new(config_digest: config_digest).attach_store(self)
        return ledger unless exists?

        data = JSON.parse(File.read(@path))
        (data["entries"] || {}).each do |path, record|
          entry = Entry.new(
            path: path,
            status: record["status"],
            source_digest: record["source_digest"],
            config_digest: record["config_digest"],
            result: decode_result(record["result"]),
            error_class: record["error_class"],
            error_message: record["error_message"],
            updated_at: record["updated_at"]
          )
          ledger.restore(path, entry)
        end
        ledger
      rescue JSON::ParserError, Errno::EIO
        # A corrupt or unreadable ledger must not block a fresh inspection.
        Ledger.new(config_digest: config_digest).attach_store(self)
      end

      #: (Ledger ledger) -> void
      def save(ledger)
        FileUtils.mkdir_p(@path.dirname)
        temporary_path = nil
        payload = {
          "schema_version" => SCHEMA_VERSION,
          "kind" => "packwerk-check-progress",
          "config_digest" => ledger.config_digest,
          "updated_at" => Time.now.utc.iso8601,
          "entries" => ledger.entries.transform_values { |entry| encode_entry(entry) },
        }
        temporary_path = @path.dirname.join(
          "#{@path.basename}.tmp-#{Process.pid}-#{SecureRandom.hex(4)}"
        )
        File.write(temporary_path, JSON.pretty_generate(payload))
        FileUtils.mv(temporary_path, @path)
      rescue StandardError
        FileUtils.rm_f(temporary_path) if temporary_path
        raise
      end

      private

      #: (Entry entry) -> Hash[String, untyped]
      def encode_entry(entry)
        {
          "status" => entry.status,
          "source_digest" => entry.source_digest,
          "config_digest" => entry.config_digest,
          "result" => encode_result(entry.result),
          "error_class" => entry.error_class,
          "error_message" => entry.error_message,
          "updated_at" => entry.updated_at,
        }
      end

      #: (untyped result) -> Array[Hash[String, untyped]]
      def encode_result(result)
        Array(result).map { |offense| encode_offense(offense) }
      end

      #: (untyped offense) -> Hash[String, untyped]
      def encode_offense(offense)
        case offense
        when String
          { "t" => "string", "v" => offense }
        when Packwerk::ReferenceOffense
          location = offense.location
          {
            "t" => "offense",
            "class" => "ReferenceOffense",
            "file" => offense.file,
            "message" => offense.message,
            "line" => location&.line,
            "column" => location&.column,
            "violation_type" => offense.violation_type,
          }
        when Packwerk::Offense
          location = offense.location
          {
            "t" => "offense",
            "class" => "Offense",
            "file" => offense.file,
            "message" => offense.message,
            "line" => location&.line,
            "column" => location&.column,
          }
        else
          { "t" => "value", "class" => offense.class.name, "v" => offense.to_s }
        end
      end

      #: (untyped records) -> Array[untyped]
      def decode_result(records)
        Array(records).map { |record| decode_offense(record) }
      end

      #: (Hash[String, untyped] record) -> untyped
      def decode_offense(record)
        case record["t"]
        when "string"
          record["v"]
        when "offense"
          location = if record["line"] && record["column"]
            Packwerk::Node::Location.new(record["line"], record["column"])
          end
          Packwerk::Offense.new(
            file: record["file"],
            message: record["message"],
            location: location
          )
        else
          record["v"]
        end
      end
    end

    class << self
      # Ledger shared by all {ParseRun} instances driven by the same run
      # context. This lets an in-process continuation reuse confirmed file
      # results even when the caller rebuilds the remaining file set.
      #: (untyped run_context) -> Ledger
      def ledger_for(run_context)
        registry[run_context] ||= Ledger.new
      end

      # Fingerprint of the configuration that affects dependency checking:
      # packwerk.yml and every package.yml defining package boundaries/rules.
      #: (String root_path) -> String
      def config_fingerprint(root_path)
        parts = [] #: Array[String]
        packwerk_config = File.join(root_path, "packwerk.yml")
        if File.file?(packwerk_config)
          parts << "packwerk.yml:#{Digest::SHA256.file(packwerk_config).hexdigest}"
        end
        package_configs(root_path).each do |package_config|
          relative = Pathname.new(package_config).relative_path_from(Pathname.new(root_path)).to_s
          parts << "#{relative}:#{Digest::SHA256.file(package_config).hexdigest}"
        end
        Digest::SHA256.hexdigest(parts.join("\n"))
      end

      private

      #: () -> ObjectSpace::WeakMap
      def registry
        @registry ||= ObjectSpace::WeakMap.new
      end

      #: (String root_path) -> Array[String]
      def package_configs(root_path)
        Dir.glob(File.join(root_path, "**", "package.yml")).sort.reject do |path|
          segments = Pathname.new(path).each_filename.to_a
          segments.any? { |segment| %w[.git tmp vendor node_modules].include?(segment) }
        end
      end
    end
  end
end
