# frozen_string_literal: true

$LOAD_PATH.unshift File.expand_path('../lib', __dir__)
require 'date'
require 'i18n'

I18n.enforce_available_locales = false

def simple_backend(data)
  I18n::Backend::Simple.new.tap { |b| data.each { |locale, hash| b.store_translations(locale, hash) } }
end

def check(label, actual, expected)
  if actual == expected
    puts "PASS: #{label}"
  else
    puts "FAIL: #{label}\n  expected: #{expected.inspect}\n  actual:   #{actual.inspect}"
    @failed = true
  end
end

# Backend 1: requested locale has a present local entry that must win.
first = simple_backend(
  :'fr-CA' => {
    :date => {
      :formats => { :custom => '%A %d / %^B' },
      :day_names => %w(dimanche_ca lundi mardi mercredi jeudi vendredi samedi),
      # March (index 3) missing locally.
      :month_names => [nil, 'janvier_ca', 'février_ca', nil, 'avril_ca']
    }
  }
)

# Backend 2 also holds fr-CA data plus the fr fallback locale.
second = simple_backend(
  :'fr-CA' => {
    :date => {
      # A weaker value that must NOT win over backend 1's local day name.
      :day_names => %w(weak_sunday weak l m m j s),
      :month_names => [nil, 'janvier_weak', 'février_weak', 'mars_weak', 'avril_weak']
    }
  },
  :fr => {
    :date => {
      :day_names => %w(dimanche_fr lundi_fr mardi_fr mercredi_fr jeudi_fr vendredi_fr samedi_fr),
      :month_names => [nil, 'janvier_fr', 'février_fr', 'mars_fr', 'avril_fr']
    }
  }
)

I18n.backend = I18n::Backend::Chain.new(first, second)
date = Date.new(2008, 3, 2)
sources = {}
result = I18n.l(date, :locale => :'fr-CA', :format => :custom,
                :name_fallback => [:fr], :name_sources => sources)

check('chain local weekday wins across backends', result, 'dimanche_ca 02 / MARS_FR')
check('chain sources distinguish local weekday and fallback month', sources,
      { :A => :'fr-CA', :B => :fr })

# Candidate order: when local position missing, first candidate with a value wins.
ordered = I18n::Backend::Chain.new(
  simple_backend(:de => { :date => { :month_names => [nil, 'a', 'b', 'maerz_de'] } }),
  simple_backend(:es => { :date => { :month_names => [nil, 'a', 'b', 'marzo_es'] } })
)
I18n.backend = ordered
order_sources = {}
order_result = I18n.l(date, :locale => :'fr-CA', :format => '%B',
                      :name_fallback => [:de, :es], :name_sources => order_sources)
check('chain respects configured candidate order', order_result, 'maerz_de')
check('chain candidate order source', order_sources, { :B => :de })

# Missing format still raises MissingTranslationData (compat with normal translate).
I18n.backend = I18n::Backend::Chain.new(first, second)
begin
  I18n.l(date, :locale => :'fr-CA', :format => :missing, :name_fallback => [:fr])
  puts 'FAIL: expected MissingTranslationData for missing format'
  @failed = true
rescue I18n::MissingTranslationData => e
  check('chain missing format raises MissingTranslationData', e.key, :'date.formats.missing')
end

# Missing name across every backend/candidate raises MissingLocalizationName.
begin
  I18n.l(date, :locale => :'fr-CA', :format => '%b', :name_fallback => [:'it-IT'])
  puts 'FAIL: expected MissingLocalizationName from chain'
  @failed = true
rescue I18n::MissingLocalizationName => e
  check('chain missing name exception locale', e.locale, :'fr-CA')
  check('chain missing name exception key', e.key, :'date.abbr_month_names')
  check('chain missing name exception position', e.position, 3)
end

# Plain translate still works through the chain.
check('chain normal translate behavior', I18n.t(:'date.formats.custom', :locale => :'fr-CA'), '%A %d / %^B')

exit(@failed ? 1 : 0)
