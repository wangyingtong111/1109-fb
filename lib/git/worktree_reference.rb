# frozen_string_literal: true

module Git
  # A trackable reference to a linked worktree registered in a repository
  #
  # Where a {Git::WorktreeInfo} is a snapshot of what `git worktree list`
  # reported at one moment, a `WorktreeReference` identifies a worktree by the
  # name git registered for it under `$GIT_DIR/worktrees` and resolves it
  # against the repository each time it is read. The registration is the
  # worktree's identity: moving the worktree to another directory keeps it,
  # so the reference follows the move, while removing the worktree (or pruning
  # its administrative files) ends it, and resolving the reference then raises
  # {Git::WorktreeNotFoundError}.
  #
  # Because resolution matches the registered name rather than a list position
  # or the checked-out commit, reordering the worktree list or checking out
  # the same HEAD in two worktrees cannot make one reference resolve to the
  # other's worktree.
  #
  # Obtain a reference from
  # {Git::Repository::WorktreeOperations#worktree_reference}; opening a
  # worktree by its path with `Git.open` remains unchanged and does not
  # involve references.
  #
  # @example Follow a worktree across a move
  #   ref = repo.worktree_reference(repo.worktree_add('/tmp/feature'))
  #   repo.worktree_move(ref, '/tmp/feature-moved')
  #   ref.path    #=> "/tmp/feature-moved"
  #   ref.branch  #=> "refs/heads/feature"
  #
  # @example A removed worktree no longer resolves
  #   repo.worktree_remove(ref)
  #   ref.path    #=> raises Git::WorktreeNotFoundError
  #
  # @see Git::Repository::WorktreeOperations#worktree_reference
  # @see Git::Repository::WorktreeOperations#worktree_resolve
  #
  # @api public
  #
  # @!attribute [r] repository
  #   @return [Git::Repository] the repository the worktree is registered in
  #
  # @!attribute [r] name
  #   @return [String] the name git registered for the worktree (the directory
  #     name under `$GIT_DIR/worktrees`)
  #
  WorktreeReference = Data.define(:repository, :name) do
    # Resolve the reference against the repository's current worktree list
    #
    # @example
    #   ref.info #=> #<data Git::WorktreeInfo path="/tmp/feature-moved", ...>
    #
    # @return [Git::WorktreeInfo] the entry {#repository} currently reports
    #   for this worktree
    #
    # @raise [Git::WorktreeNotFoundError] if the worktree is no longer
    #   registered in the repository
    #
    def info = repository.worktree_resolve(self)

    # The directory the worktree currently occupies
    #
    # @example
    #   ref.path #=> "/tmp/feature-moved"
    #
    # @return [String] the worktree directory as git currently reports it
    #
    # @raise [Git::WorktreeNotFoundError] if the worktree is no longer
    #   registered in the repository
    #
    def path = info.path

    # The commit currently checked out in the worktree
    #
    # @example
    #   ref.head #=> "b8c63202c3c0ebd37b7e45fd0c22e6c20d5bead1"
    #
    # @return [String, nil] the full object ID of the worktree's HEAD
    #
    # @raise [Git::WorktreeNotFoundError] if the worktree is no longer
    #   registered in the repository
    #
    def head = info.head

    # The branch currently checked out in the worktree
    #
    # @example
    #   ref.branch #=> "refs/heads/feature"
    #
    # @return [String, nil] the full refname of the checked-out branch, or nil
    #   when HEAD is detached
    #
    # @raise [Git::WorktreeNotFoundError] if the worktree is no longer
    #   registered in the repository
    #
    def branch = info.branch

    # Returns the worktree's current path
    #
    # Lets a reference be passed directly to the worktree operations that take
    # a path, such as {Git::Repository::WorktreeOperations#worktree_move} and
    # {Git::Repository::WorktreeOperations#worktree_remove}. Unlike a path
    # captured as a string, the reference resolves when it is read, so it
    # follows the worktree across moves.
    #
    # @example
    #   ref.to_s #=> "/tmp/feature-moved"
    #
    # @return [String] the worktree directory as git currently reports it
    #
    # @raise [Git::WorktreeNotFoundError] if the worktree is no longer
    #   registered in the repository
    #
    def to_s = path
  end
end
