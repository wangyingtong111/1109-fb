# frozen_string_literal: true

require 'spec_helper'

describe ISO3166::Scope do
  let(:base_ca) { ISO3166::Country.new('CA') }

  before do
    ISO3166.configuration.locales = %i[en]
  end

  describe 'scoped override view' do
    it 'keeps the global directory on its original values' do
      ISO3166::Scope.new('local', 'CA' => { iso_short_name: 'North' })

      expect(ISO3166::Country.new('CA').iso_short_name).to eq('Canada')
    end

    it 'shows the local title only to the scope that adopted it' do
      jia = described_class.new('jia', 'CA' => { iso_short_name: 'North' })
      yi = described_class.new('yi', {})

      expect(jia['CA'].iso_short_name).to eq('North')
      expect(yi['CA'].iso_short_name).to eq('Canada')
    end

    it 'preserves the country abbreviations while changing the display name' do
      scope = described_class.new('local', 'CA' => { iso_short_name: 'North' })

      country = scope['CA']
      expect(country.alpha2).to eq('CA')
      expect(country.alpha3).to eq('CAN')
      expect(country.number).to eq('124')
    end

    it 'still lists the existing subdivisions' do
      scope = described_class.new('local', 'CA' => { iso_short_name: 'North' })

      expect(scope['CA'].subdivisions.size).to eq(base_ca.subdivisions.size)
      expect(scope['CA'].subdivisions['ON'].name).to eq('Ontario')
    end

    it 'keeps serving the original title to a default scope on repeated queries' do
      yi = described_class.new('yi', {})

      expect(yi['CA'].iso_short_name).to eq('Canada')
      expect(yi['CA'].iso_short_name).to eq('Canada')
    end

    it 'records which configuration produced each country' do
      scope = described_class.new('local', 'CA' => { iso_short_name: 'North' })

      overridden = scope['CA']
      plain = scope['US']

      expect(overridden.data_source).to eq(:override)
      expect(plain.data_source).to eq(:base)
      expect(overridden.source).to include(
        scope: 'local',
        revision: 1,
        rule_id: 'local#1',
        alpha2: 'CA',
        overridden_fields: ['iso_short_name']
      )
    end
  end

  describe 'explicitly withdrawn fields' do
    it 'reports a missing field instead of falling back to the old value' do
      scope = described_class.new('local', 'CA' => { nationality: nil })
      country = scope['CA']

      expect(country.withdrawn_fields).to eq(['nationality'])
      expect { country.nationality }.to raise_error(
        ISO3166::MissingFieldError, /nationality.*CA/
      )
      expect { country[:nationality] }.to raise_error(ISO3166::MissingFieldError)
    end

    it 'leaves other fields available' do
      scope = described_class.new('local', 'CA' => { nationality: nil })

      expect(scope['CA'].iso_short_name).to eq('Canada')
    end

    it 'reports the missing field through to_s as well' do
      scope = described_class.new('local', 'CA' => { iso_short_name: nil })

      expect { scope['CA'].to_s }.to raise_error(ISO3166::MissingFieldError)
      expect(scope['CA'].alpha2).to eq('CA')
    end
  end

  describe 'revision history' do
    it 'keeps earlier receipts checkable after the rules change' do
      scope = described_class.new('forms', 'CA' => { iso_short_name: 'North' })
      first = scope['CA']

      scope.configure('CA' => { iso_short_name: 'Nouveau Nord' })
      second = scope['CA']

      expect(second.iso_short_name).to eq('Nouveau Nord')
      expect(second.source_rule_id).to eq('forms#2')
      expect(first.iso_short_name).to eq('North')
      expect(first.source_rule_id).to eq('forms#1')
    end

    it 'can rebuild a country from a previous revision' do
      scope = described_class.new('forms', 'CA' => { iso_short_name: 'North' })
      scope.configure('CA' => { iso_short_name: 'Nouveau Nord' })

      rebuilt = scope.country('CA', at_revision: 1)
      expect(rebuilt.iso_short_name).to eq('North')
      expect(rebuilt.source_revision).to eq(1)
    end

    it 'keeps the subdivision set of the revision a receipt came from' do
      scope = described_class.new('forms', 'CA' => { iso_short_name: 'North' })
      first = scope['CA']
      scope.configure('CA' => { subdivisions: { ZZ: { name: 'Zed', code: 'ZZ', translations: { en: 'Zed' } } } })

      expect(scope['CA'].subdivisions.keys).to eq(['ZZ'])
      expect(first.subdivisions.keys.size).to eq(base_ca.subdivisions.size)
      expect(scope.country('CA', at_revision: 1).subdivisions.keys.size).to eq(base_ca.subdivisions.size)
    end

    it 'accumulates overrides across updates' do
      scope = described_class.new('forms', 'CA' => { iso_short_name: 'North' })
      scope.configure('CA' => { nationality: nil })

      country = scope['CA']
      expect(country.iso_short_name).to eq('North')
      expect(country.withdrawn_fields).to eq(['nationality'])
    end

    it 'exposes every stored revision' do
      scope = described_class.new('forms', 'CA' => { iso_short_name: 'North' })
      scope.configure('CA' => { iso_short_name: 'South' })

      expect(scope.revisions.map { |entry| entry[:rule_id] }).to eq(%w[forms#1 forms#2])
    end
  end

  describe 'reverse lookups' do
    it 'matches both the original alias and the local title' do
      scope = described_class.new('local', 'CA' => { iso_short_name: 'North' })

      expect(scope.find_by_alias('North').map(&:alpha2)).to include('CA')
      expect(scope.find_by_alias('Canada').map(&:alpha2)).to include('CA')
    end

    it 'matches by subdivision code and name' do
      scope = described_class.new('local', 'CA' => { iso_short_name: 'North' })

      expect(scope.find_by_subdivision('ON').map(&:alpha2)).to include('CA')
      expect(scope.find_by_subdivision('Ontario').map(&:alpha2)).to eq(['CA'])
    end

    it 'removes an alias without touching the region code or base dictionary' do
      scope = described_class.new('local', 'CA' => { unofficial_names: ['North'] })

      expect(scope['CA'].unofficial_names).to eq(['North'])
      expect(scope.find_by_alias('Kanada').map(&:alpha2)).to eq([])
      expect(scope['CA'].alpha2).to eq('CA')
      expect(ISO3166::Country.new('CA').unofficial_names).to include('Kanada')
    end

    it 'resolves a generic attribute lookup with provenance' do
      scope = described_class.new('local', 'CA' => { iso_short_name: 'North' })

      results = scope.find_all_by(:any_name, 'North')
      expect(results.map(&:alpha2)).to eq(['CA'])
      expect(results.first.source_rule_id).to eq('local#1')
    end

    it 'supports the dynamic finder naming used by Country' do
      scope = described_class.new('local', 'CA' => { iso_short_name: 'North' })

      expect(scope.find_country_by_iso_short_name('North').alpha2).to eq('CA')
      expect(scope.find_all_countries_by_region('Americas')).to all(be_a(ISO3166::ScopedCountry))
    end
  end

  describe 'subdivision snapshots' do
    it 'inherits the original subdivision translations for a title-only override' do
      ISO3166.configuration.locales = %i[en fr]
      scope = described_class.new('local', 'CA' => { iso_short_name: 'North' })

      subdivision = scope['CA'].subdivisions['ON']
      base_subdivision = base_ca.subdivisions['ON']

      expect(subdivision.name).to eq(base_subdivision.name)
      expect(subdivision.translations[:fr]).to eq(base_subdivision.translations[:fr])
    end

    it 'replaces the subdivision set when one is provided by the scope' do
      scope = described_class.new(
        'local',
        'CA' => { subdivisions: { ZZ: { name: 'Zed Zone', code: 'ZZ', translations: { en: 'Zed Zone' } } } }
      )

      expect(scope['CA'].subdivisions.keys).to eq(['ZZ'])
      expect(scope.find_by_subdivision('ZZ').map(&:alpha2)).to include('CA')
      expect(ISO3166::Country.new('CA').subdivisions).not_to have_key('ZZ')
    end
  end

  describe 'isolation' do
    it 'freezes snapshots so receipt objects cannot mutate the directory' do
      scope = described_class.new('local', 'CA' => { iso_short_name: 'North' })

      expect { scope['CA'].data['iso_short_name'] = 'HACKED' }.to raise_error(FrozenError)
      expect(scope['CA'].iso_short_name).to eq('North')
    end

    it 'does not alter globally registered custom countries' do
      ISO3166::Data.register(alpha2: 'LOL', iso_short_name: 'Happy Country')
      scope = described_class.new('local', 'LOL' => { iso_short_name: 'Local Happy' })

      expect(scope['LOL'].iso_short_name).to eq('Local Happy')
      expect(ISO3166::Country.new('LOL').iso_short_name).to eq('Happy Country')
    ensure
      ISO3166::Data.unregister('LOL')
    end
  end
end
