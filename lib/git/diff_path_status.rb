# frozen_string_literal: true

require_relative 'diff_path_record'

module Git
  # The files and their status (e.g., added, modified, deleted) between two commits
  #
  # @example Iterate over path statuses
  #   git = Git.open('/path/to/repo')
  #   git.diff_path_status.each { |path, status| puts "#{path}: #{status}" }
  #
  # @api public
  #
  class DiffPathStatus
    include Enumerable

    # Supplies pre-parsed paired records for the migration-oriented view
    #
    # @param records [Array<Git::DiffPathRecord>] the paired records
    #
    # @return [Array<Git::DiffPathRecord>]
    #
    attr_writer :records

    # Supplies a callable that lazily builds the paired records
    #
    # @param record_provider [#call, nil] a callable returning
    #   `Array<Git::DiffPathRecord>`
    #
    # @return [#call, nil]
    #
    attr_writer :record_provider

    # @private
    #
    # @param base_or_hash [Git::Repository, Hash{String => String}] either a
    #   repository object for legacy initialization or a pre-fetched name-status hash
    #
    # @param from [String, nil] the first commit/object to compare when using
    #   legacy initialization
    #
    # @param to [String, nil] the second commit/object to compare when using
    #   legacy initialization
    #
    # @param path_limiter [String, Pathname, Array, nil] path(s) to limit the
    #   diff when using legacy initialization
    #
    def initialize(base_or_hash, from = nil, to = nil, path_limiter = nil)
      @records = nil
      @record_provider = nil

      if base_or_hash.is_a?(Hash)
        # New form: pre-fetched hash passed directly from Git::Repository::Diffing
        @fetch_path_status = base_or_hash
      else
        # Legacy form: (base, from, to, path_limiter)
        # Used by Git::Diff#path_status_provider and direct instantiation in tests.
        initialize_legacy(base_or_hash, from, to, path_limiter)
      end
    end

    # Iterates over each file path and its status code
    #
    # @example Print each path and status
    #   diff_path_status.each { |path, status| puts "#{path}: #{status}" }
    #
    # @return [Enumerator, Hash{String => String}] an `Enumerator` when no block
    #   is given; the name-status hash when a block is given
    #
    # @yield [path, status] each file path with its git status code
    #
    # @yieldparam path [String] the file path relative to the repository root
    #
    # @yieldparam status [String] the git status code (e.g. `"M"`, `"A"`, `"D"`)
    #
    # @yieldreturn [void]
    #
    def each(&)
      return to_enum(__method__) unless block_given?

      fetch_path_status.each(&)
    end

    # Returns the name-status report as a hash
    #
    # @example Basic usage
    #   diff_path_status.to_h #=> { "README.md" => "M", "lib/foo.rb" => "A" }
    #
    # @return [Hash{String => String}] a mapping of file paths to their status codes
    #
    def to_h
      fetch_path_status
    end

    # Returns paired path records for the migration-oriented report
    #
    # Records are matched from the complete comparison before the configured
    # path scope is applied, so a rename crossing the selected directory
    # boundary remains one record carrying both endpoints. The hash mapping
    # from {#to_h} keeps its original one-path semantics and is unaffected.
    #
    # @example List paired records for a directory scope
    #   status = repo.diff_path_status('HEAD~1', 'HEAD', path_limiter: 'lib/')
    #   status.records.map(&:to_a)
    #   # => [["lib/part", "tools/part", "R"], ["lib/other.rb", "lib/other.rb", "M"]]
    #
    # @return [Array<Git::DiffPathRecord>] the paired records for the scope
    #
    def records
      @records ||=
        if @record_provider
          @record_provider.call
        elsif @base
          @base.diff_path_records(@from, @to, path_limiter: @path_limiter)
        else
          []
        end
    end
    alias migration_records records

    # Iterates over the paired path records
    #
    # @overload each_record
    #   @return [Enumerator<Git::DiffPathRecord>] an enumerator over records
    #
    # @overload each_record(&block)
    #   @yield [record] each paired path record
    #
    #   @yieldparam record [Git::DiffPathRecord] a paired diff record
    #
    #   @return [Array<Git::DiffPathRecord>] the records
    #
    def each_record(&)
      return enum_for(:each_record) unless block_given?

      records.each(&)
    end

    private

    # Lazily fetches and caches the path status from the repository
    #
    # @return [Hash{String => String}] a mapping of file paths to status codes
    #
    def fetch_path_status
      @fetch_path_status ||= @base.diff_path_status(@from, @to, path_limiter: @path_limiter).to_h
    end

    # Sets up legacy (base, from, to, path_limiter) instance state
    #
    # @param base [Git::Repository] the git object
    #
    # @param from [String] the first commit or object to compare
    #
    # @param to [String, nil] the second commit or object to compare
    #
    # @param path_limiter [String, Pathname, Array, nil] path(s) to limit the diff
    #
    # @return [void]
    #
    # @raise [ArgumentError] when `from` or `to` starts with `"-"`
    #
    def initialize_legacy(base, from, to, path_limiter)
      [from, to].compact.each do |arg|
        raise ArgumentError, "Invalid argument: '#{arg}'" if arg.start_with?('-')
      end
      @base = base
      @from = from
      @to = to
      @path_limiter = path_limiter
    end
  end
end
