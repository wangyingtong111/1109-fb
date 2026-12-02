# frozen_string_literal: true

require 'spec_helper'

describe ISO3166::Historical do
  let(:registry) { described_class::Registry.new }

  let(:p1) do
    protocol = registry.register_protocol('P1', adopted_on: '2010-01-01')
    protocol.map(
      literal: '07',
      target: 'NORTH',
      name: 'North',
      directory: { listing: 'N-07', phone_prefix: '100' },
      effective_on: '2010-01-01',
      ineffective_on: '2020-01-01'
    )
    protocol
  end

  let(:p2) do
    protocol = registry.register_protocol('P2', adopted_on: '2020-01-01')
    protocol.map(
      literal: '07',
      target: 'SOUTH',
      name: 'South',
      directory: { listing: 'S-07' },
      effective_on: '2020-01-01'
    )
    protocol
  end

  before do
    p1
    p2
  end

  describe 'protocol replay' do
    it 'resolves 07 to North under P1 and South under P2' do
      old_order = registry.replay(protocol: 'P1', adopted_year: 2010)
      new_order = registry.replay(protocol: 'P2', adopted_year: 2020)

      old_resolution = old_order.read('07', date: '2015-06-01')
      new_resolution = new_order.read('07', date: '2021-06-01')

      expect(old_resolution.region.canonical_code).to eq('NORTH')
      expect(new_resolution.region.canonical_code).to eq('SOUTH')
    end

    it 'keeps the P1 identity after P2 is published later' do
      old_order = registry.replay(protocol: 'P1', adopted_year: 2010)
      old_order.read('07', date: '2015-06-01')

      expect(old_order.confirmed_region('07').canonical_code).to eq('NORTH')
      expect(registry.replay(protocol: 'P1').read!('07', date: '2015-06-01').canonical_code).to eq('NORTH')
    end

    it 'stores the original literal and the normalized code separately' do
      session = registry.replay(protocol: 'P1', adopted_year: 2010)
      session.read('07', date: '2015-06-01')

      record = session.record('07')
      expect(record.literal).to eq('07')
      expect(record.canonical_code).to eq('NORTH')
      expect(session.code_pairs).to eq([['07', 'NORTH']])
    end

    it 'keeps two business reads in the same process isolated' do
      old_order = registry.replay(protocol: 'P1', adopted_year: 2010)
      new_order = registry.replay(protocol: 'P2', adopted_year: 2020)

      old_order.read('07', date: '2015-06-01')
      new_order.read('07', date: '2021-06-01')

      expect(old_order.readbacks.map(&:canonical_code)).to eq(['NORTH'])
      expect(new_order.readbacks.map(&:canonical_code)).to eq(['SOUTH'])
      expect(old_order.record('07').object_id).not_to eq(new_order.record('07').object_id)
    end

    it 'binds every replay record to its actual protocol and adoption year' do
      session = registry.replay(protocol: 'P1', adopted_year: 2010)
      session.read('07', date: '2015-06-01')

      record = session.record('07')
      expect(record.protocol).to eq('P1')
      expect(record.adopted_year).to eq(2010)
      expect(record.date).to eq(Date.new(2015, 6, 1))
    end
  end

  describe 'directory information on historical reads' do
    it 'explains whether the confirmed region had directory info at the time' do
      session = registry.replay(protocol: 'P1', adopted_year: 2010)
      session.read('07', date: '2015-06-01')

      expect(session.record('07').directory?).to be(true)
      expect(session.record('07').directory).to eq('listing' => 'N-07', 'phone_prefix' => '100')
    end

    it 'reports a missing directory without inventing one' do
      protocol = registry.register_protocol('P3', adopted_on: '2022-01-01')
      protocol.map(literal: '42', target: 'PLAIN', name: 'Plain', effective_on: '2022-01-01')
      session = registry.replay(protocol: 'P3', adopted_year: 2022)
      session.read('42', date: '2022-05-01')

      expect(session.record('42').directory?).to be(false)
      expect(session.record('42').directory).to be_nil
    end
  end

  describe 'retired regions' do
    it 'stays historically readable after the region leaves the current view' do
      p1.retire('NORTH')
      session = registry.replay(protocol: 'P1', adopted_year: 2010)
      session.read('07', date: '2015-06-01')

      expect(session.confirmed_region('07').current?).to be(false)
      expect(session.record('07').resolved?).to be(true)
      expect(session.record('07').directory?).to be(true)
    end

    it 'rejects edits against current on-site capabilities' do
      p1.retire('NORTH')
      session = registry.replay(protocol: 'P1', adopted_year: 2010)
      session.read('07', date: '2015-06-01')

      expect { session.assert_editable!('07') }
        .to raise_error(described_class::RetiredRegionError, /no longer be used/)
      expect { session.record('07').assert_editable! }
        .to raise_error(described_class::RetiredRegionError)
    end

    it 'allows editing while the region is still active' do
      session = registry.replay(protocol: 'P2', adopted_year: 2020)
      session.read('07', date: '2021-06-01')

      expect { session.assert_editable!('07') }.not_to raise_error
      expect(session.record('07').editable?).to be(true)
    end
  end

  describe 'code reuse after withdrawal' do
    it 'keeps the confirmed North identity when a new region reuses 07' do
      p1.retire('NORTH')

      old_order = registry.replay(protocol: 'P1', adopted_year: 2010)
      old_order.read('07', date: '2015-06-01')

      expect(old_order.confirmed_region('07').canonical_code).to eq('NORTH')
      expect(registry.resolve('07', protocol: 'P2', date: '2021-06-01').region.canonical_code).to eq('SOUTH')
    end
  end

  describe 'missing or partial version declarations' do
    it 'never guesses from the newest protocol without a version or date' do
      resolution = registry.resolve('07')

      expect(resolution.status).to eq(:not_found)
      expect(resolution.candidates).to be_empty
      expect { resolution.resolve! }.to raise_error(described_class::UnresolvedMappingError)
    end

    it 'lists only candidates inferable from the real document date' do
      resolution = registry.resolve('07', date: '2015-06-01')

      expect(resolution.status).to eq(:resolved)
      expect(resolution.candidate_regions.map(&:canonical_code)).to eq(['NORTH'])
    end

    it 'returns every fitting candidate when several protocols cover the date' do
      p2.map(literal: '09', target: 'WEST', name: 'West', effective_on: '2018-01-01')
      p1.map(literal: '09', target: 'EAST', name: 'East',
             effective_on: '2010-01-01', ineffective_on: '2020-01-01')

      resolution = registry.resolve('09', date: '2019-06-01')

      expect(resolution.status).to eq(:ambiguous)
      expect(resolution.candidate_regions.map(&:canonical_code)).to contain_exactly('EAST', 'WEST')
      expect(resolution.ambiguous_intervals.first[:regions].map(&:canonical_code))
        .to contain_exactly('EAST', 'WEST')
    end

    it 'trusts an explicit protocol even when its date would fit another one' do
      resolution = registry.resolve('07', protocol: 'P1', date: '2021-06-01')

      expect(resolution.status).to eq(:not_found)
      expect(resolution.region).to be_nil
    end

    it 'records an unresolvable readback without inventing a region' do
      session = registry.replay(protocol: 'P1', adopted_year: 2010)
      resolution = session.read('99', date: '2015-06-01')

      expect(resolution.not_found?).to be(true)
      expect(session.record('99').resolved?).to be(false)
      expect(session.record('99').canonical_code).to be_nil
      expect { session.assert_editable!('99') }
        .to raise_error(described_class::UnresolvedMappingError)
    end

    it 'supports symbols and date objects alongside strings' do
      resolution = registry.resolve(:'07', protocol: :P2, date: Date.new(2021, 6, 1))

      expect(resolution.region.canonical_code).to eq('SOUTH')
      expect(registry.replay(protocol: :P1).read!(:'07', date: Date.new(2015, 6, 1)).canonical_code)
        .to eq('NORTH')
    end
  end

  describe 'same-period duplicate mappings on import' do
    let(:rows) do
      [
        { protocol: 'PX', literal: '07', canonical_code: 'ALPHA', name: 'Alpha',
          effective_on: '2020-01-01', ineffective_on: '2022-01-01' },
        { protocol: 'PX', literal: '07', canonical_code: 'BETA', name: 'Beta',
          effective_on: '2021-01-01', ineffective_on: '2023-01-01' },
        { protocol: 'PX', literal: '08', canonical_code: 'GAMMA', name: 'Gamma',
          effective_on: '2020-01-01' }
      ]
    end

    it 'keeps published mappings reverse-readable and flags the broken interval' do
      preview = registry.import(rows).call

      expect(preview.ok?).to be(true)
      expect(preview.applied_count).to eq(3)
      expect(preview.ambiguous?).to be(true)
      warning = preview.warnings.first
      expect(warning[:literal]).to eq('07')
      expect(warning[:regions]).to contain_exactly('ALPHA', 'BETA')
      expect(warning[:interval].effective_on).to eq(Date.new(2021, 1, 1))
      expect(warning[:interval].ineffective_on).to eq(Date.new(2022, 1, 1))
      expect(preview.lines.join("\n")).to include('WARNING')
    end

    it 'still resolves both sides through the published protocol' do
      registry.import(rows).call
      protocol = registry.protocol('PX')

      expect(protocol.mappings_for('07', Date.new(2021, 6, 1)).map { |mapping| mapping.region.canonical_code })
        .to contain_exactly('ALPHA', 'BETA')
      expect(protocol.reverse_lookup('BETA').first.literal).to eq('07')
    end

    it 'records validation errors instead of raising on incomplete rows' do
      preview = registry.import([{ literal: '07' }]).call

      expect(preview.ok?).to be(false)
      expect(preview.applied_count).to eq(0)
      expect(preview.errors.first).to include('missing :protocol')
    end
  end

  describe 'independent canonical namespaces' do
    it 'lets the same canonical code take effect independently in another protocol' do
      p1.map(literal: '55', target: 'SHARED', name: 'Shared in P1',
             effective_on: '2010-01-01', ineffective_on: '2020-01-01')
      p2.map(literal: '66', target: 'SHARED', name: 'Shared in P2', effective_on: '2020-01-01')

      first = registry.protocol('P1').region('SHARED')
      second = registry.protocol('P2').region('SHARED')

      expect(first.name).to eq('Shared in P1')
      expect(second.name).to eq('Shared in P2')
      expect(first).not_to eq(second)
      expect(registry.reverse_lookup('SHARED').map { |entry| entry[:protocol] })
        .to contain_exactly('P1', 'P2')
    end

    it 'keeps ambiguity reporting scoped per protocol' do
      p1.map(literal: '07', target: 'EXTRA', name: 'Extra',
             effective_on: '2015-01-01', ineffective_on: '2016-01-01')

      issue = registry.protocol('P1').ambiguities.first
      expect(issue[:literal]).to eq('07')
      expect(issue[:regions].map(&:canonical_code)).to contain_exactly('NORTH', 'EXTRA')
      expect(registry.protocol('P2').ambiguities).to be_empty
    end

    it 'aggregates problematic intervals at registry level with protocol labels' do
      p1.map(literal: '07', target: 'EXTRA', name: 'Extra',
             effective_on: '2015-01-01', ineffective_on: '2016-01-01')

      issue = registry.ambiguities.first
      expect(issue[:protocol]).to eq('P1')
      expect(issue[:interval].effective_on).to eq(Date.new(2015, 1, 1))
      expect(issue[:interval].ineffective_on).to eq(Date.new(2016, 1, 1))
    end
  end

  describe 'current cache isolation' do
    it 'does not change the regular current-version country entries' do
      before = ISO3166::Country.codes

      registry.register_protocol('P9').map(literal: 'ZZ', target: 'NOWHERE', name: 'Nowhere')

      expect(ISO3166::Country.codes).to eq(before)
      expect(ISO3166::Country['ZZ']).to be_nil
    end
  end

  describe ISO3166::Historical do
    after { described_class.reset! }

    it 'exposes a process-wide entry point separate from the country cache' do
      protocol = described_class.register_protocol('P1', adopted_on: '2010-01-01')
      protocol.map(literal: '07', target: 'NORTH', name: 'North', effective_on: '2010-01-01')

      resolution = described_class.resolve('07', protocol: 'P1', date: '2012-01-01')

      expect(resolution.region.canonical_code).to eq('NORTH')
      expect(described_class.protocol_identifiers).to eq(['P1'])
    end

    it 'is safe to replay concurrently across threads' do
      protocol = described_class.register_protocol('P1', adopted_on: '2010-01-01')
      protocol.map(literal: '07', target: 'NORTH', name: 'North',
                   effective_on: '2010-01-01', ineffective_on: '2020-01-01')

      errors = []
      threads = 20.times.map do
        Thread.new do
          50.times do
            resolution = described_class.resolve('07', protocol: 'P1', date: '2015-01-01')
            raise 'wrong region' unless resolution.region.canonical_code == 'NORTH'
          end
        rescue StandardError => e
          errors << e
        end
      end
      threads.map(&:join)

      expect(errors).to be_empty
    end
  end
end
