# frozen_string_literal: true

require 'spec_helper'
require 'git/repository'
require 'git/repository/status_operations'

# Integration tests for the read-only unmerged index preview.
#
# These build real merge conflicts and verify that {#conflict_index} reads the
# index (never the working tree or HEAD), keeps the three sides of one path
# together, reports one-sided deletes as a missing side, stays coherent across a
# resolution, and reads the per-worktree index independently in linked
# worktrees.
RSpec.describe Git::Repository::StatusOperations, :integration do
  include_context 'in an empty repository'

  let(:described_instance) { Git::Repository.new(execution_context: execution_context) }

  # Run a block that is expected to leave a merge conflict in the index
  def with_expected_merge_conflict
    yield
  rescue Git::FailedError
    # A content or delete/modify conflict exits non-zero; the unmerged index is
    # the state under test, so the failed merge is expected.
    nil
  end

  # Create divergent branches whose versions of `file` conflict, then merge
  def content_conflict(file, base_content, ours_content, theirs_content)
    write_file(file, base_content)
    repo.add(file)
    repo.commit('base')
    repo.branch_new('side')

    write_file(file, ours_content)
    repo.add(file)
    repo.commit('ours')

    repo.checkout('side')
    write_file(file, theirs_content)
    repo.add(file)
    repo.commit('theirs')
    repo.checkout('main')

    with_expected_merge_conflict { repo.merge('side') }
  end

  describe '#conflict_index' do
    context 'with a three-way content conflict and an unstaged manual edit' do
      before do
        content_conflict('conflict.txt', "base\n", "ours\n", "theirs\n")
        # An unstaged working-tree edit must not leak into the index preview.
        write_file('conflict.txt', "manual working tree edit\n")
      end

      it 'reports all three stages with their modes and object names from the index' do
        conflict = described_instance.conflict_index('conflict.txt')

        expect(conflict).to be_a(Git::ConflictIndexInfo)
        expect(conflict.missing_sides).to eq([])
        [conflict.base, conflict.ours, conflict.theirs].each do |stage|
          expect(stage.mode).to match(/\A100\d{3}\z/)
          expect(stage.sha).to match(/\A[0-9a-f]{40}\z/)
        end
        expect(conflict.ours.ours?).to be(true)
        expect(conflict.theirs.theirs?).to be(true)
      end

      it 'reads blob content from the index rather than the working tree' do
        expect(described_instance.conflict_index_blob('conflict.txt', :ours)).to eq("ours\n")
        expect(described_instance.conflict_index_blob('conflict.txt', :theirs)).to eq("theirs\n")
        expect(described_instance.conflict_index_blob('conflict.txt', :base)).to eq("base\n")
      end

      it 'reflects the resolved state on a second read without rewriting the first snapshot' do
        first = described_instance.conflict_index('conflict.txt')
        first_ours_sha = first.ours.sha

        # Resolve using only the index: stage a chosen version.
        write_file('conflict.txt', "resolved\n")
        repo.add('conflict.txt')

        expect(described_instance.status_info.unmerged.keys).to eq([])
        expect { described_instance.conflict_index('conflict.txt') }
          .to raise_error(Git::UnexpectedResultError, /no unmerged index entry/)

        # The earlier snapshot is untouched and still describes the conflict.
        expect(first.ours.sha).to eq(first_ours_sha)
        expect(first.missing_sides).to eq([])
      end
    end

    context 'with a modify/delete conflict' do
      before do
        write_file('mod.txt', "base\n")
        repo.add('mod.txt')
        repo.commit('base')
        repo.branch_new('side')

        repo.rm('mod.txt')
        repo.commit('delete on ours')

        repo.checkout('side')
        write_file('mod.txt', "theirs\n")
        repo.add('mod.txt')
        repo.commit('modify on theirs')
        repo.checkout('main')

        with_expected_merge_conflict { repo.merge('side') }
      end

      it 'marks the deleted current-branch side as missing and keeps the other sides' do
        conflict = described_instance.conflict_index('mod.txt')

        expect(conflict.ours).to be_nil
        expect(conflict.ours?).to be(false)
        expect(conflict.missing_sides).to eq([:ours])
        expect(conflict.base).not_to be_nil
        expect(conflict.theirs).not_to be_nil
      end

      it 'returns nil for the missing side without consulting HEAD or the worktree' do
        expect(described_instance.conflict_index_blob('mod.txt', :ours)).to be_nil
        expect(described_instance.conflict_index_blob('mod.txt', :theirs)).to eq("theirs\n")
      end
    end

    context 'with an executable-mode change on one side' do
      before do
        write_file('run.sh', "base\n")
        repo.add('run.sh')
        repo.commit('base')
        repo.branch_new('side')

        write_file('run.sh', "ours\n")
        repo.add('run.sh')
        # The filesystem on Windows does not carry the Unix executable bit, so
        # set the index mode through git itself rather than through File.chmod.
        execution_context.command_capturing('update-index', '--chmod=+x', 'run.sh', raise_on_failure: false)
        repo.commit('ours executable')

        repo.checkout('side')
        write_file('run.sh', "theirs\n")
        repo.add('run.sh')
        repo.commit('theirs')
        repo.checkout('main')

        with_expected_merge_conflict { repo.merge('side') }
      end

      it 'reports the differing mode per side' do
        conflict = described_instance.conflict_index('run.sh')

        expect(conflict.ours.mode).to eq('100755')
        expect(conflict.theirs.mode).to eq('100644')
      end
    end

    context 'when the recorded blob object cannot be read' do
      it 'distinguishes a missing object from a side that does not exist' do
        content_conflict('gone.txt', "base\n", "ours\n", "theirs\n")
        sha = described_instance.conflict_index('gone.txt').ours.sha

        # Remove the loose object for one side to simulate an unreadable object.
        object_path = File.join(repo_dir, '.git', 'objects', sha[0..1], sha[2..])
        FileUtils.rm_f(object_path)

        expect { described_instance.conflict_index_blob('gone.txt', :ours) }
          .to raise_error(Git::ObjectMissingError) { |error| expect(error.sha).to eq(sha) }
        # The index preview itself still works; only reading the blob fails.
        expect(described_instance.conflict_index('gone.txt')).to be_a(Git::ConflictIndexInfo)
      end
    end

    it 'still supports the ordinary single-status query alongside the preview' do
      content_conflict('status.txt', "base\n", "ours\n", "theirs\n")

      expect(described_instance.status_info.unmerged.keys).to eq(['status.txt'])
      expect(described_instance.status_info.unmerged?('status.txt')).to be(true)
      expect(described_instance.conflict_index('status.txt').path).to eq('status.txt')
    end
  end

  describe 'linked worktree index isolation' do
    let(:worktree_path) { File.join(repo_dir, '..', "linked-#{SecureRandom.hex(4)}") }
    let(:worktree_repo) { Git.open(worktree_path) }

    before do
      # Common ancestor with both files present.
      write_file('shared.txt', "shared base\n")
      write_file('mode.sh', "mode base\n")
      repo.add(all: true)
      repo.commit('base')

      # The main branch deletes shared.txt; the linked branch changes it.
      repo.branch_new('linked')
      repo.rm('shared.txt')
      repo.commit('main deletes shared')

      repo.checkout('linked')
      write_file('shared.txt', "linked shared\n")
      repo.add('shared.txt')
      repo.commit('linked shared change')
      repo.checkout('main')

      described_instance.worktree_add(worktree_path, 'linked')
    end

    after { FileUtils.rm_rf(worktree_path) }

    it 'keeps a distinct unmerged index per worktree and never cross-uses identities' do
      # Main worktree conflict: merging linked re-introduces a file main deleted.
      with_expected_merge_conflict { repo.merge('linked') }

      # Linked worktree conflict on the same path with the opposite orientation:
      # merging main (which deleted the file) into linked (which modified it).
      with_expected_merge_conflict { worktree_repo.merge('main') }

      expect(worktree_repo.execution_context.git_index_file)
        .not_to eq(described_instance.execution_context.git_index_file)

      # Take the linked worktree preview first, as the requirement orders it.
      linked = worktree_repo.conflict_index('shared.txt')
      main = described_instance.conflict_index('shared.txt')

      expect(linked.path).to eq('shared.txt')
      expect(main.path).to eq('shared.txt')
      # Main merged the branch that still has the file it deleted, so its "ours"
      # side is absent. The linked worktree merged the branch that deleted the
      # file, so its "theirs" side is absent.
      expect(main.missing_sides).to eq([:ours])
      expect(linked.missing_sides).to eq([:theirs])

      # The shared base object is identical, but the surviving sides are distinct.
      expect(main.base.sha).to eq(linked.base.sha)
      expect(linked.ours.sha).to match(/\A[0-9a-f]{40}\z/)
      expect(main.theirs).not_to be_nil

      # A missing side is never backfilled from HEAD or the working tree.
      expect(described_instance.conflict_index_blob('shared.txt', :ours)).to be_nil
      expect(worktree_repo.conflict_index_blob('shared.txt', :theirs)).to be_nil

      # Resolve only the main worktree conflict, through its index.
      write_file('shared.txt', "resolved in main\n")
      repo.add('shared.txt')
      expect(described_instance.status_info.unmerged.keys).to eq([])

      # The linked worktree index is untouched and still reports the conflict.
      expect(worktree_repo.status_info.unmerged.keys).to eq(['shared.txt'])
      reread_linked = worktree_repo.conflict_index('shared.txt')
      expect(reread_linked.missing_sides).to eq([:theirs])

      # The earlier linked snapshot is unchanged by the main worktree resolution.
      expect(linked.ours.sha).to eq(reread_linked.ours.sha)
    end

    it 'reports an executable mode change only in the worktree whose index carries it' do
      write_file('mode.sh', "main normal\n")
      repo.add('mode.sh')
      repo.commit('main normal mode')
      repo.branch_new('main-mode')

      File.write(File.join(worktree_path, 'mode.sh'), "linked executable\n", mode: 'wb')
      worktree_repo.add('mode.sh')
      worktree_repo.execution_context.command_capturing(
        'update-index', '--chmod=+x', 'mode.sh', raise_on_failure: false
      )
      worktree_repo.commit('linked executable mode')
      worktree_repo.branch_new('linked-mode')

      with_expected_merge_conflict { worktree_repo.merge('main-mode') }

      linked_mode = worktree_repo.conflict_index('mode.sh')
      expect(linked_mode.ours.mode).to eq('100755')
      expect(linked_mode.theirs.mode).to eq('100644')

      # The main worktree never had this conflict in its own index.
      expect(described_instance.status_info.unmerged.keys).to eq([])
      expect { described_instance.conflict_index('mode.sh') }
        .to raise_error(Git::UnexpectedResultError, /no unmerged index entry/)
    end
  end
end

