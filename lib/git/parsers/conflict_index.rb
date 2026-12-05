# frozen_string_literal: true

require 'git/errors'
require 'git/index_stage_info'

module Git
  module Parsers
    # Parser for `git ls-files --unmerged -z` output
    #
    # With `-z`, git emits one NUL-terminated record per unmerged index entry
    # in the form `<mode> SP <sha> SP <stage> TAB <path>`. Paths are verbatim
    # (never quoted) and may contain spaces or tabs, so each record is split
    # only on its first two spaces and the tab before the path.
    #
    # A conflicted path appears once per stage it holds (1, 2, or 3). Stages
    # that do not participate in the conflict have no record at all; the parser
    # therefore returns only the stages that exist and leaves grouping by path
    # to the caller.
    #
    # @example Parse unmerged entries
    #   Git::Parsers::ConflictIndex.parse(
    #     "100644 daf2... 1\tbase.txt\0" \
    #     "100644 3612... 2\tbase.txt\0"
    #   )
    #   #=> [["base.txt", #<data Git::IndexStageInfo stage=1, ...>], ...]
    #
    # @see https://git-scm.com/docs/git-ls-files git-ls-files documentation
    #
    # @api private
    #
    module ConflictIndex
      # Separator between records when `git ls-files -z` is used
      RECORD_SEPARATOR = "\0"

      # Separator between the mode/SHA/stage fields
      FIELD_SEPARATOR = ' '

      # Separator between the stage field and the path
      PATH_SEPARATOR = "\t"

      # Number of leading metadata fields (`<mode> <sha> <stage>`)
      METADATA_FIELD_COUNT = 3

      # The merge stage numbers git can report for an unmerged entry
      KNOWN_STAGES = [1, 2, 3].freeze

      module_function

      # Parse `git ls-files --unmerged -z` output into path/stage pairs
      #
      # Records are returned in the order git emitted them. When more than one
      # record names the same path (the normal conflict case), the path repeats
      # across the returned pairs; the caller groups them.
      #
      # @param stdout [String] the NUL-separated command output
      #
      # @return [Array<Array(String, Git::IndexStageInfo)>] one `[path, stage]`
      #   pair per unmerged index record
      #
      # @raise [Git::UnexpectedResultError] if a record does not match the
      #   `<mode> <sha> <stage>\t<path>` form or names an unknown stage
      #
      def parse(stdout)
        stdout.split(RECORD_SEPARATOR).reject(&:empty?).map { |record| parse_record(record) }
      end

      # Parse one record into a path and an {Git::IndexStageInfo}
      #
      # @param record [String] a single record without its NUL terminator
      #
      # @return [Array(String, Git::IndexStageInfo)] the `[path, stage]` pair
      #
      # @raise [Git::UnexpectedResultError] if the record is malformed
      #
      # @api private
      #
      def parse_record(record)
        metadata, path = record.split(PATH_SEPARATOR, 2)
        fields = metadata.nil? ? [] : metadata.split(FIELD_SEPARATOR, METADATA_FIELD_COUNT)
        raise Git::UnexpectedResultError, unexpected_record_error(record) unless valid?(fields, path)

        mode, sha, stage_text = fields
        stage = Integer(stage_text, exception: false)
        raise Git::UnexpectedResultError, unexpected_record_error(record) unless KNOWN_STAGES.include?(stage)

        [path, Git::IndexStageInfo.new(stage: stage, mode: mode, sha: sha)]
      end

      # Returns `true` when the split fields describe a well-formed record
      #
      # @param fields [Array<String>, nil] the mode, SHA, and stage fields
      #
      # @param path [String, nil] the path after the tab
      #
      # @return [Boolean] `true` when three metadata fields and a path exist
      #
      # @api private
      #
      def valid?(fields, path)
        fields.is_a?(Array) && fields.length == METADATA_FIELD_COUNT && !path.nil? && !path.empty?
      end

      # Build the error message for a record that cannot be parsed
      #
      # @param record [String] the offending record
      #
      # @return [String] the message
      #
      # @api private
      #
      def unexpected_record_error(record)
        "Unexpected entry in output from `git ls-files --unmerged -z`: #{record.inspect}"
      end
    end
  end
end
