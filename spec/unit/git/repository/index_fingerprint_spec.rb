# frozen_string_literal: true

require 'spec_helper'
require 'git/repository'
require 'git/repository/status_operations'

RSpec.describe Git::Repository::StatusOperations do
  describe Git::Repository::StatusOperations.const_get(:Private).const_get(:IndexFingerprint) do
    let(:fingerprint_class) do
      Git::Repository::StatusOperations.const_get(:Private).const_get(:IndexFingerprint)
    end

    let(:signatures) do
      [
        ['/repo/.git/index', 100, 1_700_000_000_000],
        ['/repo/.git/sharedindex.abc', 250, 1_700_000_000_100]
      ]
    end

    let(:described_instance) { fingerprint_class.new(signatures) }

    describe '#initialize' do
      it 'freezes itself and sorts signatures by path' do
        unsorted = fingerprint_class.new(signatures.reverse)

        expect(described_instance).to be_frozen
        expect(unsorted.signatures).to eq(described_instance.signatures)
        expect(described_instance.signatures).to be_frozen
      end
    end

    describe '#==' do
      it 'is equal for the same signatures regardless of input order' do
        expect(described_instance).to eq(fingerprint_class.new(signatures.reverse))
      end

      it 'is not equal when a file size or mtime differs' do
        changed_size = fingerprint_class.new([['/repo/.git/index', 101, 1_700_000_000_000]])
        changed_mtime = fingerprint_class.new([['/repo/.git/index', 100, 1_700_000_000_001]])

        expect(described_instance).not_to eq(changed_size)
        expect(described_instance).not_to eq(changed_mtime)
      end

      it 'is not equal to an object of another class' do
        expect(described_instance).not_to eq('not a fingerprint')
      end

      it 'treats #eql? the same as #==' do
        expect(described_instance).to be_eql(fingerprint_class.new(signatures))
      end
    end

    describe '#hash' do
      it 'is equal for equal fingerprints and usable as a hash key' do
        lookup = { described_instance => :value }

        expect(described_instance.hash).to eq(fingerprint_class.new(signatures).hash)
        expect(lookup[fingerprint_class.new(signatures)]).to eq(:value)
      end
    end

    describe '#generation' do
      it 'is deterministic for the same signatures' do
        expect(described_instance.generation).to eq(fingerprint_class.new(signatures).generation)
      end

      it 'changes when an index file changes' do
        changed = fingerprint_class.new([['/repo/.git/index', 101, 1_700_000_000_000]])

        expect(changed.generation).not_to eq(described_instance.generation)
      end

      it 'is an integer' do
        expect(described_instance.generation).to be_an(Integer)
      end
    end
  end
end
