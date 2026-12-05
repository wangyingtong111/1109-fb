# frozen_string_literal: true

module Git
  # Immutable value object for one side (stage) of an unmerged index entry
  #
  # A merge conflict stores up to three stages for a path in the index: stage 1
  # is the common merge base, stage 2 is the current branch ("ours"), and stage
  # 3 is the branch being merged ("theirs"). A {Git::IndexStageInfo} describes
  # one of those stages exactly as `git ls-files --unmerged` records it: the
  # stage number, the octal file mode, and the object name of the blob.
  #
  # A stage that does not participate in the conflict (for example, "ours"
  # when the path was deleted on the current branch but modified on the other
  # side) has no index entry, so it is represented by `nil` in
  # {Git::ConflictIndexInfo}, never by an {Git::IndexStageInfo} holding a zero
  # mode or the all-zero object name. This keeps "this side does not exist"
  # distinct from "an entry exists whose blob cannot be read".
  #
  # The value object is read-only and only reports what the index contains. It
  # never falls back to HEAD or the working tree to fill in a missing stage,
  # and it never reads blob content; use
  # {Git::Repository::StatusOperations#conflict_index_blob} for that.
  #
  # @example Inspect the "ours" stage of a conflict
  #   conflict = repo.conflict_index('lib/conflict.rb')
  #   conflict.ours.mode #=> "100755"
  #   conflict.ours.sha  #=> "8e18310fd281db911b2f0fb407077cdff7909b2b"
  #
  # @see Git::ConflictIndexInfo
  #
  # @see Git::Repository::StatusOperations#conflict_index
  #
  # @api public
  #
  # @!attribute [r] stage
  #
  #   @return [Integer] the merge stage number: 1 for the merge base, 2 for
  #     "ours" (the current branch), 3 for "theirs" (the branch being merged)
  #
  # @!attribute [r] mode
  #
  #   @return [String] the octal file mode recorded in the index (e.g.
  #     `"100644"` for a normal file or `"100755"` for an executable)
  #
  # @!attribute [r] sha
  #
  #   @return [String] the full object name of the blob recorded in the index
  #
  IndexStageInfo = Data.define(:stage, :mode, :sha) do
    # Creates a stage value object holding frozen copies of its String members
    #
    # @example Build a stage from an `git ls-files --unmerged` entry
    #   Git::IndexStageInfo.new(stage: 2, mode: '100755', sha: '8e18...')
    #
    # @param stage [Integer] the merge stage number (1, 2, or 3)
    #
    # @param mode [String] the octal file mode recorded in the index
    #
    # @param sha [String] the object name of the blob recorded in the index
    #
    def initialize(stage:, mode:, sha:)
      super(stage: stage, mode: mode.dup.freeze, sha: sha.dup.freeze)
    end

    # Returns `true` when this is the merge-base stage (stage 1)
    #
    # @example
    #   conflict.base.base? #=> true
    #
    # @return [Boolean] `true` for stage 1
    #
    def base? = stage == 1

    # Returns `true` when this is the "ours" stage (stage 2, the current branch)
    #
    # @example
    #   conflict.ours.ours? #=> true
    #
    # @return [Boolean] `true` for stage 2
    #
    def ours? = stage == 2

    # Returns `true` when this is the "theirs" stage (stage 3, the merged branch)
    #
    # @example
    #   conflict.theirs.theirs? #=> true
    #
    # @return [Boolean] `true` for stage 3
    #
    def theirs? = stage == 3
  end
end
