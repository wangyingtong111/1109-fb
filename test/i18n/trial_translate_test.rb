require 'test_helper'

class I18nTrialTranslateTest < I18n::TestCase
  def setup
    super
    store_translations(:en, :service_notification => {
      :title => 'Your order %{title}',
      :body => 'Hi %{name}, your order %{name} is ready',
      :buttons => ['Got it', 'Track order %{order}']
    })
    I18n.locale = :en
  end

  test "trial_translate fills given values and keeps placeholders for missing ones" do
    result = I18n.trial_translate(:service_notification, :title => '#123')
    assert_equal({
      :title => 'Your order #123',
      :body => 'Hi %{name}, your order %{name} is ready',
      :buttons => ['Got it', 'Track order %{order}']
    }, result.text)
  end

  test "trial_translate locates missing variables per node" do
    result = I18n.trial_translate(:service_notification, :title => '#123')
    assert_equal({ [:body] => [:name], [:buttons, 1] => [:order] }, result.missing)
    assert result.missing?
  end

  test "trial_translate lists a variable once per node even if used multiple times" do
    result = I18n.trial_translate(:service_notification, :title => '#123')
    assert_equal [:name], result.missing[[:body]]
  end

  test "trial_translate interpolates given values within a string that also misses variables" do
    store_translations(:en, :mixed => 'Hi %{name}, your order %{title}')
    result = I18n.trial_translate(:mixed, :title => '#123')
    assert_equal 'Hi %{name}, your order #123', result.text
    assert_equal({ [] => [:name] }, result.missing)
  end

  test "trial_translate reports no missing variables when all values are given" do
    result = I18n.trial_translate(:service_notification, :title => '#123', :name => 'Jane', :order => '#123')
    assert_equal({}, result.missing)
    refute result.missing?
    assert_equal 'Your order #123', result.text[:title]
    assert_equal 'Hi Jane, your order Jane is ready', result.text[:body]
    assert_equal ['Got it', 'Track order #123'], result.text[:buttons]
  end

  test "trial_translate handles escaped percent signs" do
    store_translations(:en, :progress => '100%% done for %{name}')
    result = I18n.trial_translate(:progress)
    assert_equal '100% done for %{name}', result.text
    assert_equal({ [] => [:name] }, result.missing)
  end

  test "trial_translate supports pluralization like translate" do
    store_translations(:en, :inbox => { :one => 'one message for %{name}', :other => '%{count} messages for %{name}' })
    result = I18n.trial_translate(:inbox, :count => 2)
    assert_equal '2 messages for %{name}', result.text
    assert_equal({ [] => [:name] }, result.missing)
  end

  test "trial_translate supports defaults like translate" do
    result = I18n.trial_translate(:missing_key, :default => 'Hi %{name}')
    assert_equal 'Hi %{name}', result.text
    assert_equal({ [] => [:name] }, result.missing)
  end

  test "trial_translate handles missing translations like translate" do
    assert_raises(I18n::MissingTranslationData) { I18n.trial_translate(:missing_key, :raise => true) }
  end

  test "translate keeps raising MissingInterpolationArgument on missing variables" do
    assert_raises(I18n::MissingInterpolationArgument) do
      I18n.translate(:'service_notification.body', :title => '#123')
    end
  end
end
