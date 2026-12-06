# frozen_string_literal: true

module Git
  # One paired path entry in a migration-oriented diff report
  #
  # Unlike the one-path mapping returned by {Git::DiffPathStatus#to_h}, a record
  # retains both sides of a matched Git diff entry. For a rename or copy,
  # {#old_path} is the source path and {#new_path} is the destination path. For
  # a true addition or deletion the absent side is `nil`; an ordinary modification
  # carries the same path on both sides.
  #
  # Path scopes are applied *after* Git has completed rename/copy matching: the
  # command that builds the records is never limited by the display filter, so a
  # move crossing a module-directory boundary stays one complete record and is
  # shown whenever either endpoint belongs to the selected scope.
  #
  # @example A file moved from `lib/` to `tools/`
  #   record.old_path   # => "lib/part"
  #   record.new_path   # => "tools/part"
  #   record.status     # => "R"
  #   record.similarity # => 100
  #   record.raw_status # => "R100"
  #   record.to_a       # => ["lib/part", "tools/part", "R"]
  #
  # @api public
  #
  # @!attribute [r] old_path
  #   @return [String, nil] the source (before-change) path, or `nil` for an addition
  #
  # @!attribute [r] new_path
  #   @return [String, nil] the destination (after-change) path, or `nil` for a deletion
  #
  # @!attribute [r] status
  #   @return [String] the one-letter Git status code (`"A"`, `"M"`, `"D"`,
  #     `"R"`, `"C"`, or `"T"`)
  #
  # @!attribute [r] similarity
  #   @return [Integer, nil] rename/copy similarity percentage, when Git reported one
  #
  # @!attribute [r] raw_status
  #   @return [String] the original Git status token including any score
  #     (for example `"R100"` or the zero-padded `"R087"`)

  DiffPathRecord = Data.define(
    :old_path,
    :new_path,
    :status,
    :similarity,
    :raw_status
  ) do
    # Creates a paired path record
    #
    # @param old_path [String, nil] the source path
    #
    # @param new_path [String, nil] the destination path
    #
    # @param status [String] the raw Git status token, e.g. `"M"`, `"A"`, `"D"`,
    #   `"R"`, or `"R100"`
    #
    # @param similarity [Integer, nil] explicit similarity percentage; when
    #   omitted the score embedded in `status` (such as `100` from `"R100"`) is
    #   parsed
    #
    def initialize(old_path:, new_path:, status:, similarity: nil)
      code, token_similarity = parse_status_token(status)
      resolved_similarity = similarity || token_similarity
      raw_status = build_raw_status(status.to_s, code, resolved_similarity, token_similarity)

      super(
        old_path: old_path,
        new_path: new_path,
        status: code,
        similarity: resolved_similarity,
        raw_status: raw_status
      )
    end

    # Returns the compact `[old_path, new_path, status_code]` tuple
    #
    # @return [Array(String, String, String)]
    #
    def to_a
      [old_path, new_path, status]
    end

    # Returns the record as a hash
    #
    # @return [Hash{Symbol => Object}]
    #
    def to_h
      {
        old_path: old_path,
        new_path: new_path,
        status: status,
        similarity: similarity,
        raw_status: raw_status
      }
    end

    # The status as a symbol
    #
    # @return [Symbol] `:added`, `:modified`, `:deleted`, `:renamed`,
    #   `:copied`, `:type_changed`, or `:unknown`
    #
    def status_symbol
      case status
      when 'A' then :added
      when 'M' then :modified
      when 'D' then :deleted
      when 'R' then :renamed
      when 'C' then :copied
      when 'T' then :type_changed
      else :unknown
      end
    end

    # Whether this record is a rename
    #
    # @return [Boolean]
    #
    def renamed?
      status == 'R'
    end

    # Whether this record is a copy
    #
    # @return [Boolean]
    #
    def copied?
      status == 'C'
    end

    # Whether this record is a rename or copy
    #
    # @return [Boolean]
    #
    def move?
      renamed? || copied?
    end

    # Whether this record is a true addition (no source endpoint)
    #
    # @return [Boolean]
    #
    def added?
      status == 'A'
    end

    # Whether this record is a true deletion (no destination endpoint)
    #
    # @return [Boolean]
    #
    def deleted?
      status == 'D'
    end

    # Whether this record is an ordinary modification with both endpoints present
    #
    # @return [Boolean]
    #
    def modified?
      status == 'M'
    end

    # Whether either endpoint matches a literal repository path or directory scope
    #
    # A scope matches when it is exactly an endpoint path, when an endpoint lives
    # below the scope as a directory prefix (`lib` matches `lib/part`), or when
    # the scope contains glob metacharacters that match the endpoint. This uses
    # the same String/Pathname/Array value types as the existing
    # `path_limiter` option.
    #
    # @param pathspecs [String, Pathname, Array<String, Pathname>, nil] the
    #   path scope used to display already-matched records
    #
    # @return [Boolean]
    #
    def matches_path_scope?(pathspecs)
      scopes = Array(pathspecs).compact.map(&:to_s).reject(&:empty?)
      return true if scopes.empty?

      endpoints = [old_path, new_path].compact
      scopes.any? { |scope| endpoints.any? { |path| path_matches_scope?(path, scope) } }
    end

    private

    # Parses a raw Git status token into its one-letter code and optional score
    #
    # @param token [String] the raw status token
    #
    # @return [Array(String, Integer, nil)] `[status_code, similarity]`
    #
    def parse_status_token(token)
      text = token.to_s
      code = text[0].to_s
      score_text = text[1..]
      score = score_text.match?(/\A\d+\z/) ? score_text.to_i : nil
      [code, score]
    end

    # Reconstructs the canonical raw token, preserving Git's original spelling
    # (including a zero-padded score) when no explicit similarity overrides it
    #
    # @param original [String] the original token passed to the constructor
    #
    # @param code [String] the one-letter status code
    #
    # @param resolved_similarity [Integer, nil] the effective similarity
    #
    # @param token_similarity [Integer, nil] the score embedded in `original`
    #
    # @return [String]
    #
    def build_raw_status(original, code, resolved_similarity, token_similarity)
      return original if token_similarity
      return code if resolved_similarity.nil?

      "#{code}#{resolved_similarity}"
    end

    # Matches one endpoint path against one caller-supplied scope
    #
    # @param path [String] an endpoint path
    #
    # @param scope [String] a literal path, directory prefix, or glob pattern
    #
    # @return [Boolean]
    #
    def path_matches_scope?(path, scope)
      return true if path == scope

      directory_prefix = scope.end_with?('/') ? scope : "#{scope}/"
      return true if path.start_with?(directory_prefix)

      File.fnmatch?(scope, path, File::FNM_PATHNAME)
    end
  end
end
