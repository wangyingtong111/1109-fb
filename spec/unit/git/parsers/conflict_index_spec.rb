# frozen_string_literal: true

require 'spec_helper'
require 'git/parsers/conflict_index'

RSpec.describe Git::Parsers::ConflictIndex do
  let(:sha1) { 'daf2ffb1ff4a305fd3df5a94a92af37147c68f5c' }
  let(:sha2) { '36120c31fe6f51da48c4986e0bfebf6d82f3be9d' }
  let(:sha3) { '83f1c97484468f8cb46d06dec52855a43b503e0d' }

  describe '.parse' do
    it 'parses the three stages of a content conflict in git order' do
      stdout = [
        "100644 #{sha1} 1\tbase.txt",
        "100644 #{sha2} 2\tbase.txt",
        "100644 #{sha3} 3\tbase.txt"
      ].join("\0") + "\0"

      pairs = described_class.parse(stdout)

      expect(pairs.map(&:first)).to eq(%w[base.txt base.txt base.txt])
      expect(pairs.map { |_path, stage| stage.stage }).to eq([1, 2, 3])
      expect(pairs[1][1]).to have_attributes(stage: 2, mode: '100644', sha: sha2)
    end

    it 'preserves the executable mode on a stage' do
      stdout = "100755 #{sha2} 2\trun.sh\0"

      path, stage = described_class.parse(stdout).first

      expect(path).to eq('run.sh')
      expect(stage.mode).to eq('100755')
    end

    it 'keeps a path containing spaces and tabs intact with -z output' do
      stdout = "100644 #{sha1} 1\tdir name/file name.txt\0"

      path, stage = described_class.parse(stdout).first

      expect(path).to eq('dir name/file name.txt')
      expect(stage).to be_a(Git::IndexStageInfo)
    end

    it 'returns only the stages that exist for a one-sided delete' do
      stdout = "100644 #{sha1} 1\tmod.txt\0" \
               "100644 #{sha3} 3\tmod.txt\0"

      pairs = described_class.parse(stdout)

      expect(pairs.map { |_path, stage| stage.stage }).to eq([1, 3])
    end

    it 'returns an empty array for empty output' do
      expect(described_class.parse('')).to eq([])
    end

    it 'ignores a trailing NUL separator' do
      expect(described_class.parse("100644 #{sha1} 1\ta.rb\0\0")).to contain_exactly(
        ['a.rb', an_object_having_attributes(stage: 1)]
      )
    end

    it 'raises UnexpectedResultError for a record without a tab' do
      expect { described_class.parse("100644 #{sha1} 1 a.rb\0") }
        .to raise_error(Git::UnexpectedResultError, /Unexpected entry/)
    end

    it 'raises UnexpectedResultError for a record with too few fields' do
      expect { described_class.parse("100644 #{sha1}\ta.rb\0") }
        .to raise_error(Git::UnexpectedResultError, /Unexpected entry/)
    end

    it 'raises UnexpectedResultError for a record with no metadata' do
      expect { described_class.parse("\ta.rb\0") }
        .to raise_error(Git::UnexpectedResultError, /Unexpected entry/)
    end

    it 'raises UnexpectedResultError for a blank record with no tab separator' do
      expect { described_class.parse("100644\0") }
        .to raise_error(Git::UnexpectedResultError, /Unexpected entry/)
    end

    it 'raises UnexpectedResultError for an empty path' do
      expect { described_class.parse("100644 #{sha1} 1\t\0") }
        .to raise_error(Git::UnexpectedResultError, /Unexpected entry/)
    end

    it 'raises UnexpectedResultError for a stage outside 1..3' do
      expect { described_class.parse("100644 #{sha1} 0\ta.rb\0") }
        .to raise_error(Git::UnexpectedResultError, /Unexpected entry/)
    end

    it 'raises UnexpectedResultError for a non-numeric stage' do
      expect { described_class.parse("100644 #{sha1} x\ta.rb\0") }
        .to raise_error(Git::UnexpectedResultError, /Unexpected entry/)
    end
  end
end
