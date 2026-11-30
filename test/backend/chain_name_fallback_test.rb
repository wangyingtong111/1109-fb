require 'test_helper'

class I18nBackendChainNameFallbackTest < I18n::TestCase
  def setup
    super

    first = I18n::Backend::Simple.new
    first.store_translations(:'fr-CA',
      :date => {
        :formats => { :named => '%A %d / %^B' },
        :day_names => %w(dimanche_ca lundi mardi mercredi jeudi vendredi samedi),
        :month_names => [nil, 'janvier_ca', 'février_ca', nil, 'avril_ca']
      }
    )

    second = I18n::Backend::Simple.new
    second.store_translations(:'fr-CA',
      :date => {
        :day_names => %w(weak_sunday weak l m m j s),
        :month_names => [nil, 'janvier_weak', 'février_weak', 'mars_weak', 'avril_weak']
      }
    )
    second.store_translations(:fr,
      :date => {
        :day_names => %w(dimanche_fr lundi_fr mardi_fr mercredi_fr jeudi_fr vendredi_fr samedi_fr),
        :month_names => [nil, 'janvier_fr', 'février_fr', 'mars_fr', 'avril_fr']
      }
    )

    @chain = I18n::Backend::Chain.new(first, second)
    I18n.backend = @chain
    @sunday = Date.new(2008, 3, 2)
  end

  test "localize prefers a valid local entry across backends before trying candidates" do
    sources = {}
    result = I18n.l(@sunday, :locale => :'fr-CA', :format => :named,
                    :name_fallback => [:fr], :name_sources => sources)

    assert_equal 'dimanche_ca 02 / MARS_FR', result
    assert_equal({ :A => :'fr-CA', :B => :fr }, sources)
  end

  test "localize tries candidate locales in their configured order for a missing position" do
    de_backend = I18n::Backend::Simple.new
    de_backend.store_translations(:de, :date => { :month_names => [nil, 'a', 'b', 'maerz_de'] })
    es_backend = I18n::Backend::Simple.new
    es_backend.store_translations(:es, :date => { :month_names => [nil, 'a', 'b', 'marzo_es'] })
    I18n.backend = I18n::Backend::Chain.new(de_backend, es_backend)

    sources = {}
    result = I18n.l(@sunday, :locale => :'fr-CA', :format => '%B',
                    :name_fallback => [:de, :es], :name_sources => sources)

    assert_equal 'maerz_de', result
    assert_equal({ :B => :de }, sources)
  end

  test "localize raises MissingLocalizationName when every backend and candidate is missing" do
    error = assert_raises(I18n::MissingLocalizationName) do
      I18n.l(@sunday, :locale => :'fr-CA', :format => '%b', :name_fallback => [:'it-IT'])
    end

    assert_equal :'fr-CA', error.locale
    assert_equal :'date.abbr_month_names', error.key
    assert_equal 3, error.position
  end

  test "localize keeps missing-format and plain translate behavior compatible" do
    assert_raises(I18n::MissingTranslationData) do
      I18n.l(@sunday, :locale => :'fr-CA', :format => :missing, :name_fallback => [:fr])
    end

    assert_equal '%A %d / %^B', I18n.t(:'date.formats.named', :locale => :'fr-CA')
  end

  test "localize without name fallback still works through the chain" do
    assert_equal 'dimanche_ca', I18n.l(@sunday, :locale => :'fr-CA', :format => '%A')
  end
end
