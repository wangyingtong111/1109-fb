# frozen_string_literal: true

require 'digest'
require 'git/commands/cat_file/raw'
require 'git/commands/ls_files'
require 'git/commands/rev_parse'
require 'git/commands/status'
require 'git/conflict_index_info'
require 'git/escaped_path'
require 'git/index_stage_info'
require 'git/parsers/conflict_index'
require 'git/parsers/status'
require 'git/status_info'

module Git
  class Repository
    # Facade methods for repository-status operations
    #
    # Provides methods for querying the state of the repository: checking
    # whether any commits exist, listing untracked working-tree files, and
    # listing files tracked in the index.
    #
    # Included by {Git::Repository}.
    #
    # @api private
    #
    module StatusOperations
      # Returns `true` if the repository has no commits yet
      #
      # Checks whether `HEAD` can be resolved to a commit object. A brand-new
      # repository (or one created with `git checkout --orphan`) where no commit
      # has been made yet will have no commits.
      #
      # @example Check whether a repository is empty
      #   repo.no_commits? #=> true   # freshly initialized, no commits yet
      #   repo.no_commits? #=> false  # at least one commit exists
      #
      # @return [Boolean] `true` when the repository has no commits, `false` otherwise
      #
      # @raise [Git::FailedError] if git exits with a non-zero exit status other
      #   than when the repository has no commits
      #
      def no_commits?
        Git::Commands::RevParse.new(@execution_context).call('HEAD', verify: true)
        false
      rescue Git::FailedError => e
        raise unless e.result.status.exitstatus == 128 &&
                     e.result.stderr == 'fatal: Needed a single revision'

        true
      end

      # List all files in the working tree that are not tracked by git
      #
      # Runs `git ls-files --others --exclude-standard` from the working tree
      # root and returns an array of repository-relative file paths. Files that
      # match `.gitignore` or other standard exclusion rules are omitted.
      #
      # @example Get untracked files
      #   repo.untracked_files #=> ["new_feature.rb", "tmp/debug.log"]
      #
      # @example No untracked files
      #   repo.untracked_files #=> []
      #
      # @return [Array<String>] repository-relative paths of untracked,
      #   non-ignored files; empty when there are none
      #
      # @raise [Git::FailedError] if git exits with a non-zero exit status
      #
      def untracked_files
        Git::Commands::LsFiles.new(@execution_context).call(
          others: true, exclude_standard: true, chdir: @execution_context.git_work_dir
        ).stdout.split("\n").map { |f| Private.unescape_quoted_path(f) }
      end

      # Returns a {Git::StatusInfo} describing the index and working tree state
      #
      # Runs `git status` in porcelain v2 format with NUL-separated entries and
      # every untracked file listed individually, then reads `core.ignoreCase`
      # as a boolean so that the path predicates on the result compare paths the
      # way git does in this repository. Every entry type git reports is
      # represented, including renames, copies, and merge conflicts. Clean
      # tracked paths are not reported by `git status`, so they are absent from
      # the result; {#ls_files} lists them.
      #
      # @example Check which files are modified
      #   repo.status_info.changed
      #   #=> { "lib/foo.rb" => #<data Git::StatusFileInfo path="lib/foo.rb", ...> }
      #
      # @example Check for untracked files
      #   repo.status_info.untracked.keys #=> ["new_file.rb"]
      #
      # @example Check one path
      #   repo.status_info.changed?('lib/foo.rb') #=> true
      #
      # @example Iterate over every entry
      #   repo.status_info.files.each do |file|
      #     puts "#{file.index_status}#{file.worktree_status} #{file.path}"
      #   end
      #
      # @return [Git::StatusInfo] the status of the repository
      #
      # @raise [Git::FailedError] if git exits with a non-zero exit status
      #
      # @see https://git-scm.com/docs/git-status git-status
      #
      def status_info
        result = Git::Commands::Status.new(@execution_context).call(
          porcelain: 'v2', z: true, untracked_files: 'all'
        )
        files = Git::Parsers::Status.parse(result.stdout)
        ignore_case = config_get('core.ignoreCase', type: 'bool')&.value == 'true'
        Git::StatusInfo.new(files: files, ignore_case: ignore_case)
      end

      # Returns a read-only snapshot of the unmerged index entries for one path
      #
      # Reads the index through `git ls-files --unmerged` and groups the stage
      # records for `path` into a {Git::ConflictIndexInfo} holding the merge base
      # (stage 1), "ours" (stage 2), and "theirs" (stage 3) sides. A side with no
      # index entry is `nil` — this is how one-sided conflicts report the side
      # that added or deleted the path — and {Git::ConflictIndexInfo#missing_sides}
      # names those sides explicitly. The data comes only from the index: HEAD
      # and the working tree are never consulted to fill in a gap, and no blob
      # content is read (use {#conflict_index_blob} for that).
      #
      # The read is coherent. The on-disk index fingerprint is captured before
      # and after the read; if another process rewrites the index in between,
      # the read is retried rather than returning a mixture of two index
      # generations. A snapshot already handed to a caller is never rewritten by
      # a later index change, so resolving the conflict and calling again returns
      # a fresh object reflecting the resolved state.
      #
      # In a linked worktree the execution context's own index (the per-worktree
      # index under `.git/worktrees/...`) is read, so the same path can carry a
      # different conflict in each worktree without the two being confused.
      #
      # @example Inspect a conflicted path
      #   conflict = repo.conflict_index('lib/conflict.rb')
      #   conflict.ours.mode #=> "100644"
      #   conflict.ours.sha  #=> "36120c31fe6f51da48c4986e0bfebf6d82f3be9d"
      #
      # @example A modify/delete conflict missing the current-branch side
      #   conflict = repo.conflict_index('mod.txt')
      #   conflict.ours          #=> nil
      #   conflict.missing_sides #=> [:ours]
      #
      # @param path [String] the repository-relative path to inspect
      #
      # @return [Git::ConflictIndexInfo] the three-side index snapshot for `path`
      #
      # @raise [Git::UnexpectedResultError] if the path has no unmerged entry, or
      #   the index cannot be read coherently after the maximum retries
      #
      # @raise [Git::FailedError] if git exits with a non-zero exit status
      #
      # @see #conflict_index_blob
      #
      # @see https://git-scm.com/docs/git-ls-files git-ls-files documentation
      #
      def conflict_index(path)
        snapshot = read_coherent_unmerged_index
        stages = snapshot.fetch(:stages).fetch(path) do
          raise Git::UnexpectedResultError, "no unmerged index entry for #{path.inspect}"
        end

        Git::ConflictIndexInfo.new(
          path: path,
          base: stages[1],
          ours: stages[2],
          theirs: stages[3],
          index_generation: snapshot.fetch(:fingerprint).generation
        )
      end

      # Reads the blob recorded for one side of an unmerged path
      #
      # Resolves `side` (`:base`, `:ours`, or `:theirs`) to the stage's object
      # name through a fresh {#conflict_index} read and returns that blob's
      # content. When the side has no index entry (a one-sided add or delete),
      # this returns `nil` without reading any object, so a missing side is
      # distinct from a present blob whose object cannot be read, which raises
      # {Git::ObjectMissingError}. The working tree and HEAD are never used as a
      # substitute.
      #
      # @example Read the current-branch version of a conflict
      #   repo.conflict_index_blob('lib/conflict.rb', :ours) #=> "ours content"
      #
      # @example A side that does not exist
      #   repo.conflict_index_blob('mod.txt', :ours) #=> nil
      #
      # @param path [String] the repository-relative path of the conflict
      #
      # @param side [Symbol] one of `:base`, `:ours`, or `:theirs`
      #
      # @return [String, nil] the blob content, or `nil` when that side has no
      #   index entry
      #
      # @raise [ArgumentError] when `side` is not one of the three roles
      #
      # @raise [Git::ObjectMissingError] when the index names a blob for the side
      #   but git cannot read that object from the object store
      #
      # @raise [Git::UnexpectedResultError] if the path has no unmerged entry
      #
      # @raise [Git::FailedError] if git exits with a non-zero exit status for a
      #   reason other than a missing object
      #
      # @see #conflict_index
      #
      def conflict_index_blob(path, side)
        stage = conflict_index(path).stage(side)
        return nil if stage.nil?

        read_blob(stage.sha)
      end

      # List all files tracked in the index
      #
      # Runs `git ls-files --stage` under the given `location` and returns a
      # hash keyed by file path with per-file index metadata.
      #
      # @example List all indexed files in the working tree
      #   repo.ls_files
      #   #=> { "README.md" => { path: "README.md", mode_index: "100644",
      #   #=>                    sha_index: "abc123...", stage: "0" }, ... }
      #
      # @example List indexed files under a specific directory
      #   repo.ls_files('lib/')
      #   #=> { "lib/git.rb" => { path: "lib/git.rb", ... }, ... }
      #
      # @param location [String, nil] the path to restrict the listing to;
      #   defaults to `'.'` (all tracked files) when `nil`
      #
      # @return [Hash{String => Hash}] a hash of index entries keyed by file path
      #
      #   Each value is a Hash with the following keys:
      #   * `:path` [String] the file path
      #   * `:mode_index` [String] the file's index mode (e.g. `"100644"`)
      #   * `:sha_index` [String] the file's index SHA
      #   * `:stage` [String] the merge stage (`"0"` for normal entries)
      #
      # @raise [Git::FailedError] if git exits with a non-zero exit status
      #
      def ls_files(location = nil)
        location ||= '.'
        {}.tap do |files|
          Git::Commands::LsFiles.new(@execution_context).call(location, stage: true).stdout.split("\n").each do |line|
            info, file = Private.split_status_line(line)
            mode, sha, stage = info.split
            files[file] = { path: file, mode_index: mode, sha_index: sha, stage: stage }
          end
        end
      end

      # Number of coherent-read attempts before a concurrent index change is surfaced
      #
      # Each attempt re-reads the index fingerprint before and after the
      # `git ls-files` invocation. Two attempts are enough to cover a single
      # rewrite racing the first read; the cap keeps a perpetually churned index
      # from looping forever.
      MAX_CONFLICT_READ_ATTEMPTS = 2
      private_constant :MAX_CONFLICT_READ_ATTEMPTS

      # Read every unmerged index entry, retrying if the index changes mid-read
      #
      # The index fingerprint is taken before the command and checked against a
      # fresh fingerprint afterward. A mismatch means another process rewrote the
      # index while git was reading it, so the output could combine two
      # generations; the read is retried instead of being returned.
      #
      # @return [Hash{Symbol => Object}] `:stages`, a hash keyed by path whose
      #   values map stage number to {Git::IndexStageInfo}, and `:fingerprint`,
      #   the {IndexFingerprint} the read is consistent with
      #
      # @raise [Git::UnexpectedResultError] if the fingerprint never stays stable
      #   across {MAX_CONFLICT_READ_ATTEMPTS} attempts
      #
      # @api private
      #
      def read_coherent_unmerged_index
        MAX_CONFLICT_READ_ATTEMPTS.times do
          before = index_fingerprint
          result = Git::Commands::LsFiles.new(@execution_context).call(
            unmerged: true, z: true
          )
          after = index_fingerprint

          next unless before == after

          stages = group_unmerged_stages(Git::Parsers::ConflictIndex.parse(result.stdout))
          return { stages: stages, fingerprint: after }
        end

        raise Git::UnexpectedResultError,
              'the index changed while reading unmerged entries; retry the conflict index read'
      end

      # Group parsed path/stage pairs into a per-path hash of stage entries
      #
      # @param pairs [Array<Array(String, Git::IndexStageInfo)>] the parser output
      #
      # @return [Hash{String => Hash{Integer => Git::IndexStageInfo}}] entries
      #   keyed first by path and then by stage number
      #
      # @api private
      #
      def group_unmerged_stages(pairs)
        pairs.each_with_object({}) do |(path, stage), grouped|
          (grouped[path] ||= {})[stage.stage] = stage
        end
      end

      # Fingerprint the on-disk index so a concurrent rewrite can be detected
      #
      # The fingerprint covers the index file git resolves for this worktree and,
      # when a split index is in use, every `sharedindex.*` file it references.
      # Size and last-modified time together change whenever git rewrites any of
      # those files, which is the only event that can make an in-flight read mix
      # two index generations.
      #
      # @return [IndexFingerprint] the current fingerprint
      #
      # @api private
      #
      def index_fingerprint
        index_path = resolve_index_path
        files = [index_path].concat(shared_index_paths(index_path))
        Private::IndexFingerprint.new(files.filter_map { |path| file_signature(path) })
      end

      # Resolve the absolute path of the index file for this execution context
      #
      # Linked worktrees keep their index under `.git/worktrees/<name>/index`,
      # which `git rev-parse --git-path index` resolves correctly for the
      # context's `GIT_DIR` and `GIT_INDEX_FILE` environment.
      #
      # @return [String] the absolute index file path
      #
      # @api private
      #
      def resolve_index_path
        configured = @execution_context.git_index_file
        return File.expand_path(configured) if configured

        result = Git::Commands::RevParse.new(@execution_context).call(git_path: 'index')
        File.expand_path(result.stdout.chomp)
      end

      # List the split-index shared files that accompany `index_path`
      #
      # @param index_path [String] the resolved index file path
      #
      # @return [Array<String>] absolute paths of any `sharedindex.*` files
      #
      # @api private
      #
      def shared_index_paths(index_path)
        Dir.glob('sharedindex.*', base: File.dirname(index_path)).map do |name|
          File.join(File.dirname(index_path), name)
        end
      end

      # Build the size/mtime signature of one index file
      #
      # @param path [String] the file path
      #
      # @return [Array(String, Integer, Integer), nil] `[path, size, mtime_nsec]`
      #   where `mtime_nsec` is the modification time in nanoseconds, or `nil`
      #   when the file is temporarily absent
      #
      # @api private
      #
      def file_signature(path)
        stat = File.stat(path)
        [path, stat.size, stat.mtime_nsec]
      rescue Errno::ENOENT
        nil
      end

      # Read a blob by object name, distinguishing a missing object from other failures
      #
      # `git cat-file -e` exits 1 specifically when the object cannot be read.
      # That case becomes {Git::ObjectMissingError}; any other non-zero status
      # propagates as the command's usual {Git::FailedError}.
      #
      # @param sha [String] the object name of the blob
      #
      # @return [String] the blob content
      #
      # @raise [Git::ObjectMissingError] when the object cannot be read
      #
      # @api private
      #
      def read_blob(sha)
        ensure_object_present!(sha)
        Git::Commands::CatFile::Raw.new(@execution_context).call(sha, p: true).stdout
      end

      # Verify that an object can be read, raising {Git::ObjectMissingError} if not
      #
      # @param sha [String] the object name to check
      #
      # @return [void]
      #
      # @raise [Git::ObjectMissingError] when `git cat-file -e` reports the
      #   object is absent or unreadable
      #
      # @api private
      #
      def ensure_object_present!(sha)
        Git::Commands::CatFile::Raw.new(@execution_context).call(sha, e: true)
      rescue Git::FailedError => e
        raise unless e.result.status.exitstatus == 1

        raise Git::ObjectMissingError, sha
      end

      # Private helpers local to {Git::Repository::StatusOperations}
      #
      # @api private
      #
      module Private
        module_function

        # Immutable fingerprint of the on-disk index files at one point in time
        #
        # Holds the ordered `[path, size, mtime]` signatures of the index file
        # and any split-index shared files. Two fingerprints are equal only when
        # every file has the same size and modification time, so a rewrite that
        # races an unmerged-entry read changes the fingerprint and the read is
        # retried. The synthetic {#generation} is a deterministic digest of the
        # signatures, exposed on {Git::ConflictIndexInfo} as an opaque value that
        # changes whenever the index changes.
        #
        # @api private
        #
        class IndexFingerprint
          # @param signatures [Array<Array(String, Integer, Integer)>] ordered
          #   `[path, size, mtime]` triples for the index files
          #
          def initialize(signatures)
            @signatures = signatures.sort_by(&:first).freeze
            freeze
          end

          # @return [Integer] an opaque value derived from the file signatures;
          #   stable for an unchanged index and different after a rewrite
          #
          #   Computed from the path, size, and mtime of every index file with
          #   a deterministic hash, so the same on-disk index yields the same
          #   value across processes (unlike {Object#hash}, which Ruby seeds
          #   randomly per process).
          #
          def generation
            digest = Digest::SHA256.new
            @signatures.each { |path, size, mtime| digest.update("#{path}\0#{size}\0#{mtime}\0") }
            digest.hexdigest.to_i(16)
          end

          # @return [Boolean] `true` when both fingerprints describe the same
          #   index files with the same size and modification time
          #
          def ==(other)
            other.is_a?(self.class) && other.signatures == signatures
          end

          alias eql? ==

          # @return [Integer] the hash code matching {#==}
          #
          def hash
            signatures.hash
          end

          # @return [Array<Array(String, Integer, Integer)>] the frozen signatures
          #
          attr_reader :signatures
        end

        # Split a tab-delimited status line from `git ls-files --stage` output
        #
        # The output format is `<mode> <sha> <stage>\t<file>`. Quoted file paths
        # (which git uses when the path contains non-ASCII or special characters)
        # are unescaped before being returned. `line` is assumed to be non-empty
        # because `git ls-files --stage` never emits blank lines.
        #
        # @param line [String] a single line of git ls-files output
        #
        # @return [Array<String>] the tab-delimited parts with the last part
        #   unescaped when it was git-quoted
        #
        def split_status_line(line)
          parts = line.split("\t")
          parts[-1] = unescape_quoted_path(parts[-1])
          parts
        end

        # Unescape a git-quoted path
        #
        # Git wraps paths containing non-ASCII or special characters in
        # double-quotes and octal-escapes each byte. This method strips the
        # surrounding quotes and delegates unescaping to {Git::EscapedPath}.
        #
        # @param path [String] the path as it appears in git output
        #
        # @return [String] the unescaped path
        #
        def unescape_quoted_path(path)
          if path.start_with?('"') && path.end_with?('"')
            Git::EscapedPath.new(path[1..-2]).unescape
          else
            path
          end
        end
      end

      private_constant :Private
    end
  end
end
