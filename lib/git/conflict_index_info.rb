# frozen_string_literal: true

require 'git/index_stage_info'

module Git
  # Immutable, read-only snapshot of the unmerged index entries for one path
  #
  # Holds the up to three {Git::IndexStageInfo} sides git records for a
  # conflicted path, keyed by their role rather than by a raw stage number:
  #
  # - {#base} (stage 1) is the common merge base
  # - {#ours} (stage 2) is the current branch ("ours")
  # - {#theirs} (stage 3) is the branch being merged ("theirs")
  #
  # A side that has no entry in the index is `nil`. That happens for one-sided
  # conflicts: when a path was added on only one branch there is no base, and
  # when a path was deleted on one side and modified on the other the deleted
  # side is absent. The predicate readers ({#base?}, {#ours?}, {#theirs?}) and
  # the {#missing_sides} list make it explicit which side is missing, so a
  # caller never has to compare a mode against `"000000"` or a SHA against the
  # all-zero object name to discover that.
  #
  # The object only mirrors the index. It is never populated from HEAD or the
  # working tree, and the blob bytes are not read here. Resolve the index and
  # call {Git::Repository::StatusOperations#conflict_index} again to get a fresh
  # snapshot; an earlier snapshot is left untouched by later index updates.
  #
  # @example A three-way content conflict
  #   conflict = repo.conflict_index('lib/conflict.rb')
  #   conflict.path            #=> "lib/conflict.rb"
  #   conflict.ours.sha        #=> "36120c31fe6f51da48c4986e0bfebf6d82f3be9d"
  #   conflict.missing_sides   #=> []
  #
  # @example A modify/delete conflict (the current branch deleted the path)
  #   conflict = repo.conflict_index('mod.txt')
  #   conflict.ours            #=> nil
  #   conflict.ours?           #=> false
  #   conflict.missing_sides   #=> [:ours]
  #
  # @see Git::IndexStageInfo
  #
  # @see Git::Repository::StatusOperations#conflict_index
  #
  # @api public
  #
  # @!attribute [r] path
  #
  #   @return [String] the repository-relative path of the conflicted entry
  #
  # @!attribute [r] base
  #
  #   @return [Git::IndexStageInfo, nil] the merge-base stage (stage 1), or
  #     `nil` when the path has no common ancestor entry (an add/add conflict)
  #
  # @!attribute [r] ours
  #
  #   @return [Git::IndexStageInfo, nil] the current-branch stage (stage 2), or
  #     `nil` when the path was deleted on the current branch
  #
  # @!attribute [r] theirs
  #
  #   @return [Git::IndexStageInfo, nil] the merged-branch stage (stage 3), or
  #     `nil` when the path was deleted on the branch being merged
  #
  # @!attribute [r] index_generation
  #
  #   @return [Integer] an opaque, deterministic value derived from the on-disk
  #     index files when the snapshot was read; two reads of an untouched index
  #     return the same value and any index rewrite produces a different value
  #
  ConflictIndexInfo = Data.define(:path, :base, :ours, :theirs, :index_generation) do
    # The role and stage number of every side a conflict can hold
    #
    # @return [Array<Array(Symbol, Integer)>] frozen `[role, stage]` pairs in
    #   stage order: base (1), ours (2), theirs (3)
    #
    SIDES = [[:base, 1], [:ours, 2], [:theirs, 3]].freeze

    # The role symbols, in stage order, used for role validation and lookups
    #
    # @return [Array<Symbol>] frozen `[:base, :ours, :theirs]`
    #
    ROLES = SIDES.map(&:first).freeze

    # Creates a conflict snapshot, freezing the path string and the stage objects
    #
    # Stage objects are expected to already be frozen {Git::IndexStageInfo}
    # values; `nil` marks a side that has no index entry.
    #
    # @example Build from parsed stages
    #   Git::ConflictIndexInfo.new(
    #     path: 'lib/conflict.rb', base: stage1, ours: stage2, theirs: stage3,
    #     index_generation: 7
    #   )
    #
    # @param path [String] the repository-relative path of the conflict
    #
    # @param base [Git::IndexStageInfo, nil] the stage-1 merge-base entry
    #
    # @param ours [Git::IndexStageInfo, nil] the stage-2 current-branch entry
    #
    # @param theirs [Git::IndexStageInfo, nil] the stage-3 merged-branch entry
    #
    # @param index_generation [Integer] the deterministic fingerprint value
    #   captured from the on-disk index at read time
    #
    def initialize(path:, base:, ours:, theirs:, index_generation:)
      super(path: path.dup.freeze, base: base, ours: ours, theirs: theirs,
            index_generation: index_generation)
    end

    # Returns the stage for the given role
    #
    # @example Look up a side by role
    #   conflict.stage(:ours) #=> #<data Git::IndexStageInfo stage=2, ...>
    #
    # @param side [Symbol] one of `:base`, `:ours`, or `:theirs`
    #
    # @return [Git::IndexStageInfo, nil] the stage for that role, or `nil` when
    #   the side has no index entry
    #
    # @raise [ArgumentError] when `side` is not one of the three roles
    #
    def stage(side)
      raise ArgumentError, "unknown conflict side: #{side.inspect}" unless ROLES.include?(side)

      public_send(side)
    end

    # Returns the stages that are present, keyed by role
    #
    # @example Iterate the sides that exist
    #   conflict.stages.each { |role, entry| puts "#{role}: #{entry.sha}" }
    #
    # @return [Hash{Symbol => Git::IndexStageInfo}] the present sides only, in
    #   base, ours, theirs order; the hash is frozen
    #
    def stages
      ROLES.filter_map { |side| [side, public_send(side)] if public_send(side) }.to_h.freeze
    end

    # Returns `true` when the merge-base side (stage 1) has an index entry
    #
    # @return [Boolean] `true` when {#base} is present
    #
    def base? = !base.nil?

    # Returns `true` when the current-branch side (stage 2) has an index entry
    #
    # @return [Boolean] `true` when {#ours} is present
    #
    def ours? = !ours.nil?

    # Returns `true` when the merged-branch side (stage 3) has an index entry
    #
    # @return [Boolean] `true` when {#theirs} is present
    #
    def theirs? = !theirs.nil?

    # Returns the roles that have no index entry for this path
    #
    # A missing side means the path does not exist on that side of the merge
    # (for example, an add/add conflict has no base, and a modify/delete
    # conflict is missing the side that deleted the path).
    #
    # @example A delete/modify conflict missing the "ours" side
    #   conflict.missing_sides #=> [:ours]
    #
    # @return [Array<Symbol>] the missing roles in `:base`, `:ours`,
    #   `:theirs` order; empty when all three sides are present
    #
    def missing_sides
      ROLES.reject { |side| public_send(side) }.freeze
    end
  end
end
