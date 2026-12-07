# frozen_string_literal: true

require 'test_helper'

class TestDiagnostics < LoaderTest
  test 'keeps candidates, the visible external definition, and setup-time records' do
    files = [
      ['a/entry.rb', '$executed << :a_file; Entry = :a'],
      ['a/entry/child.rb', '$executed << :a_child; Entry::Child = 1'],
      ['b/entry.rb', '$executed << :b_file; Entry = :b'],
      ['ext/entry.rb', '$executed << :ext_file; module Entry; end']
    ]

    with_files(files) do |cwd|
      $executed = []
      delete_loaded_feature('ext/entry.rb')

      loader.push_dir('a')
      loader.push_dir('b')
      loader.enable_reloading

      external_file = File.expand_path('ext/entry.rb')
      Object.autoload(:Entry, external_file)

      before_setup = loader.diagnostics
      assert_empty $executed

      entry_before_setup = before_setup['Entry']
      assert_equal [:autoload, :external], [entry_before_setup.source.kind, entry_before_setup.source.provider]
      assert entry_before_setup.awaiting_external?
      assert_equal 3, entry_before_setup.candidates.size

      loader.setup

      after_setup = loader.diagnostics
      entry_after_setup = after_setup['Entry']

      assert_equal loader.all_expected_cpaths.keys.sort, after_setup.candidates.map(&:path).sort
      assert_equal [:definition, :external], [entry_after_setup.source.kind, entry_after_setup.source.provider]
      assert_equal external_file, entry_after_setup.source.path
      assert_equal 3, entry_after_setup.candidates.size
      assert_equal(
        [File.expand_path('a/entry'), File.expand_path('a/entry.rb'), File.expand_path('b/entry.rb')],
        entry_after_setup.candidates.map(&:path)
      )
      assert_equal [:shadowed, :shadowed, :shadowed], entry_after_setup.candidates.map(&:state)

      assert_equal %i[ext_file], $executed
      assert_equal :autoload, before_setup['Entry'].source.kind
      assert_equal 3, before_setup['Entry'].candidates.size

      old_external = Entry

      remove_const(:Entry)
      File.write('a/entry.rb', '$executed << :a_file; module Entry; end')
      loader.reload

      reloaded = loader.diagnostics
      entry_reloaded = reloaded['Entry']

      assert_equal %i[ext_file], $executed
      assert_equal [:autoload, :self], [entry_reloaded.source.kind, entry_reloaded.source.provider]
      assert_equal File.expand_path('a/entry.rb'), entry_reloaded.source.path

      promoted = entry_reloaded.candidates.find { |candidate| candidate.type == :directory }
      assert_equal :promoted, promoted.state
      assert_equal File.expand_path('a/entry.rb'), promoted.promoted_to

      selected = entry_reloaded.candidates.find { |candidate| candidate.path == File.expand_path('a/entry.rb') }
      assert_equal :selected, selected.state
      assert_nil selected.shadowed_by
      assert_equal :shadowed, entry_reloaded.candidates.find { |candidate| candidate.path == File.expand_path('b/entry.rb') }.state

      assert_equal :definition, after_setup['Entry'].source.kind
      assert_equal external_file, after_setup['Entry'].source.path
      assert_equal [:shadowed, :shadowed, :shadowed], after_setup['Entry'].candidates.map(&:state)

      assert_equal %i[ext_file], $executed
      assert Entry
      assert_equal %i[ext_file a_file], $executed
      refute_same old_external, Entry
    end
  ensure
    $executed = nil
    remove_const(:Entry) if Object.const_defined?(:Entry, false)
    delete_loaded_feature('ext/entry.rb')
  end

  test 'leaves a raw external autoload pending when setup only sees files' do
    files = [
      ['a/entry.rb', '$executed << :a_file; Entry = :a'],
      ['b/entry.rb', '$executed << :b_file; Entry = :b'],
      ['ext/entry.rb', '$executed << :ext_file; Entry = :ext']
    ]

    with_files(files) do
      $executed = []
      delete_loaded_feature('ext/entry.rb')

      loader.push_dir('a')
      loader.push_dir('b')
      loader.enable_reloading

      external_file = File.expand_path('ext/entry.rb')
      Object.autoload(:Entry, external_file)
      loader.setup

      snapshot = loader.diagnostics
      report = snapshot['Entry']

      assert_empty $executed
      assert_equal :autoload, report.source.kind
      assert_equal :external, report.source.provider
      assert_equal external_file, report.source.path
      assert report.awaiting_external?
      assert_equal [:shadowed, :shadowed], report.candidates.map(&:state)
    end
  ensure
    $executed = nil
    remove_const(:Entry) if Object.const_defined?(:Entry, false)
    delete_loaded_feature('ext/entry.rb')
  end

  test 'the first registered root wins after an external constant is removed' do
    files = [
      ['a/entry.rb', '$executed << :a_file; Entry = :a'],
      ['b/entry.rb', '$executed << :b_file; Entry = :b'],
      ['ext/entry.rb', '$executed << :ext_file; Entry = :ext']
    ]

    with_files(files) do
      $executed = []
      delete_loaded_feature('ext/entry.rb')

      loader.push_dir('a')
      loader.push_dir('b')
      loader.enable_reloading

      Object.autoload(:Entry, File.expand_path('ext/entry.rb'))
      loader.setup

      shadowed = loader.diagnostics
      assert_equal :autoload, shadowed['Entry'].source.kind
      assert_equal :external, shadowed['Entry'].source.provider
      assert_equal [:shadowed, :shadowed], shadowed['Entry'].candidates.map(&:state)

      remove_const(:Entry)
      loader.reload

      reloaded = loader.diagnostics
      report = reloaded['Entry']
      a_file = File.expand_path('a/entry.rb')
      b_file = File.expand_path('b/entry.rb')
      a_candidate = report.candidates.find { |candidate| candidate.path == a_file }
      b_candidate = report.candidates.find { |candidate| candidate.path == b_file }

      assert_empty $executed
      assert_equal :self, report.source.provider
      assert_equal a_file, report.source.path
      assert_equal :selected, a_candidate.state
      assert_equal :shadowed, b_candidate.state
      assert_equal a_file, b_candidate.shadowed_by.path
    end
  ensure
    $executed = nil
    remove_const(:Entry) if Object.const_defined?(:Entry, false)
    delete_loaded_feature('ext/entry.rb')
  end

  test 'reports a pending autoload registered by another loader without evaluating it' do
    files = [
      ['ext/entry.rb', '$executed << :ext_file; Entry = :ext'],
      ['a/entry.rb', '$executed << :a_file; Entry = :a'],
      ['b/entry.rb', '$executed << :b_file; Entry = :b']
    ]

    with_files(files) do
      $executed = []
      delete_loaded_feature('ext/entry.rb')

      assert !Object.const_defined?(:Entry, false), Object.const_source_location(:Entry).inspect

      other_loader = Zeitwerk::Loader.new
      other_loader.push_dir('ext')
      other_loader.enable_reloading
      other_loader.setup

      assert Object.autoload?(:Entry), [other_loader.__roots, other_loader.__autoloads, other_loader.__shadowed_files].inspect

      loader.push_dir('a')
      loader.push_dir('b')
      loader.enable_reloading

      snapshot = loader.diagnostics
      report = snapshot['Entry']

      assert_empty $executed
      assert report.source, report.to_h.inspect
      assert_equal :autoload, report.source.kind
      assert_equal :other_loader, report.source.provider
      assert_same other_loader, report.source.loader
      assert report.awaiting_external?
      assert_equal [:shadowed, :shadowed], report.candidates.map(&:state)
    end
  ensure
    $executed = nil
    remove_const(:Entry) if Object.const_defined?(:Entry, false)
    delete_loaded_feature('ext/entry.rb')
  end

  test 'keeps candidates and folded paths for collapsed directories' do
    files = [
      ['entry.rb', '$executed << :entry_file; Entry = :entry'],
      ['entry/child.rb', '$executed << :child_file; Child = :child']
    ]

    with_files(files) do
      $executed = []

      loader.push_dir('.')
      loader.collapse('entry')
      loader.enable_reloading
      loader.setup

      snapshot = loader.diagnostics

      assert_empty $executed

      entry_report = snapshot['Entry']
      assert_equal :selected, entry_report.candidates.first.state
      assert_equal :self, entry_report.source.provider

      folded_report = snapshot['Object']
      folded = folded_report.candidates.find { |candidate| candidate.path == File.expand_path('entry') }
      assert folded.collapsed?
      assert_equal :collapsed, folded.state

      child_report = snapshot['Child']
      assert_equal :selected, child_report.candidates.first.state
      assert_equal File.expand_path('entry/child.rb'), child_report.source.path
    end
  ensure
    $executed = nil
    remove_const(:Entry) if Object.const_defined?(:Entry, false)
    remove_const(:Child) if Object.const_defined?(:Child, false)
  end
end
