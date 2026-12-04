# frozen_string_literal: true

require 'spec_helper'

RSpec.describe Git::WorktreeReference do
  let(:repository) { instance_double(Git::Repository) }
  let(:name) { 'feature' }

  describe '#initialize' do
    subject(:reference) { described_class.new(repository: repository, name: name) }

    it 'stores the repository and the registered name' do
      expect(reference).to have_attributes(repository: repository, name: 'feature')
    end
  end

  describe '#info' do
    subject(:info) { reference.info }

    let(:reference) { described_class.new(repository: repository, name: name) }
    let(:worktree_info) { instance_double(Git::WorktreeInfo) }

    it 'resolves the reference against the repository' do
      expect(repository).to receive(:worktree_resolve).with(reference).and_return(worktree_info)

      expect(info).to equal(worktree_info)
    end

    context 'when the worktree is no longer registered' do
      it 'propagates the Git::WorktreeNotFoundError' do
        allow(repository).to receive(:worktree_resolve)
          .with(reference)
          .and_raise(Git::WorktreeNotFoundError, 'no worktree registered as "feature"')

        expect { info }.to raise_error(Git::WorktreeNotFoundError)
      end
    end
  end

  describe 'attribute delegation' do
    subject(:reference) { described_class.new(repository: repository, name: name) }

    let(:info) do
      Git::WorktreeInfo.new(
        path: '/tmp/feature-moved',
        head: 'b8c63202c3c0ebd37b7e45fd0c22e6c20d5bead1',
        branch: 'refs/heads/feature',
        bare: false, detached: false, locked: false, lock_reason: nil,
        prunable: false, prune_reason: nil
      )
    end

    before { allow(repository).to receive(:worktree_resolve).with(reference).and_return(info) }

    it 'returns the current path, head, and branch of the resolved entry' do
      expect(reference.path).to eq('/tmp/feature-moved')
      expect(reference.head).to eq('b8c63202c3c0ebd37b7e45fd0c22e6c20d5bead1')
      expect(reference.branch).to eq('refs/heads/feature')
    end
  end

  describe '#to_s' do
    subject(:reference) { described_class.new(repository: repository, name: name) }

    let(:info) do
      Git::WorktreeInfo.new(
        path: '/tmp/feature-moved',
        head: 'b8c63202c3c0ebd37b7e45fd0c22e6c20d5bead1',
        branch: 'refs/heads/feature',
        bare: false, detached: false, locked: false, lock_reason: nil,
        prunable: false, prune_reason: nil
      )
    end

    before { allow(repository).to receive(:worktree_resolve).with(reference).and_return(info) }

    it 'returns the current path so the reference can stand in for a worktree path' do
      expect(reference.to_s).to eq('/tmp/feature-moved')
    end
  end

  describe '#==' do
    it 'equals another reference with the same repository and name' do
      expect(described_class.new(repository: repository, name: 'feature')).to(
        eq(described_class.new(repository: repository, name: 'feature'))
      )
    end

    it 'does not equal a reference with a different name' do
      expect(described_class.new(repository: repository, name: 'feature')).not_to(
        eq(described_class.new(repository: repository, name: 'other'))
      )
    end
  end
end
