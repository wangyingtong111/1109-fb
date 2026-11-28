require 'test_helper'

class I18nInterpolationScannerTest < I18n::TestCase
  test "interpolation_keys returns variables with paths for a notification tree" do
    store_translations(:en, {
      notice: {
        body: 'Hi %{name}',
        buttons: ['Skip', 'Open %<target>s'],
        title: '100%%'
      }
    })

    assert_equal [[[:body], ['name']], [[:buttons, 1], ['target']]], I18n.interpolation_keys('notice')
    assert_equal ['name'], I18n.interpolation_keys('notice.body')
    assert_equal [], I18n.interpolation_keys('notice.title')
    assert_equal({ 'name' => [[:body]], 'target' => [[:buttons, 1]] }, I18n.interpolation_paths('notice'))
  end

  test "paths keep Hash keys and Array indices as their original objects" do
    store_translations(:en, {
      kinds: {
        1 => 'Hash %{one}',
        list: ['first', 'Array %{two}']
      }
    })

    paths = I18n.interpolation_keys('kinds')
    assert_equal [[[1], ['one']], [[:list, 1], ['two']]], paths
    assert_instance_of Integer, paths[0][0][0]
    assert_instance_of Integer, paths[1][0][1]
  end

  test "raw paths distinguish String keys, Integer keys, and Array indices" do
    report = I18n::InterpolationScanner.scan({
      '1' => 'String key %{string_key}',
      1 => 'Integer key %{integer_key}',
      list: ['first', 'Array index %{array_key}']
    })

    paths = report.paths.map(&:first)
    assert_equal [['1'], [1], [:list, 1]], paths
    assert_instance_of String, paths[0][0]
    assert_instance_of Integer, paths[1][0]
    assert_instance_of Integer, paths[2][1]
  end

  test "shared strings are reported at every occurrence" do
    shared = 'Open %<target>s'
    store_translations(:en, {
      shared: {
        buttons: ['Skip', shared],
        1 => shared
      }
    }, skip_symbolize_keys: true)

    assert_equal [[[:buttons, 1], ['target']], [[1], ['target']]], I18n.interpolation_keys('shared')
  end

  test "literal percent and deferred nodes are locatable without calling the proc" do
    calls = 0
    store_translations(:en, {
      deferred: {
        literal: '100%%',
        dynamic: -> { calls += 1; 'Late %{late}' }
      }
    }, skip_symbolize_keys: true)

    report = I18n.interpolation_check('deferred')

    assert_equal 0, calls
    assert_equal [[:literal], []], report.entries[0]
    assert_equal [[:dynamic], []], report.entries[1]
    assert_equal [[:dynamic]], report.unchecked.map(&:path)
    assert_equal({}, report.variables)
  end

  test "cycles are reported while normal shared containers stay per occurrence" do
    shared = { text: 'Hi %{name}' }
    root = { left: shared, right: shared }
    shared[:parent] = root

    store_translations(:en, { cycle: root }, skip_symbolize_keys: true)
    report = I18n.interpolation_check('cycle')

    assert_equal [[[:left, :text], ['name']], [[:right, :text], ['name']]], report.paths
    assert_equal [[:left, :parent], [:right, :parent]], report.cycle_paths
  end
end
