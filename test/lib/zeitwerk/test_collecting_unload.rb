# frozen_string_literal: true

require 'test_helper'

class TestCollectingUnload < LoaderTest
  test 'unload with on_unload_error: :collect returns a report' do
    with_setup([['x.rb', 'X = 1']]) do
      assert X
      report = loader.unload(on_unload_error: :collect)

      assert_instance_of Zeitwerk::UnloadReport, report
      assert_empty report.failures
    end
  end

  test 'unload rejects unknown on_unload_error options' do
    with_setup([['x.rb', 'X = 1']]) do
      assert X
      error = assert_raises(Zeitwerk::InvalidOnUnloadErrorOption) do
        loader.unload(on_unload_error: :bogus)
      end
      assert_includes error.message, ':bogus'
    end
  end

  test 'collect mode runs every callback and reports each failure with its constant and value' do
    on_teardown { loader.__unload(on_unload_error: :collect) }

    files = [
      ['a.rb', 'A = :a_value'],
      ['b.rb', 'B = :b_value']
    ]
    with_setup(files) do
      entered = []
      completed = []

      loader.on_unload('A') do |value, abspath|
        entered << [value, abspath]
        raise 'A boom'
      end
      loader.on_unload('B') do |value, abspath|
        completed << [value, abspath]
      end

      assert A
      assert B

      report = loader.unload(on_unload_error: :collect)

      assert report.failures?
      assert_equal 1, report.failures.length

      failure = report.failures.first
      assert_equal 'A', failure.cpath
      assert_equal :a_value, failure.value
      assert_abspath 'a.rb', failure.abspath
      assert_kind_of RuntimeError, failure.error
      assert_equal 'A boom', failure.error.message

      assert_equal [[:a_value, File.expand_path('a.rb', TMP_DIR)]], entered
      assert_equal [[:b_value, File.expand_path('b.rb', TMP_DIR)]], completed
    end
  end

  test 'a failing callback does not stop the remaining callbacks in collect mode' do
    on_teardown { loader.__unload(on_unload_error: :collect) }

    files = [
      ['a.rb', 'A = 1'],
      ['b.rb', 'B = 2'],
      ['c.rb', 'C = 3']
    ]
    with_setup(files) do
      calls = []
      loader.on_unload { |cpath, _value, _abspath| calls << cpath; raise 'boom' }

      assert A; assert B; assert C

      report = loader.unload(on_unload_error: :collect)

      assert_equal %w[A B C], calls.sort
      assert_equal %w[A B C], report.failures.map(&:cpath).sort
    end
  end

  test 'collect mode still unloads loaded constants and configured autoloads' do
    on_teardown { loader.__unload(on_unload_error: :collect) }

    files = [
      ['a.rb', 'A = 1'],
      ['b.rb', 'B = 2'],
      ['never.rb', 'Never = 3']
    ]
    with_setup(files) do
      loader.on_unload('A') { raise 'boom' }

      assert A
      assert B
      assert Object.const_defined?(:Never) # autoload configured, file not read

      loaded_features_before = $LOADED_FEATURES.dup
      loader.unload(on_unload_error: :collect)

      assert !Object.const_defined?(:A)
      assert !Object.const_defined?(:B)
      assert !Object.const_defined?(:Never)

      refute required?('a.rb')
      refute required?('b.rb')
      assert $LOADED_FEATURES.length <= loaded_features_before.length
    end
  end

  test 'unread autoloads are removed without loading their files in collect mode' do
    on_teardown { loader.__unload(on_unload_error: :collect) }

    files = [
      ['a.rb', 'A = 1'],
      ['never.rb', '$never_loaded = true; Never = 3']
    ]
    with_setup(files) do
      $never_loaded = false
      loader.on_unload('A') { raise 'boom' }

      assert A
      loader.unload(on_unload_error: :collect)

      assert !$never_loaded
      assert !required?('never.rb')
    end
  end

  test 'collect mode reload sets up the next generation and callbacks run only once' do
    on_teardown { loader.__unload(on_unload_error: :collect) }

    files = [
      ['a.rb', 'A = 1'],
      ['b.rb', 'B = 2']
    ]
    with_setup(files) do
      a_calls = 0
      b_calls = 0
      loader.on_unload('A') { a_calls += 1; raise 'boom' }
      loader.on_unload('B') { b_calls += 1 }

      assert A
      assert B

      File.write('a.rb', 'A = 10')

      report = loader.reload(on_unload_error: :collect)

      assert report.failures?
      assert_equal 1, report.failures.length
      assert_equal 1, a_calls
      assert_equal 1, b_calls

      assert_equal 10, A
      assert_equal 2, B
    end
  end

  test 'the next generation re-reads files whose callback failed in the previous one' do
    on_teardown { loader.__unload(on_unload_error: :collect) }

    with_setup([['a.rb', 'A = 1']]) do
      loader.on_unload('A') { raise 'boom' }

      assert A
      loader.reload(on_unload_error: :collect)

      assert !required?('a.rb')

      File.write('a.rb', 'A = 42')
      assert_equal 42, A
    end
  end

  test 'the report only records paths unloaded in its own generation' do
    files = [
      ['a.rb', 'A = 1'],
      ['b.rb', 'B = 2']
    ]
    with_setup(files) do
      loader.on_unload('A') {}
      loader.on_unload('B') {}

      assert A

      first_report = loader.reload(on_unload_error: :collect)
      assert_equal [File.expand_path('a.rb', TMP_DIR)], first_report.unloaded

      assert A
      assert B
      second_report = loader.reload(on_unload_error: :collect)
      assert_equal [File.expand_path('a.rb', TMP_DIR), File.expand_path('b.rb', TMP_DIR)].sort, second_report.unloaded.sort
    end
  end

  test 'default mode still propagates the first callback error' do
    on_teardown { loader.__unload(on_unload_error: :collect) }

    files = [
      ['a.rb', 'A = 1'],
      ['b.rb', 'B = 2']
    ]
    with_setup(files) do
      calls = []
      loader.on_unload { |cpath, _value, _abspath| calls << cpath; raise 'boom' }

      assert A
      assert B

      assert_raises(RuntimeError, 'boom') { loader.unload }
      assert_equal 1, calls.length
    end
  end

  test 'externally registered root namespaces survive collect mode unload' do
    on_teardown do
      loader.__unload(on_unload_error: :collect)
      remove_const :Admin if Object.const_defined?(:Admin)
    end

    Object.const_set(:Admin, Module.new)
    admin_files = [['admin/user.rb', 'Admin::User = 1']]

    with_files(admin_files) do
      loader.push_dir('admin', namespace: Object.const_get(:Admin))
      loader.setup

      loader.on_unload('User') { raise 'boom' }

      assert Object.const_get(:Admin)::User
      loader.unload(on_unload_error: :collect)

      assert !Object.const_get(:Admin).const_defined?(:User)
      assert Object.const_defined?(:Admin)
    end
  end
end
