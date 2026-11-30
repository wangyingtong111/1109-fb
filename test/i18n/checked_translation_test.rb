require 'test_helper'

class I18nCheckedTranslationTest < I18n::TestCase
  def setup
    super
    I18n.backend = I18n::Backend::Simple.new
  end

  test "translate_checked preserves order and distinguishes expected failures" do
    store_translations(:en,
      normal: 'Hello %{name}',
      configured_nil: nil,
      configured_empty: '',
      missing_var: 'Hello %{name} from %{place}'
    )

    results = I18n.translate_checked(
      [:normal, :absent, :configured_nil, :configured_empty, :missing_var],
      locale: :en,
      name: 'Mia'
    )

    assert_equal(
      [:ok, :missing_translation, :empty_translation, :empty_translation, :missing_interpolation_argument],
      results.map(&:status)
    )
    assert_equal [:normal, :absent, :configured_nil, :configured_empty, :missing_var], results.map(&:key)
    assert_equal 'Hello Mia', results[0].translation
    assert_nil results[2].translation
    assert_equal '', results[3].translation
    assert_equal :place, results[4].error.key
  end

  test "translate_checked keeps duplicate requests and uses per-request locale and scope" do
    store_translations(:en, title: { heading: 'Hello %{name}' })
    store_translations(:de, title: { heading: 'Hallo %{name}' })

    results = I18n.translate_checked([
      { key: :heading, scope: :title, locale: :en, name: 'Mia' },
      { key: :heading, scope: :title, locale: :de, name: 'Mia' },
      { key: :heading, scope: :title, locale: :en, name: 'Mia' }
    ])

    assert_equal [:heading, :heading, :heading], results.map(&:key)
    assert_equal [:ok, :ok, :ok], results.map(&:status)
    assert_equal ['Hello Mia', 'Hallo Mia', 'Hello Mia'], results.map(&:translation)
  end

  test "translate_checked keeps false as a real translation" do
    store_translations(:en, enabled: false)

    result = I18n.translate_checked([:enabled], locale: :en).first

    assert_equal :ok, result.status
    assert_equal false, result.translation
  end

  test "translate_checked does not treat a resolved default as a translation" do
    result = I18n.translate_checked([:absent], locale: :en, default: 'Default text').first

    assert_equal :missing_translation, result.status
    assert_nil result.translation
    assert_instance_of I18n::MissingTranslation, result.error
  end

  test "translate_checked follows the configured interpolation syntax" do
    store_translations(:en,
      price: 'Price %<amount>.2f',
      literal: '%%{amount}'
    )

    formatted = I18n.translate_checked([:price], locale: :en, amount: 12.5).first
    missing = I18n.translate_checked([:price], locale: :en).first
    literal = I18n.translate_checked([:literal], locale: :en, unused: true).first

    assert_equal :ok, formatted.status
    assert_equal 'Price 12.50', formatted.translation
    assert_equal :missing_interpolation_argument, missing.status
    assert_equal :amount, missing.error.key
    assert_equal :ok, literal.status
    assert_equal '%{amount}', literal.translation
  end

  test "translate_checked resolves a dynamic translation once" do
    calls = 0
    store_translations(:en, dynamic: ->(*) { calls += 1; 'Hello %{name}' })

    result = I18n.translate_checked([:dynamic], locale: :en, name: 'Mia').first

    assert_equal :ok, result.status
    assert_equal 'Hello Mia', result.translation
    assert_equal 1, calls
  end

  test "translate_checked lets unexpected backend errors propagate" do
    error = RuntimeError.new('backend unavailable')
    backend = Class.new(I18n::Backend::Simple) do
      define_method(:translate) { |*| raise error }
    end
    I18n.backend = backend.new

    raised = assert_raises(RuntimeError) do
      I18n.translate_checked([:anything], locale: :en)
    end
    assert_same error, raised
  end

  test "legacy translate translate! and exception handlers keep their behavior" do
    store_translations(:en, hello: 'Hello %{name}', greeted: 'Hi %{name} from %{place}')

    assert_equal 'Hello Mia', I18n.t(:hello, locale: :en, name: 'Mia')
    assert_equal 'Translation missing: en.absent', I18n.t(:absent, locale: :en)
    assert_raises(I18n::MissingInterpolationArgument) { I18n.t(:greeted, locale: :en, name: 'Mia') }
    assert_raises(I18n::MissingTranslationData) { I18n.t!(:absent, locale: :en) }

    previous_handler = I18n.exception_handler
    begin
      I18n.exception_handler = ->(exception, *) { "handled:#{exception.class}" }
      assert_equal 'handled:I18n::MissingTranslation', I18n.t(:absent, locale: :en)
    ensure
      I18n.exception_handler = previous_handler
    end
  end
end

class I18nCheckedTranslationChainTest < I18n::TestCase
  def setup
    super
    @overlay = I18n::Backend::Simple.new
    @base = I18n::Backend::Simple.new
    I18n.backend = I18n::Backend::Chain.new(@overlay, @base)
  end

  test "explicit nil in overlay is empty even when base has the same key" do
    @overlay.store_translations(:en, overlay: { headline: nil })
    @base.store_translations(:en, overlay: { headline: 'Base overlay' })

    result = I18n.translate_checked([
      { key: :headline, scope: :overlay, locale: :en }
    ]).first

    assert_equal :empty_translation, result.status
    assert_nil result.translation
    assert_equal 'Base overlay', I18n.t(:headline, scope: :overlay, locale: :en)
  end

  test "missing overlay key falls through to base and duplicate requests remain separate" do
    @overlay.store_translations(:en, overlay: { headline: nil })
    @base.store_translations(:en,
      overlay: { headline: 'Base overlay' },
      base: { headline: 'Base headline' },
      enabled: false
    )

    results = I18n.translate_checked([
      { key: :headline, scope: :overlay, locale: :en },
      { key: :headline, scope: :base, locale: :en },
      { key: :enabled, locale: :en }
    ])

    assert_equal [:headline, :headline, :enabled], results.map(&:key)
    assert_equal [:empty_translation, :ok, :ok], results.map(&:status)
    assert_nil results[0].translation
    assert_equal 'Base headline', results[1].translation
    assert_equal false, results[2].translation
  end
end
