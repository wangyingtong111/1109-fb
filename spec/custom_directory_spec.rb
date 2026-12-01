# frozen_string_literal: true

require 'spec_helper'

describe ISO3166::CustomDirectory do
  let(:levels) { %w[region city community] }
  let(:directory) { described_class.new(allowed_levels: levels) }

  let(:parent_row) do
    { code: 'R1', country: 'cn', name: 'North Region', type: 'region', level: 'region' }
  end
  let(:child_row) do
    { code: 'C1', country: 'cn', name: 'Lakeside Community', type: 'community',
      level: 'community', parent_code: 'R1' }
  end

  describe '#plan (preflight isolation)' do
    it 'reviews the batch without exposing entries on the live directory' do
      plan = directory.plan([parent_row, child_row], source_file: 'imports/batch1.xlsx')

      expect(plan).to be_valid
      expect(directory.find('CN', 'R1')).to be_nil
      expect(directory.find('CN', 'C1')).to be_nil
      expect(directory.current_version).to eq(0)
    end

    it 'keeps the source file location on the plan so a failure can be fixed' do
      bad = [child_row.merge(parent_code: 'MISSING')]
      plan = directory.plan(bad, source_file: 'imports/broken.xlsx')

      expect(plan).not_to be_valid
      expect(plan.errors.first.source_file).to eq('imports/broken.xlsx')
      expect(plan.errors.first.line_number).to eq(1)
    end

    it 'still accepts a single entry without hierarchy data (legacy one-by-one registration)' do
      plan = directory.plan([{ code: 'SOLO', country: 'cn', name: 'Solo Area', type: 'region' }])

      expect(plan).to be_valid
      expect { plan.commit }.to change(directory, :current_version).by(1)
    end
  end

  describe '#commit and relation lookup' do
    it 'publishes the whole batch and records child then parent relations' do
      snapshot = directory.plan([child_row, parent_row], source_file: 'b.xlsx').commit

      expect(snapshot.version).to eq(1)
      child = directory.find('CN', 'C1')
      expect(child.parent).to eq(directory.find('CN', 'R1'))
      expect(directory.current.relation?(['CN', 'C1'], ['CN', 'R1'])).to be(true)
    end

    it 'resolves two rows given in child then parent order within the same file' do
      plan = directory.plan([child_row, parent_row], source_file: 'same_file.xlsx')

      expect(plan.relations).to eq([[['CN', 'C1'], ['CN', 'R1']]])
      plan.commit
      expect(directory.current.entries.keys).to include(['CN', 'C1'], ['CN', 'R1'])
    end

    it 'does not publish anything when the batch is invalid' do
      plan = directory.plan([child_row.merge(parent_code: 'GHOST')])

      expect(plan).not_to be_valid
      expect { plan.commit }.to raise_error(ArgumentError)
      expect(directory.find('CN', 'C1')).to be_nil
    end

    it 'only changes the live read-back when the newly selected file is retried' do
      failed = directory.plan([child_row.merge(parent_code: 'GHOST')], source_file: 'imports/a.xlsx')
      expect(failed).not_to be_valid

      retry_plan = directory.plan([parent_row, child_row], source_file: 'imports/b.xlsx')
      expect(retry_plan.source_file).to eq('imports/b.xlsx')
      retry_plan.commit

      expect(directory.current.source_file).to eq('imports/b.xlsx')
      expect(directory.find('CN', 'C1').parent.code).to eq('R1')
    end
  end

  describe 'cycle detection' do
    it 'reports the two sources of a mutual cycle' do
      rows = [
        parent_row.merge(parent_code: 'C1'),
        child_row
      ]
      plan = directory.plan(rows, source_file: 'imports/cycle.xlsx')

      expect(plan).not_to be_valid
      expect(plan.cycle_sources).to contain_exactly(['CN', 'C1'], ['CN', 'R1'])
      expect(plan.errors.map(&:reason)).to all(eq(:cyclic_hierarchy))
    end

    it 'keeps the previously committed snapshot readable after a failed cycle batch' do
      directory.plan([parent_row, child_row]).commit
      readable = directory.current

      directory.plan([parent_row.merge(parent_code: 'C1'), child_row])

      expect(readable.find('CN', 'C1').parent.code).to eq('R1')
      expect(directory.find('CN', 'C1').parent.code).to eq('R1')
    end
  end

  describe 'short code scoping' do
    before do
      directory.plan([
        { code: 'X1', country: 'cn', name: 'CN area', type: 'region', level: 'region' }
      ]).commit
    end

    it 'resolves an explicit parent reference within the same country' do
      plan = directory.plan([
        { code: 'X2', country: 'cn', name: 'CN child', type: 'city', level: 'city', parent_code: 'X1' }
      ])

      expect(plan).to be_valid
      expect(directory.plan([
        { code: 'X2', country: 'cn', name: 'CN child', type: 'city', level: 'city', parent_code: 'X1' }
      ]).commit.find('CN', 'X2').parent.code).to eq('X1')
    end

    it 'never uses a same short code from another country as the default fallback' do
      directory.plan([
        { code: 'X1', country: 'jp', name: 'JP area', type: 'region', level: 'region' }
      ]).commit

      expect(directory.ambiguous_code?('X1')).to be(true)
      expect(directory.find_by_code('X1')).to be_nil

      cross_country = directory.plan([
        { code: 'Y1', country: 'us', name: 'US child', type: 'city', level: 'city', parent_code: 'X1' }
      ])
      expect(cross_country).not_to be_valid
      expect(cross_country.errors.map(&:reason)).to include(:unknown_parent)
    end
  end

  describe 'level validation and parent migration' do
    before do
      directory.plan([
        { code: 'OLD', country: 'cn', name: 'Old Region', type: 'region', level: 'region' },
        { code: 'KID', country: 'cn', name: 'Kid', type: 'community', level: 'community', parent_code: 'OLD' }
      ]).commit
    end

    it 'rejects a level outside the allowed hierarchy' do
      plan = directory.plan([
        { code: 'BAD', country: 'cn', name: 'Bad', type: 'galaxy', level: 'galaxy' }
      ])

      expect(plan).not_to be_valid
      expect(plan.errors.map(&:reason)).to include(:disallowed_level)
    end

    it 'tracks children that move with the migrated parent and references kept for history' do
      directory.plan([
        { code: 'NEWP', country: 'cn', name: 'New Parent', type: 'region', level: 'region' }
      ]).commit

      plan = directory.plan([
        { code: 'OLD', country: 'cn', name: 'Old Region', type: 'city', level: 'city', parent_code: 'NEWP' }
      ])

      expect(plan).to be_valid
      expect(plan.moves).to include(['CN', 'KID'])
      plan.commit
      expect(directory.find('CN', 'KID').parent.code).to eq('OLD')
    end

    it 'keeps historical attribution for a child not re-transmitted when its parent moves country identity' do
      plan = directory.plan([
        { code: 'OLD', country: 'jp', name: 'Migrated Region', type: 'region', level: 'region' }
      ])

      expect(plan).to be_valid
      historical = plan.historical_references
      expect(historical).to include(['CN', 'KID'])
    end
  end

  describe 'versioned snapshots' do
    before do
      @v1 = directory.plan([
        { code: 'R1', country: 'cn', name: 'V1 Name', type: 'region', level: 'region' }
      ]).commit
      directory.plan([
        { code: 'R1', country: 'cn', name: 'V2 Name', type: 'city', level: 'city' }
      ]).commit
    end

    it 'keeps objects read from an older receipt interpretable against their snapshot' do
      old_entry = @v1.find('CN', 'R1')

      expect(old_entry.name).to eq('V1 Name')
      expect(old_entry.version).to eq(1)
      expect(directory.find('CN', 'R1').name).to eq('V2 Name')
      expect(directory.snapshot(1).find('CN', 'R1').name).to eq('V1 Name')
    end

    it 'validates a parent against an explicit separate source snapshot' do
      plan = directory.plan(
        [{ code: 'C9', country: 'cn', name: 'C9', type: 'community', level: 'community', parent_code: 'R1' }],
        against: @v1
      )

      expect(plan.base_snapshot.version).to eq(1)
      expect(plan).to be_valid
    end
  end

  describe 'type listing and reverse codes' do
    before do
      directory.plan([
        { code: 'A1', country: 'cn', name: 'Alpha Region', type: 'region', level: 'region' },
        { code: 'A2', country: 'cn', name: 'Beta City', type: 'city', level: 'city', parent_code: 'A1' }
      ]).commit
    end

    it 'lists names grouped by type from the current directory' do
      expect(directory.names_by_type('region')).to eq(['Alpha Region'])
      expect(directory.entries_of_type('city').map(&:code)).to eq(['A2'])
    end
  end

  describe 'integration with the existing custom country store' do
    it 'bridges a committed batch into ISO3166::Data only after a valid commit' do
      directory.plan([
        { code: 'R1', country: 'zz', name: 'Custom Zone', type: 'region', level: 'region' },
        { code: 'C1', country: 'zz', name: 'Custom Cell', type: 'community', level: 'community', parent_code: 'R1' }
      ]).commit

      country = ISO3166::Country.new('ZZ')
      expect(country).to be_valid
      expect(country.data['custom_directory_entries'].map { |entry| entry['code'] }).to eq(%w[R1 C1])

      before_codes = ISO3166::Data.codes.size
      directory.plan([{ code: 'B', country: 'qq', parent_code: 'MISSING' }])
      expect(ISO3166::Data.codes.size).to eq(before_codes)

      ISO3166::Data.unregister('ZZ')
    end
  end

  describe '#reset' do
    it 'clears all snapshots back to the empty baseline' do
      directory.plan([parent_row]).commit

      directory.reset

      expect(directory.current_version).to eq(0)
      expect(directory.find('CN', 'R1')).to be_nil
    end
  end
end
