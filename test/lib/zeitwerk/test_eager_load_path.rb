# frozen_string_literal: true

require 'pathname'
require 'test_helper'

class TestEagerLoadPath < LoaderTest
  test 'eager loads a directory excluded from the regular eager load' do
    files = [
      ['regular.rb', 'Regular = 1'],
      ['a/a_thing.rb', 'A::AThing = 1'],
      ['b/b_thing.rb', 'B::BThing = 1']
    ]
    with_setup(files) do
      loader.do_not_eager_load('a')
      loader.do_not_eager_load('b')
      loader.eager_load

      assert required?(files[0])
      assert !required?(files[1])
      assert !required?(files[2])

      loader.eager_load_path('a')

      assert required?(files[1])
      assert !required?(files[2])
    end
  end

  test 'the supplementary load does not touch the constants loaded in the first wave' do
    files = [
      ['regular.rb', 'Regular = 1'],
      ['a/a_thing.rb', 'A::AThing = 1']
    ]
    with_setup(files) do
      loader.do_not_eager_load('a')
      loader.eager_load

      original = Regular
      loader.eager_load_path('a')

      assert_same original, Regular
      assert required?(files[1])
    end
  end

  test 'does not require calling setup again' do
    files = [['a/a_thing.rb', 'A::AThing = 1']]
    with_setup(files) do
      loader.do_not_eager_load('a')
      loader.eager_load

      def loader.setup
        raise 'setup must not be invoked again'
      end

      loader.eager_load_path('a')

      assert required?(files[0])
    end
  end

  test 'works after a regular eager load already ran' do
    files = [
      ['regular.rb', 'Regular = 1'],
      ['a/a_thing.rb', 'A::AThing = 1']
    ]
    with_setup(files) do
      loader.do_not_eager_load('a')
      loader.eager_load

      assert loader.instance_variable_get(:@eager_loaded)

      loader.eager_load_path('a')

      assert required?(files[1])
    end
  end

  test 'eager loads collapsed subdirectories of the selected directory' do
    files = [
      ['a/collapsed/c_thing.rb', 'A::CThing = 1'],
      ['a/a_thing.rb', 'A::AThing = 1']
    ]
    with_setup(files) do
      loader.do_not_eager_load('a')
      loader.eager_load

      loader.eager_load_path('a')

      assert required?(files)
    end
  end

  test 'never executes ignored files, even while force loading the selected directory' do
    files = [
      ['a/a_thing.rb', 'A::AThing = 1'],
      ['a/ignored.rb', 'IGNORED = raise("ignored files are never loaded")']
    ]
    with_files(files) do
      loader.push_dir('.')
      loader.ignore('a/ignored.rb')
      loader.do_not_eager_load('a')
      loader.setup
      loader.eager_load

      loader.eager_load_path('a')

      assert required?(files[0])
      assert !required?(files[1])
      assert !Object.const_defined?(:IGNORED, false)
    end
  end

  test 'a directory ignored in its entirety stays out of reach' do
    files = [['ignored/x.rb', 'IGNORED = raise("ignored directories are never loaded")']]
    with_files(files) do
      loader.push_dir('.')
      loader.ignore('ignored')
      loader.setup

      loader.eager_load_path('ignored')

      assert !required?(files[0])
      assert !Object.const_defined?(:IGNORED, false)
    end
  end

  test 'leaves the other optional block deferred and still autoloadable' do
    files = [
      ['a/a_thing.rb', 'A::AThing = 1'],
      ['b/b_thing.rb', 'B::BThing = 1']
    ]
    with_setup(files) do
      loader.do_not_eager_load('a')
      loader.do_not_eager_load('b')
      loader.eager_load

      loader.eager_load_path('a')

      assert !required?(files[1])
      assert B::BThing
      assert required?(files[1])
    end
  end

  test 'selecting the same directory again does not load its files twice' do
    files = [['a/a_thing.rb', 'A::AThing = 1']]
    with_setup(files) do
      loader.do_not_eager_load('a')
      loader.eager_load

      loader.eager_load_path('a')
      loader.eager_load_path('a')

      assert_equal 1, $LOADED_FEATURES.count { |feature| feature.end_with?('a/a_thing.rb') }
    end
  end

  test 'selecting the same directory again fires no new on_load callbacks' do
    files = [['a/a_thing.rb', 'A::AThing = 1']]
    with_setup(files) do
      loader.do_not_eager_load('a')
      loader.eager_load

      calls = 0
      loader.on_load('A::AThing') { calls += 1 }

      loader.eager_load_path('a')
      loader.eager_load_path('a')

      assert_equal 1, calls
    end
  end

  test 'interprets eager load exclusions by physical location in shared namespaces' do
    files = [
      ['rd1/m/from_a.rb', 'M::FromA = 1'],
      ['rd2/m/from_b.rb', 'M::FromB = 1']
    ]
    with_setup(files, dirs: %w(rd1 rd2)) do
      loader.do_not_eager_load('rd1')
      loader.do_not_eager_load('rd2')
      loader.eager_load

      loader.eager_load_path('rd1')

      assert required?(files[0])
      assert !required?(files[1])
      assert M::FromA
    end
  end

  test 'does not cross an excluded ancestor to reach a descendant' do
    files = [
      ['excluded/n/x.rb', 'Excluded::N::X = 1'],
      ['excluded/n/a.rb', 'Excluded::N::A = 1']
    ]
    with_setup(files) do
      loader.do_not_eager_load('excluded')
      loader.eager_load

      loader.eager_load_path('excluded/n')

      assert files.none? { |file| required?(file) }
    end
  end

  test 'activates an excluded directory itself together with its descendants' do
    files = [
      ['excluded/n/x.rb', 'Excluded::N::X = 1'],
      ['excluded/n/a.rb', 'Excluded::N::A = 1']
    ]
    with_setup(files) do
      loader.do_not_eager_load('excluded')
      loader.eager_load

      loader.eager_load_path('excluded')

      assert required?(files)
    end
  end

  test 'accepts an individual Ruby file' do
    files = [
      ['a/a_thing.rb', 'A::AThing = 1'],
      ['a/other.rb', 'A::Other = 1']
    ]
    with_setup(files) do
      loader.do_not_eager_load('a')
      loader.eager_load

      loader.eager_load_path('a/a_thing.rb')

      assert required?(files[0])
      assert !required?(files[1])
    end
  end

  test 'accepts a Pathname' do
    files = [['a/a_thing.rb', 'A::AThing = 1']]
    with_setup(files) do
      loader.do_not_eager_load('a')
      loader.eager_load

      loader.eager_load_path(Pathname.new('a'))

      assert required?(files[0])
    end
  end

  test 'a full forced eager load still reaches the block left behind' do
    files = [
      ['regular.rb', 'Regular = 1'],
      ['b/b_thing.rb', 'B::BThing = 1']
    ]
    with_setup(files) do
      loader.do_not_eager_load('b')
      loader.reload
      loader.eager_load(force: true)

      assert required?(files[1])
    end
  end

  test 'raises if the argument does not exist' do
    with_setup do
      e = assert_raises(Zeitwerk::Error) { loader.eager_load_path('nope.rb') }
      assert_equal "#{File.expand_path('nope.rb')} does not exist", e.message
    end
  end

  test 'raises if the argument is a non-Ruby file' do
    with_setup([['README.md', '']]) do
      e = assert_raises(Zeitwerk::Error) { loader.eager_load_path('README.md') }
      assert_equal "#{File.expand_path('README.md')} is not a Ruby file", e.message
    end
  end

  test 'raises if the directory is not managed by the loader' do
    with_files([['managed/x.rb', 'X = 1']]) do
      unmanaged = File.expand_path('unmanaged')
      FileUtils.mkdir_p(unmanaged)

      loader.push_dir('managed')
      loader.setup

      e = assert_raises(Zeitwerk::Error) { loader.eager_load_path(unmanaged) }
      assert_equal "I do not manage #{unmanaged}", e.message
    end
  end

  test 'raises if the file argument is ignored' do
    with_setup([['ignored.rb', 'IGNORED = 1']]) do
      e = assert_raises(Zeitwerk::Error) { loader.eager_load_path('ignored.rb') }
      assert_equal "#{File.expand_path('ignored.rb')} is ignored", e.message
    end
  end

  test 'raises if the file argument is shadowed' do
    files = [
      ['rd1/x.rb', 'X = 1'],
      ['rd2/x.rb', 'SHADOWED = 1']
    ]
    with_setup(files) do
      e = assert_raises(Zeitwerk::Error) { loader.eager_load_path('rd2/x.rb') }
      assert_equal "#{File.expand_path('rd2/x.rb')} is shadowed", e.message
    end
  end

  test 'raises if called before setup' do
    assert_raises(Zeitwerk::SetupRequired) do
      loader.eager_load_path(__dir__)
    end
  end
end
