require 'test_helper'

class I18nBackendChainTest < I18n::TestCase
  def setup
    super
    @first  = backend(:en => {
      :foo => 'Foo', :formats => {
        :short => 'short',
        :subformats => {:short => 'short'},
      },
      :plural_1 => { :one => '%{count}' },
      :dates => {:a => "A"},
      :fallback_bar => nil,
    })
    @second = backend(:en => {
      :bar => 'Bar', :formats => {
        :long => 'long',
        :subformats => {:long => 'long'},
      },
      :plural_2 => { :one => 'one' },
      :dates => {:a => "B", :b => "B"},
      :fallback_bar => 'Bar',
    })
    @chain  = I18n.backend = I18n::Backend::Chain.new(@first, @second)
  end

  test "looks up translations from the first chained backend" do
    assert_equal 'Foo', @first.send(:translations)[:en][:foo]
    assert_equal 'Foo', I18n.t(:foo)
  end

  test "looks up translations from the second chained backend" do
    assert_equal 'Bar', @second.send(:translations)[:en][:bar]
    assert_equal 'Bar', I18n.t(:bar)
  end

  test "defaults only apply to lookups on the last backend in the chain" do
    assert_equal 'Foo', I18n.t(:foo, :default => 'Bah')
    assert_equal 'Bar', I18n.t(:bar, :default => 'Bah')
    assert_equal 'Bah', I18n.t(:bah, :default => 'Bah') # default kicks in only here
  end

  test "default" do
    assert_equal 'Fuh',  I18n.t(:default => 'Fuh')
    assert_equal 'Zero', I18n.t(:default => { :zero => 'Zero' }, :count => 0)
    assert_equal({ :zero => 'Zero' }, I18n.t(:default => { :zero => 'Zero' }))
    assert_equal 'Foo', I18n.t(:default => :foo)
  end

  test 'default is returned if translation is missing' do
    assert_equal({}, I18n.t(:'i18n.transliterate.rule', :locale => 'en', :default => {}))
  end

  test "namespace lookup collects results from all backends and merges deep hashes" do
    assert_equal({:long=>"long", :subformats=>{:long=>"long", :short=>"short"}, :short=>"short"}, I18n.t(:formats))
  end

  test "namespace lookup collects results from all backends and lets leftmost backend take priority" do
    assert_equal({ :a => "A", :b => "B" }, I18n.t(:dates))
  end

  test "namespace lookup lets the leftmost hash win over a later scalar" do
    first = backend(:en => { :queue => { :detail => { :title => 'override' } } })
    second = backend(:en => { :queue => { :detail => 'base' } })
    I18n.backend = I18n::Backend::Chain.new(first, second)

    assert_equal({ :title => 'override' }, I18n.t(:'queue.detail'))
  end

  test "namespace lookup treats nil as missing and keeps the later value" do
    first = backend(:en => { :queue => { :detail => nil } })
    second = backend(:en => { :queue => { :detail => 'base detail' } })
    I18n.backend = I18n::Backend::Chain.new(first, second)

    assert_equal 'base detail', I18n.t(:'queue.detail')
    assert_equal({ :detail => 'base detail' }, I18n.t(:queue))
    assert_equal 'base detail', I18n.backend.send(:translations)[:en][:queue][:detail]
  end

  test "shadowing can be enabled for a chain" do
    first = backend(:en => { :queue => { :detail => 'waiting' } })
    second = backend(:en => { :queue => { :detail => { :title => 'base detail' }, :title => 'base' } })
    I18n.backend = I18n::Backend::Chain.new(first, second, :shadowing => true)

    assert_equal 'waiting', I18n.t(:'queue.detail')
    assert_equal({ :detail => 'waiting', :title => 'base' }, I18n.t(:queue))
    assert_equal 'base', I18n.t(:'queue.title')
    assert_equal 'Translation missing: en.queue.detail.title', I18n.t(:'queue.detail.title')
    refute I18n.exists?(:'queue.detail.title')
    assert I18n.backend.shadowed?(:en, :'queue.detail.title')
    refute I18n.backend.shadowed?(:en, :'queue.title')
  end

  test "shadowing reports the sealing key when raising" do
    first = backend(:en => { :queue => { :detail => 'waiting' } })
    second = backend(:en => { :queue => { :detail => { :title => 'base detail' } } })
    I18n.backend = I18n::Backend::Chain.new(first, second, :shadowing => true)

    error = assert_raises(I18n::MissingTranslationData) { I18n.t!(:'queue.detail.title') }
    assert_predicate error, :shadowed?
    assert_equal [:en, :queue, :detail], error.shadowed_by
  end

  test "shadowing can be enabled or disabled for a single lookup" do
    first = backend(:en => { :queue => { :detail => 'waiting' } })
    second = backend(:en => { :queue => { :detail => { :title => 'base detail' } } })
    I18n.backend = I18n::Backend::Chain.new(first, second)

    assert_equal 'base detail', I18n.t(:'queue.detail.title')
    assert_equal 'Translation missing: en.queue.detail.title', I18n.t(:'queue.detail.title', :shadowing => true)
    assert_equal 'base detail', I18n.t(:'queue.detail.title', :shadowing => false)
    assert_equal 'base detail', I18n.t(:'queue.detail.title', :inherit => true)
    assert_equal 'Translation missing: en.queue.detail.title', I18n.t(:'queue.detail.title', :inherit => false)
    assert_equal 'Translation missing: en.queue.detail.title', I18n.t(:'queue.detail.title', :shadow => true)
    assert_equal 'Translation missing: en.queue.detail.title', I18n.t(:'queue.detail.title', :seal => true)
  end

  test "non-policy option values still interpolate when shadowing is not enabled" do
    first = backend(:en => { :greeting => 'Hello %{shadowing}', :notice => 'Hi %{override}' })
    I18n.backend = I18n::Backend::Chain.new(first)

    assert_equal 'Hello name', I18n.t(:greeting, :shadowing => 'name')
    assert_equal 'Hi value', I18n.t(:notice, :override => 'value')
  end

  test "shadowing keeps a valid false value and does not fall back" do
    first = backend(:en => { :queue => { :detail => false } })
    second = backend(:en => { :queue => { :detail => { :title => 'base detail' }, :title => 'base' } })
    I18n.backend = I18n::Backend::Chain.new(first, second, :shadowing => true)

    assert_equal false, I18n.t(:'queue.detail')
    assert_equal false, I18n.t(:'queue.detail', :default => 'default')
    assert I18n.exists?(:'queue.detail')
    assert_equal({ :detail => false, :title => 'base' }, I18n.t(:queue))
    assert_equal false, I18n.backend.send(:translations)[:en][:queue][:detail]
  end

  test "shadowing still allows an explicit default below a sealed key" do
    first = backend(:en => { :queue => { :detail => 'waiting' } })
    second = backend(:en => { :queue => { :detail => { :title => 'base detail' } } })
    I18n.backend = I18n::Backend::Chain.new(first, second, :shadowing => true)

    assert_equal 'fallback', I18n.t(:'queue.detail.title', :default => 'fallback')
  end

  test "batch lookups follow the same shadowing rules as single lookups" do
    first = backend(:en => { :queue => { :detail => 'waiting' } })
    second = backend(:en => { :queue => { :detail => { :title => 'base detail' }, :title => 'base' } })
    I18n.backend = I18n::Backend::Chain.new(first, second, :shadowing => true)

    assert_equal [
      'waiting',
      { :detail => 'waiting', :title => 'base' },
      'Translation missing: en.queue.detail.title'
    ], I18n.t([:'queue.detail', :queue, :'queue.detail.title'])
  end

  test "simple backend reports the path of a sealing scalar" do
    backend = backend(:en => { :queue => { :detail => 'waiting', :title => 'base' } })

    assert_equal [:en, :queue, :detail], backend.shadowed_by(:en, :'queue.detail.title')
    assert_nil backend.shadowed_by(:en, :'queue.title')
  end

  test "namespace lookup with only the first backend returning a result" do
    assert_equal({ :one => '%{count}' }, I18n.t(:plural_1))
  end

  test "pluralization still works" do
    assert_equal '1',   I18n.t(:plural_1, :count => 1)
    assert_equal 'one', I18n.t(:plural_2, :count => 1)
  end

  test "bulk lookup collects results from all backends" do
    assert_equal ['Foo', 'Bar'], I18n.t([:foo, :bar])
    assert_equal ['Foo', 'Bar', 'Bah'], I18n.t([:foo, :bar, :bah], :default => 'Bah')
    assert_equal [{
      :long=>"long",
      :subformats=>{:long=>"long", :short=>"short"},
      :short=>"short"}, {:one=>"one"},
      "Bah"], I18n.t([:formats, :plural_2, :bah], :default => 'Bah')
  end

  test "store_translations options are not dropped while transferring to backend" do
    @first.expects(:store_translations).with(:foo, {:bar => :baz}, {:option => 'persists'})
    I18n.backend.store_translations :foo, {:bar => :baz}, {:option => 'persists'}
  end

  test 'store should call initialize on all backends and return true if all initialized' do
    @first.send :init_translations
    @second.send :init_translations
    assert I18n.backend.initialized?
  end

  test 'store should call initialize on all backends and return false if one not initialized' do
    @first.reload!
    @second.send :init_translations
    assert !I18n.backend.initialized?
  end

  test 'should reload all backends' do
    @first.send :init_translations
    @second.send :init_translations
    I18n.backend.reload!
    assert !@first.initialized?
    assert !@second.initialized?
  end

  test 'should eager load all backends' do
    I18n.backend.eager_load!
    assert @first.initialized?
    assert @second.initialized?
  end

  test "falls back to other backends for nil values" do
    assert_nil @first.send(:translations)[:en][:fallback_bar]
    assert_equal 'Bar', @second.send(:translations)[:en][:fallback_bar]
    assert_equal 'Bar', I18n.t(:fallback_bar)
  end

  test 'should be able to get all translations of all backends merged together' do
    expected = {
      en: {
        foo: 'Foo',
        bar: 'Bar',
        formats: {
          short: 'short',
          long: 'long',
          subformats: { short: 'short', long: 'long' }
        },
        plural_1: { one: "%{count}" },
        plural_2: { one: 'one' },
        dates: { a: 'A', b: 'B' },
        fallback_bar: 'Bar'
      }
    }
    assert_equal expected, I18n.backend.send(:translations)
  end

  protected

    def backend(translations)
      backend = I18n::Backend::Simple.new
      translations.each { |locale, data| backend.store_translations(locale, data) }
      backend
    end
end

class I18nBackendChainWithKeyValueTest < I18n::TestCase
  def setup_backend!(subtrees = true)
    first = I18n::Backend::KeyValue.new({}, subtrees)
    first.store_translations(:en, :plural_1 => { :one => '%{count}' })

    second = I18n::Backend::Simple.new
    second.store_translations(:en, :plural_2 => { :one => 'one' })
    I18n.backend = I18n::Backend::Chain.new(first, second)
  end

  test "subtrees enabled: looks up pluralization translations from the first chained backend" do
    setup_backend!
    assert_equal '1', I18n.t(:plural_1, count: 1)
  end

  test "subtrees disabled: looks up pluralization translations from the first chained backend" do
    setup_backend!(false)
    assert_equal '1', I18n.t(:plural_1, count: 1)
  end

  test "subtrees enabled: looks up translations from the second chained backend" do
    setup_backend!
    assert_equal 'one', I18n.t(:plural_2, count: 1)
  end

  test "subtrees disabled: looks up translations from the second chained backend" do
    setup_backend!(false)
    assert_equal 'one', I18n.t(:plural_2, count: 1)
  end
end if I18n::TestCase.key_value?
