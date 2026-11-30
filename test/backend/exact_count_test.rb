require 'test_helper'

class I18nBackendExactCountTest < I18n::TestCase
  def setup
    super
    I18n.backend = I18n::Backend::Simple.new
    I18n.backend.load_translations(locales_dir + '/exact_count.yml')
  end

  test "exact count prefers numeric zero from YAML for integer and float zero" do
    assert_equal 'No materials for Jane', I18n.t(:exact_count_materials, count: 0, owner: 'Jane', exact_count: true)
    assert_equal 'No materials for Jane', I18n.t(:exact_count_materials, count: 0.0, owner: 'Jane', exact_count: true)
  end

  test "exact count does not change legacy zero behavior when disabled" do
    assert_equal 'Zero items', I18n.t(:exact_count_materials, count: 0, owner: 'Jane')
    assert_equal 'Zero items', I18n.t(:exact_count_materials, count: 0.0, owner: 'Jane', exact_count: false)
  end

  test "exact count can change between adjacent calls" do
    assert_equal 'No materials for Jane', I18n.t(:exact_count_materials, count: 0, owner: 'Jane', exact_count: true)
    assert_equal 'Zero items', I18n.t(:exact_count_materials, count: 0, owner: 'Jane')
    assert_equal 'No materials for Jane', I18n.t(:exact_count_materials, count: 0.0, owner: 'Jane', exact_count: true)
  end

  test "exact count matches fractions exactly and preserves interpolation" do
    assert_equal '1.5 units from cache', I18n.t(:exact_count_fraction, count: 1.5, source: 'cache', exact_count: true)
  end

  test "exact count supports numeric, string and symbol forms installed from Ruby" do
    store_translations(:en, exact_count_numeric: {
      0 => 'Numeric zero',
      zero: 'Zero items',
      other: '%{count} items'
    })
    store_translations(:en, exact_count_symbol: {
      :"0.0" => 'Symbol decimal zero',
      zero: 'Zero items',
      other: '%{count} items'
    })
    store_translations(:en, exact_count_string: {
      '0' => 'String zero',
      'zero' => 'Zero items',
      'other' => '%{count} items'
    }, skip_symbolize_keys: true)

    assert_equal 'Numeric zero', I18n.t(:exact_count_numeric, count: 0.0, exact_count: true)
    assert_equal 'Symbol decimal zero', I18n.t(:exact_count_symbol, count: 0, exact_count: true)
    assert_equal 'String zero', I18n.t(:exact_count_string, count: 0, exact_count: true)
  end

  test "conflicting numeric key spellings loaded from YAML report a conflict" do
    I18n.backend.load_translations(locales_dir + '/exact_count_conflict.yml')

    assert_raises(I18n::ConflictingCountKeys) do
      I18n.t(:exact_count_conflict, count: 0.0, exact_count: true)
    end
  end

  test "conflicting numeric key spellings report a conflict independent of hash order" do
    forward = { 0 => 'integer zero', :"0.0" => 'decimal zero', other: '%{count} items' }
    reverse = { :"0.0" => 'decimal zero', 0 => 'integer zero', other: '%{count} items' }

    errors = [forward, reverse].map do |entry|
      assert_raises(I18n::InvalidPluralizationData) do
        I18n.t(:missing, count: 0, exact_count: true, default: entry)
      end
    end

    assert_match(/conflicting/, errors.first.message)
    assert_equal errors.first.message, errors.last.message
  end

  test "matching numeric key spellings with the same text are not a conflict" do
    entry = {
      0 => 'No materials',
      :"0.0" => 'No materials',
      zero: 'Zero items',
      other: '%{count} items'
    }

    assert_equal 'No materials', I18n.t(:missing, count: 0, exact_count: true, default: entry)
  end
end

class I18nBackendExactCountPluralizationTest < I18n::TestCase
  class Backend < I18n::Backend::Simple
    include I18n::Backend::Pluralization
  end

  def setup
    super
    I18n.backend = Backend.new
    @rule = lambda do |count|
      case count
      when 0 then :few
      when 1 then :one
      else :other
      end
    end
    store_translations(:en, i18n: { plural: { rule: @rule } })
    store_translations(:en, materials: {
      :"0" => 'No materials for %{owner}',
      zero: 'Zero items',
      one: '%{count} material',
      few: 'A few materials',
      other: '%{count} materials'
    })
  end

  test "exact count prefers numeric zero over legacy zero and plural rules" do
    assert_equal 'No materials for Jane', I18n.t(:materials, count: 0, owner: 'Jane', exact_count: true)
    assert_equal 'No materials for Jane', I18n.t(:materials, count: 0.0, owner: 'Jane', exact_count: true)
    assert_equal 'Zero items', I18n.t(:materials, count: 0, owner: 'Jane')
  end

  test "exact count falls through to the plural category instead of legacy zero" do
    store_translations(:en, no_exact_zero: {
      zero: 'Zero items',
      one: '%{count} material',
      few: 'A few materials',
      other: '%{count} materials'
    })

    assert_equal 'A few materials', I18n.t(:no_exact_zero, count: 0, exact_count: true)
  end

  test "exact count uses other when the plural category is missing" do
    store_translations(:en, missing_category: {
      one: 'one material',
      other: '%{count} materials'
    })

    assert_equal '7 materials', I18n.t(:missing_category, count: 7, exact_count: true)
  end

  test "exact count still uses zero when the rule selects zero" do
    rule = lambda { |_count| :zero }
    store_translations(:en, i18n: { plural: { rule: rule } })
    store_translations(:en, rule_zero: {
      zero: 'Zero by rule',
      other: '%{count} items'
    })

    assert_equal 'Zero by rule', I18n.t(:rule_zero, count: 0, exact_count: true)
  end

  test "exact count falls back to simple behavior when no rule is installed" do
    store_translations(:es, no_rule: {
      zero: 'Zero items',
      other: '%{count} items'
    })

    assert_equal 'Zero items', I18n.t(:no_rule, count: 0, locale: :es, exact_count: true)
  end

  test "exact count does not change another locale's rules" do
    store_translations(:fr, i18n: { plural: { rule: lambda { |_count| :other } } })
    store_translations(:fr, materials: {
      :"0" => 'Aucun matériau',
      zero: 'Zéro élément',
      few: 'Peu de matériaux',
      other: '%{count} matériaux'
    })

    assert_equal 'Aucun matériau', I18n.t(:materials, count: 0, locale: :fr, exact_count: true)
    assert_equal 'Zéro élément', I18n.t(:materials, count: 0, locale: :fr)
  end

  test "exact count raises when no plural category or other is available" do
    store_translations(:en, incomplete: { one: 'one material' })

    assert_raises(I18n::InvalidPluralizationData) do
      I18n.t(:incomplete, count: 2, exact_count: true)
    end
  end

  test "exact count preserves missing translation handling" do
    assert_equal 'Translation missing: en.not_here', I18n.t(:not_here, count: 0, exact_count: true)
  end
end
