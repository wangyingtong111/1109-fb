# frozen_string_literal: true

$LOAD_PATH.unshift File.expand_path('../lib', __dir__)
require 'date'
require 'i18n'

I18n.enforce_available_locales = false
I18n.backend = I18n::Backend::Simple.new

def store_date_data
  # fr-CA: complete day names, month names present but March (index 3) is nil.
  I18n.backend.store_translations(:'fr-CA',
    :date => {
      :formats => { :custom => '%A %d / %^B' },
      :day_names => %w(dimanche_ca lundi_ca mardi_ca mercredi_ca jeudi_ca vendredi_ca samedi_ca),
      :abbr_day_names => %w(dim_ca lun_ca mar_ca mer_ca jeu_ca ven_ca sam_ca),
      :month_names => [nil, 'janvier', 'février', nil, 'avril', 'mai', 'juin',
                       'juillet', 'août', 'septembre', 'octobre', 'novembre', 'décembre'],
      :abbr_month_names => [nil, 'jan', 'fév', nil, 'avr', 'mai', 'jun',
                            'jul', 'aoû', 'sep', 'oct', 'nov', 'déc']
    },
    :time => { :am => 'am_ca', :pm => 'pm_ca' }
  )

  # fr: supplies March but a deliberately different Sunday translation.
  I18n.backend.store_translations(:fr,
    :date => {
      :day_names => %w(dimanche_fr lundi_fr mardi_fr mercredi_fr jeudi_fr vendredi_fr samedi_fr),
      :month_names => [nil, 'janvier_fr', 'février_fr', 'mars_fr', 'avril_fr', 'mai_fr', 'juin_fr',
                       'juillet_fr', 'août_fr', 'septembre_fr', 'octobre_fr', 'novembre_fr', 'décembre_fr']
    }
  )
end

def check(label, actual, expected)
  if actual == expected
    puts "PASS: #{label}"
  else
    puts "FAIL: #{label}\n  expected: #{expected.inspect}\n  actual:   #{actual.inspect}"
    @failed = true
  end
end

store_date_data
date = Date.new(2008, 3, 2) # Sunday

# 1. fr-CA layout kept, local weekday, fr March name, ^B upcased.
sources = {}
result = I18n.l(date, :locale => :'fr-CA', :format => :custom,
                :name_fallback => [:fr], :name_sources => sources)
check('fr-CA custom format with fallback', result, 'dimanche_ca 02 / MARS_FR')
check('source record weekday local + month fallback', sources, { :A => :'fr-CA', :B => :'fr-CA' }.merge(:B => :fr))

# 2. Explicit string format behaves identically.
sources2 = {}
result2 = I18n.l(date, :locale => :'fr-CA', :format => '%A %d / %^B',
                 :name_fallback => [:fr], :name_sources => sources2)
check('explicit string format', result2, 'dimanche_ca 02 / MARS_FR')
check('explicit string sources', sources2, { :A => :'fr-CA', :B => :fr })

# 3. Literal %%B is not a directive; only the real %B triggers lookup.
literal = I18n.l(date, :locale => :'fr-CA', :format => '%%B %B',
                 :name_fallback => [:fr], :name_sources => {})
check('literal %%B preserved', literal, '%B mars_fr')

# 4. A chosen name containing % must not be re-interpreted by strftime.
I18n.backend.store_translations(:fr,
  :date => { :month_names => [nil, 'jan', 'fév', 'mars%B%d', 'avr'] })
percent = I18n.l(date, :locale => :'fr-CA', :format => '%B',
                 :name_fallback => [:fr])
check('percent in fallback name escaped', percent, 'mars%B%d')

# 5. Fallback disabled: returns the legacy rendered string (nil name renders empty).
legacy = I18n.l(Date.new(2008, 2, 1), :locale => :'fr-CA', :format => '%A %d / %^B')
check('legacy path unchanged when disabled', legacy, 'vendredi_ca 01 / FÉVRIER')

# 6. Adjacent calls do not leak fallback locales between each other.
first = I18n.l(date, :locale => :'fr-CA', :format => '%B', :name_fallback => [:fr])
second = I18n.l(date, :locale => :'fr-CA', :format => '%A')
third = I18n.l(date, :locale => :'fr-CA', :format => '%B', :name_fallback => [:fr])
check('fallback call returns fr name', first, 'mars%B%d')
check('plain adjacent call keeps local name', second, 'dimanche_ca')
check('repeated fallback call stable', third, 'mars%B%d')

# 7. Missing in every candidate raises an exception identifying locale, key, position.
begin
  I18n.l(date, :locale => :'fr-CA', :format => '%b',
         :name_fallback => [:'de-DE'])
  puts 'FAIL: expected MissingLocalizationName to be raised'
  @failed = true
rescue I18n::MissingLocalizationName => e
  check('missing exception locale', e.locale, :'fr-CA')
  check('missing exception key', e.key, :'date.abbr_month_names')
  check('missing exception position', e.position, 3)
  check('missing exception candidates', e.fallback_locales, [:'de-DE'])
end

# 8. Empty string in a candidate position counts as a present local value.
I18n.backend.store_translations(:'fr-CA',
  :date => { :month_names => [nil, 'janvier', 'février', '', 'avril'] })
empty_sources = {}
empty_result = I18n.l(Date.new(2008, 3, 1), :locale => :'fr-CA', :format => '%B',
                      :name_fallback => [:fr], :name_sources => empty_sources)
check('local empty string wins over fallback', empty_result, '')
check('local empty string source', empty_sources, { :B => :'fr-CA' })

exit(@failed ? 1 : 0)
