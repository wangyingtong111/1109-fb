require 'test_helper'

class I18nBackendSourceTest < I18n::TestCase
  class Backend < I18n::Backend::Simple
    include I18n::Backend::Fallbacks
    include I18n::Backend::Source
  end

  class PlainBackend < I18n::Backend::Simple
    include I18n::Backend::Source
  end

  def setup
    super
    I18n.enforce_available_locales = false
    I18n.fallbacks = I18n::Locale::Fallbacks.new(
      :"fr-CA" => [:"fr-CA", :fr, :en],
      :fr => [:fr, :en],
      :en => [:en]
    )
    I18n.backend = Backend.new

    @dynamic_calls = 0
    dynamic = lambda { |_key, _options|
      @dynamic_calls += 1
      "Dynamic EN %{name}"
    }

    store_translations(:en,
      :plain => 'Plain EN',
      :greet => 'Hello %{name}',
      :dynamic => dynamic,
      :final => 'Final EN',
      :mid => :final,
      :tree => { :a => 'A', :b => 'B' },
      :plural => { :one => 'one %{count}', :other => 'other %{count}' }
    )
    store_translations(:fr,
      :via_alias => :final,
      :start => :mid
    )
  end

  test "ordinary translate still returns a plain interpolated String" do
    assert_equal 'Hello Sam', I18n.t(:greet, :name => 'Sam', :locale => :en)
    refute I18n.t(:greet, :name => 'Sam', :locale => :en).is_a?(I18n::Backend::Translation::Result)
  end

  test "with_source returns a Result pairing translation and Source" do
    result = I18n.t(:plain, :locale => :en, :with_source => true)
    assert_instance_of I18n::Backend::Translation::Result, result
    assert_instance_of I18n::Backend::Translation::Source, result.source
    assert_equal 'Plain EN', result.translation
  end

  test "interpolation is applied to the returned translation" do
    result = I18n.t(:greet, :name => 'Sam', :locale => :en, :with_source => true)
    assert_equal 'Hello Sam', result.translation
  end

  test "source exposes entry locale, jumps, final locale and default flag" do
    source = I18n.t(:plain, :locale => :en, :with_source => true).source
    assert_equal :en, source.entry_locale
    assert_equal [], source.jumps
    assert_equal :en, source.locale
    assert_equal false, source.default?
    assert_equal(
      { :entry_locale => :en, :jumps => [], :locale => :en, :default => false },
      source.to_h
    )
  end

  test "fr-CA follows a fr alias and resolves to the en dynamic entry with real origin" do
    result = I18n.t(:via_alias, :locale => :"fr-CA", :with_source => true, :name => 'X')
    assert_equal 'Final EN', result.translation
    assert_equal :"fr-CA", result.source.entry_locale
    assert_equal [:final], result.source.jumps
    assert_equal :en, result.source.locale
    refute result.source.default?
  end

  test "records every symbol hop in the resolution chain" do
    source = I18n.t(:start, :locale => :"fr-CA", :with_source => true).source
    assert_equal [:mid, :final], source.jumps
    assert_equal :en, source.locale
  end

  test "a fallback locale that serves the value is reported as the final locale" do
    store_translations(:de, :only_here => 'German value')
    I18n.fallbacks = I18n::Locale::Fallbacks.new(
      :"de-AT" => [:"de-AT", :de], :de => [:de]
    )
    source = I18n.t(:only_here, :locale => :"de-AT", :with_source => true).source
    assert_equal :"de-AT", source.entry_locale
    assert_equal :de, source.locale
    assert_equal [], source.jumps
  end

  test "a dynamic entry is evaluated once per translate and keeps its real source" do
    before = @dynamic_calls
    result = I18n.t(:dynamic, :locale => :en, :with_source => true, :name => 'Y')
    assert_equal 1, @dynamic_calls - before
    assert_equal 'Dynamic EN Y', result.translation
    assert_equal :en, result.source.locale
    refute result.source.default?
  end

  test "a literal string default is reported as the source when no candidate exists" do
    result = I18n.t(:nope, :locale => :"fr-CA", :with_source => true, :default => 'Generic text')
    assert_equal 'Generic text', result.translation
    assert result.source.default?
    assert_equal :"fr-CA", result.source.entry_locale
  end

  test "a Proc literal default is reported as the source when no candidate exists" do
    result = I18n.t(:nope, :locale => :en, :with_source => true,
      :default => lambda { |_key, _options| 'Literal Proc Default' })
    assert_equal 'Literal Proc Default', result.translation
    assert result.source.default?
  end

  test "a Symbol default that resolves to a real key is not flagged as default" do
    result = I18n.t(:nope, :locale => :en, :with_source => true, :default => :plain)
    assert_equal 'Plain EN', result.translation
    refute result.source.default?
    assert_equal :en, result.source.locale
  end

  test "an array default falling through to a literal is flagged as default" do
    result = I18n.t(:nope, :locale => :en, :with_source => true,
      :default => [:missing_symbol, 'Lit'])
    assert_equal 'Lit', result.translation
    assert result.source.default?
  end

  test "a pluralized literal Hash default is flagged as default" do
    result = I18n.t(:nope, :locale => :en, :with_source => true,
      :count => 1, :default => { :one => 'one d', :other => 'other d' })
    assert_equal 'one d', result.translation
    assert result.source.default?
  end

  test "an explicit nil default wraps a nil translation while ordinary calls return nil" do
    result = I18n.t(:nope, :locale => :en, :with_source => true, :default => nil)
    assert_instance_of I18n::Backend::Translation::Result, result
    assert_nil result.translation
    assert_nil I18n.t(:nope, :locale => :en, :default => nil)
  end

  test "pluralization still works with source tracking" do
    result = I18n.t(:plural, :locale => :en, :with_source => true, :count => 2)
    assert_equal 'other 2', result.translation
    assert_equal :en, result.source.locale
  end

  test "a hash subtree keeps its type with source tracking" do
    result = I18n.t(:tree, :locale => :en, :with_source => true)
    assert_equal({ :a => 'A', :b => 'B' }, result.translation)
  end

  test "bulk translate returns a Result per key" do
    results = I18n.t([:plain, :greet], :locale => :en, :with_source => true, :name => 'Bulk')
    assert results.all? { |item| item.is_a?(I18n::Backend::Translation::Result) }
    assert_equal ['Plain EN', 'Hello Bulk'], results.map(&:translation)
  end

  test "source and result objects are immutable" do
    result = I18n.t(:plain, :locale => :en, :with_source => true)
    assert result.frozen?
    assert result.source.frozen?
  end

  test "works without the Fallbacks module for direct hits and literal defaults" do
    I18n.backend = PlainBackend.new
    store_translations(:en, :plain => 'Plain EN')
    result = I18n.t(:plain, :locale => :en, :with_source => true)
    assert_equal :en, result.source.locale
    defaulted = I18n.t(:gone, :locale => :en, :with_source => true, :default => 'D')
    assert defaulted.source.default?
    assert_equal 'D', defaulted.translation
  end
end
