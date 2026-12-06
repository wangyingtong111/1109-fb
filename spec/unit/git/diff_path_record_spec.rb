# frozen_string_literal: true

require 'spec_helper'
require 'git/diff_path_record'

RSpec.describe Git::DiffPathRecord do
  describe '#initialize' do
    it 'parses a similarity score from a raw rename token' do
      record = described_class.new(old_path: 'lib/part', new_path: 'tools/part', status: 'R100')

      expect(record).to have_attributes(status: 'R', similarity: 100, raw_status: 'R100')
    end

    it 'keeps an explicit similarity separate from the status code' do
      record = described_class.new(old_path: 'old.rb', new_path: 'new.rb', status: 'R', similarity: 87)

      expect(record).to have_attributes(status: 'R', similarity: 87, raw_status: 'R87')
    end

    it 'preserves a zero-padded score in the raw token' do
      record = described_class.new(old_path: 'lib/part', new_path: 'tools/part', status: 'R087')

      expect(record).to have_attributes(status: 'R', similarity: 87, raw_status: 'R087')
    end

    it 'accepts ordinary and one-sided status tokens' do
      modified = described_class.new(old_path: 'a.rb', new_path: 'a.rb', status: 'M')
      added = described_class.new(old_path: nil, new_path: 'new.rb', status: 'A')
      deleted = described_class.new(old_path: 'gone.rb', new_path: nil, status: 'D')

      expect(modified.raw_status).to eq('M')
      expect(modified).to be_modified
      expect(added).to be_added
      expect(deleted).to be_deleted
      expect(modified.status_symbol).to eq(:modified)
      expect(added.status_symbol).to eq(:added)
      expect(deleted.status_symbol).to eq(:deleted)

      type_changed = described_class.new(old_path: 'a', new_path: 'a', status: 'T')
      unknown = described_class.new(old_path: 'a', new_path: 'a', status: 'X')
      expect(type_changed.status_symbol).to eq(:type_changed)
      expect(unknown.status_symbol).to eq(:unknown)
    end
  end

  describe '#to_a' do
    it 'returns the old path, new path, and one-letter status' do
      record = described_class.new(old_path: 'lib/part', new_path: 'tools/part', status: 'R090')

      expect(record.to_a).to eq(['lib/part', 'tools/part', 'R'])
    end
  end

  describe '#to_h' do
    it 'exposes every paired field' do
      record = described_class.new(old_path: 'lib/part', new_path: 'tools/part', status: 'R100')

      expect(record.to_h).to eq(
        old_path: 'lib/part',
        new_path: 'tools/part',
        status: 'R',
        similarity: 100,
        raw_status: 'R100'
      )
    end
  end

  describe 'value equality' do
    it 'compares two independently parsed identical records as equal' do
      first = described_class.new(old_path: 'lib/part', new_path: 'tools/part', status: 'R100')
      second = described_class.new(old_path: 'lib/part', new_path: 'tools/part', status: 'R100')

      expect(first).to eq(second)
    end
  end

  describe 'predicates' do
    it 'identifies renames and copies' do
      rename = described_class.new(old_path: 'a', new_path: 'b', status: 'R090')
      copy = described_class.new(old_path: 'a', new_path: 'b', status: 'C75')

      expect(rename).to be_renamed.and be_move
      expect(rename.status_symbol).to eq(:renamed)
      expect(copy).to be_copied.and be_move
      expect(copy).not_to be_renamed
      expect(copy.status_symbol).to eq(:copied)
    end
  end

  describe '#matches_path_scope?' do
    subject(:record) do
      described_class.new(
        old_path: 'lib/project part',
        new_path: 'tools/project part',
        status: 'R100'
      )
    end

    it 'matches either endpoint in a directory scope' do
      expect(record.matches_path_scope?('lib')).to be true
      expect(record.matches_path_scope?('lib/')).to be true
      expect(record.matches_path_scope?('tools')).to be true
      expect(record.matches_path_scope?('tools/')).to be true
    end

    it 'matches exact paths containing spaces' do
      expect(record.matches_path_scope?('lib/project part')).to be true
      expect(record.matches_path_scope?('tools/project part')).to be true
    end

    it 'does not match a similarly prefixed but different directory' do
      expect(record.matches_path_scope?('library')).to be false
      expect(record.matches_path_scope?('tooling')).to be false
      expect(record.matches_path_scope?('unrelated/')).to be false
    end

    it 'accepts arrays, Pathname values, and an empty scope' do
      expect(record.matches_path_scope?(%w[docs/ tools/])).to be true
      expect(record.matches_path_scope?(Pathname.new('lib'))).to be true
      expect(record.matches_path_scope?(nil)).to be true
      expect(record.matches_path_scope?([])).to be true
    end

    it 'matches glob scopes against an endpoint' do
      expect(record.matches_path_scope?('lib/*')).to be true
      expect(record.matches_path_scope?('*/project part')).to be true
      expect(record.matches_path_scope?('other/*')).to be false
    end
  end
end
