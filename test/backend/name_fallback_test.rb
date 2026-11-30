require 'test_helper'

class I18nBackendNameFallbackTest < I18n::TestCase
  def setup
    super
    I18n.backend = I18n::Backend::Simple.new
    store_translations(:'fr-CA',
      :date => {
        :formats => { :named => '%A %d / %^B' },
        :day_names => %w(dimanche_ca lundi_ca mardi_ca mercredi_ca jeudi_ca vendredi_ca samedi_ca),
        :abbr_day_names => %w(dim_ca lun_ca mar_ca mer_ca jeu_ca ven_ca sam_ca),
        :month_names => [nil, 'janvier', 'février', nil, 'avril', 'mai', 'juin',
                         'juillet', 'août', 'septembre', 'octobre', 'novembre', 'décembre'],
        :abbr_month_names => [nil, 'jan', 'fév', nil, 'avr', 'mai', 'jun',
                              'jul', 'aoû', 'sep', 'oct', 'nov', 'déc']
      },
      :time => { :am => 'matin', :pm => 'soir' }
    )
    store_translations(:fr,
      :date => {
        :day_names => %w(dimanche_fr lundi_fr mardi_fr mercredi_fr jeudi_fr vendredi_fr samedi_fr),
        :month_names => [nil, 'janvier_fr', 'février_fr', 'mars_fr', 'avril_fr', 'mai_fr', 'juin_fr',
                         'juillet_fr', 'août_fr', 'septembre_fr', 'octobre_fr', 'novembre_fr', 'décembre_fr']
      }
    )
    @sunday = Date.new(2008, 3, 2)
  end

  test "localize with name fallback keeps the requested layout and only fills missing name positions" do
    sources = {}
    result = I18n.l(@sunday, :locale => :'fr-CA', :format => :named,
                    :name_fallback => [:fr], :name_sources => sources)

    assert_equal 'dimanche_ca 02 / MARS_FR', result
    assert_equal({ :A => :'fr-CA', :B => :fr }, sources)
  end

  test "localize with name fallback works for explicit string formats" do
    sources = {}
    result = I18n.l(@sunday, :locale => :'fr-CA', :format => '%A %d / %^B',
                    :name_fallback => [:fr], :name_sources => sources)

    assert_equal 'dimanche_ca 02 / MARS_FR', result
    assert_equal({ :A => :'fr-CA', :B => :fr }, sources)
  end

  test "localize resolves repeated name directives and treats %%B as a literal" do
    sources = {}
    result = I18n.l(@sunday, :locale => :'fr-CA', :format => '%%B %B %B',
                    :name_fallback => [:fr], :name_sources => sources)

    assert_equal '%B mars_fr mars_fr', result
    assert_equal({ :B => :fr }, sources)
  end

  test "localize does not interpret percent signs inside a chosen name" do
    store_translations(:fr, :date => { :month_names => [nil, 'jan', 'fév', 'mars%B%d', 'avr'] })

    result = I18n.l(@sunday, :locale => :'fr-CA', :format => '%B', :name_fallback => [:fr])

    assert_equal 'mars%B%d', result
  end

  test "localize without name fallback keeps the legacy rendering" do
    assert_equal 'vendredi_ca 01 / FÉVRIER',
      I18n.l(Date.new(2008, 2, 1), :locale => :'fr-CA', :format => '%A %d / %^B')
  end

  test "localize does not leak a fallback locale into adjacent calls" do
    with_fallback = I18n.l(@sunday, :locale => :'fr-CA', :format => '%B', :name_fallback => [:fr])
    without_fallback = I18n.l(@sunday, :locale => :'fr-CA', :format => '%A')
    again = I18n.l(@sunday, :locale => :'fr-CA', :format => '%B', :name_fallback => [:fr])

    assert_equal 'mars_fr', with_fallback
    assert_equal 'dimanche_ca', without_fallback
    assert_equal 'mars_fr', again
  end

  test "localize keeps an existing local name even when a candidate also defines it" do
    sources = {}
    I18n.l(@sunday, :locale => :'fr-CA', :format => '%A',
           :name_fallback => [:fr], :name_sources => sources)

    assert_equal({ :A => :'fr-CA' }, sources)
  end

  test "localize does not mutate the caller options apart from the source collector" do
    options = { :name_fallback => [:fr], :name_sources => {} }
    I18n.l(@sunday, :locale => :'fr-CA', :format => '%B', **options)

    assert_equal [:fr], options[:name_fallback]
    assert_equal({ :B => :fr }, options[:name_sources])
    assert_nothing_raised { I18n.l(@sunday, :locale => :'fr-CA', :format => '%B', **options.freeze) }
  end

  test "localize treats an empty local string as a present name" do
    store_translations(:'fr-CA', :date => { :month_names => [nil, 'janvier', 'février', '', 'avril'] })
    sources = {}
    result = I18n.l(Date.new(2008, 3, 1), :locale => :'fr-CA', :format => '%B',
                    :name_fallback => [:fr], :name_sources => sources)

    assert_equal '', result
    assert_equal({ :B => :'fr-CA' }, sources)
  end

  test "localize raises MissingLocalizationName when a position is absent in every candidate" do
    error = assert_raises(I18n::MissingLocalizationName) do
      I18n.l(@sunday, :locale => :'fr-CA', :format => '%b', :name_fallback => [:'de-DE'])
    end

    assert_equal :'fr-CA', error.locale
    assert_equal :'date.abbr_month_names', error.key
    assert_equal 3, error.position
    assert_equal [:'de-DE'], error.fallback_locales
  end

  test "localize still raises MissingTranslationData when a named format is missing" do
    assert_raises(I18n::MissingTranslationData) do
      I18n.l(@sunday, :locale => :'fr-CA', :format => :missing, :name_fallback => [:fr])
    end
  end

  test "localize supports meridian directives with fallbacks" do
    store_translations(:fr, :time => { :am => 'matin_fr', :pm => 'soir_fr' })
    store_translations(:'fr-CA',
      :date => { :day_names => %w(dimanche l m m j v s) },
      :time => { :am => nil, :pm => 'soir_ca' }
    )

    sources = {}
    morning = I18n.l(DateTime.new(2008, 3, 2, 6), :locale => :'fr-CA', :format => '%P',
                     :name_fallback => [:fr], :name_sources => sources)

    assert_equal 'matin_fr', morning
    assert_equal({ :P => :fr }, sources)
  end

  test "localize keeps %^p and %^P parity with the legacy renderer" do
    time = DateTime.new(2008, 3, 2, 18)

    legacy = I18n.l(time, :locale => :'fr-CA', :format => '%^p %^P')
    with_fallback = I18n.l(time, :locale => :'fr-CA', :format => '%^p %^P', :name_fallback => [:fr])

    assert_equal ' ', legacy
    assert_equal ' ', with_fallback
  end
end
