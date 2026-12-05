# frozen_string_literal: true

require 'spec_helper'
require 'git/index_stage_info'

RSpec.describe Git::IndexStageInfo do
  let(:sha) { '36120c31fe6f51da48c4986e0bfebf6d82f3be9d' }
  let(:mode) { '100755' }
  let(:described_instance) { described_class.new(stage: 2, mode: mode, sha: sha) }

  describe '#initialize' do
    it 'stores the stage, mode, and sha' do
      expect(described_instance).to have_attributes(stage: 2, mode: '100755', sha: sha)
    end

    it 'freezes the object and its string members' do
      expect(described_instance).to be_frozen
      expect(described_instance.mode).to be_frozen
      expect(described_instance.sha).to be_frozen
    end

    it 'does not freeze the strings the caller passed in' do
      mode = +'100644'
      sha_text = +'a1b2'
      instance = described_class.new(stage: 1, mode: mode, sha: sha_text)

      expect(instance.mode).to eq('100644')
      expect(mode).not_to be_frozen
      expect(sha_text).not_to be_frozen
    end

    it 'rejects mutation of a string member' do
      expect { described_instance.mode << 'x' }.to raise_error(FrozenError)
    end
  end

  describe '#base?' do
    it 'is true only for stage 1' do
      expect(described_class.new(stage: 1, mode: '100644', sha: sha)).to be_base
      expect(described_instance).not_to be_base
    end
  end

  describe '#ours?' do
    it 'is true only for stage 2' do
      expect(described_instance).to be_ours
      expect(described_class.new(stage: 3, mode: '100644', sha: sha)).not_to be_ours
    end
  end

  describe '#theirs?' do
    it 'is true only for stage 3' do
      expect(described_class.new(stage: 3, mode: '100644', sha: sha)).to be_theirs
      expect(described_instance).not_to be_theirs
    end
  end
end
