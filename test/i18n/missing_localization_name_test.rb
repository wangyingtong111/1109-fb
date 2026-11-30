require 'test_helper'

class I18nMissingLocalizationNameTest < I18n::TestCase
  test "exposes locale, name key, position and considered candidates" do
    error = I18n::MissingLocalizationName.new(:'fr-CA', :'date.month_names', 3, [:fr, :en])

    assert_equal :'fr-CA', error.locale
    assert_equal :'date.month_names', error.key
    assert_equal 3, error.position
    assert_equal [:fr, :en], error.fallback_locales
    assert_match(
      /translation missing for name :"date\.month_names" at position 3 while localizing :"fr-CA"/,
      error.message
    )
    assert_match(/:"fr-CA", :fr, :en/, error.message)
  end
end
