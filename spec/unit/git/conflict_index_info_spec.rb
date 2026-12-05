# frozen_string_literal: true

require 'spec_helper'
require 'git/conflict_index_info'

RSpec.describe Git::ConflictIndexInfo do
  let(:base_stage) { Git::IndexStageInfo.new(stage: 1, mode: '100644', sha: 'a' * 40) }
  let(:ours_stage) { Git::IndexStageInfo.new(stage: 2, mode: '100755', sha: 'b' * 40) }
  let(:theirs_stage) { Git::IndexStageInfo.new(stage: 3, mode: '100644', sha: 'c' * 40) }

  let(:described_instance) do
    described_class.new(
      path: 'lib/conflict.rb', base: base_stage, ours: ours_stage, theirs: theirs_stage,
      index_generation: 7
    )
  end

  describe '#initialize' do
    it 'stores every side and the captured index generation' do
      expect(described_instance).to have_attributes(
        path: 'lib/conflict.rb', base: base_stage, ours: ours_stage, theirs: theirs_stage,
        index_generation: 7
      )
    end

    it 'freezes the object and copies the path without freezing the original' do
      path = +'lib/conflict.rb'
      instance = described_class.new(
        path: path, base: nil, ours: nil, theirs: nil, index_generation: 1
      )

      expect(instance).to be_frozen
      expect(instance.path).to eq('lib/conflict.rb')
      expect(instance.path).to be_frozen
      expect(path).not_to be_frozen
    end
  end

  describe '#stage' do
    it 'returns the entry for each known role' do
      expect(described_instance.stage(:base)).to eq(base_stage)
      expect(described_instance.stage(:ours)).to eq(ours_stage)
      expect(described_instance.stage(:theirs)).to eq(theirs_stage)
    end

    it 'raises ArgumentError for an unknown role' do
      expect { described_instance.stage(:head) }.to raise_error(ArgumentError, /unknown conflict side/)
    end
  end

  describe '#stages' do
    it 'returns the present sides keyed by role in stage order' do
      expect(described_instance.stages).to eq(
        base: base_stage, ours: ours_stage, theirs: theirs_stage
      )
    end

    it 'omits sides that are absent' do
      conflict = described_class.new(
        path: 'mod.txt', base: base_stage, ours: nil, theirs: theirs_stage, index_generation: 2
      )

      expect(conflict.stages).to eq(base: base_stage, theirs: theirs_stage)
      expect(conflict.stages).to be_frozen
    end
  end

  describe 'side predicates' do
    it 'reports present sides' do
      expect(described_instance).to be_base
      expect(described_instance).to be_ours
      expect(described_instance).to be_theirs
    end

    it 'reports a missing side as absent' do
      conflict = described_class.new(
        path: 'mod.txt', base: base_stage, ours: nil, theirs: theirs_stage, index_generation: 2
      )

      expect(conflict).not_to be_ours
      expect(conflict).to be_base
      expect(conflict).to be_theirs
    end
  end

  describe '#missing_sides' do
    it 'is empty when every side has an entry' do
      expect(described_instance.missing_sides).to eq([])
    end

    it 'names a side deleted on the current branch' do
      conflict = described_class.new(
        path: 'mod.txt', base: base_stage, ours: nil, theirs: theirs_stage, index_generation: 2
      )

      expect(conflict.missing_sides).to eq([:ours])
    end

    it 'names the base for an add/add conflict and preserves role order' do
      conflict = described_class.new(
        path: 'added.txt', base: nil, ours: ours_stage, theirs: theirs_stage, index_generation: 3
      )

      expect(conflict.missing_sides).to eq([:base])
    end

    it 'lists every absent side in base, ours, theirs order' do
      conflict = described_class.new(
        path: 'only_theirs.txt', base: nil, ours: nil, theirs: theirs_stage, index_generation: 4
      )

      expect(conflict.missing_sides).to eq([:base, :ours])
      expect(conflict.missing_sides).to be_frozen
    end
  end
end
