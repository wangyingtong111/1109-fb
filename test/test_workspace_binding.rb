# -*- coding: utf-8 -*-
require "minitest/autorun"
require "tmpdir"
require "execjs/module"
require "execjs/external_runtime"
require "execjs/workspace"

class TestWorkspaceBinding < Minitest::Test
  COMMAND    = "workspace_runner"
  EXTENSIONS = [".CMD"]

  # A stub that records every invocation in calls.log and answers with the
  # ExecJS JSON envelope ["ok", <result>, null].
  def write_stub(directory, result)
    log = File.join(directory, "calls.log")
    stub = File.join(directory, "#{COMMAND}.CMD")
    File.write(stub, <<~BATCH)
      @echo off
      echo invoked>>"#{log.tr("/", "\\")}"
      echo ["ok","#{result}",null]
    BATCH
    stub
  end

  def write_runner(directory)
    runner = File.join(directory, "runner.js")
    File.write(runner, "// runner\n")
    runner
  end

  def new_runtime(runner)
    ExecJS::ExternalRuntime.new(
      name:        "Workspace Stub",
      command:     [COMMAND],
      runner_path: runner
    )
  end

  def workspace(directory, extensions: EXTENSIONS)
    ExecJS::Workspace.new(paths: [directory], extensions: extensions)
  end

  def invocation_count(directory)
    log = File.join(directory, "calls.log")
    File.exist?(log) ? File.read(log).scan(/invoked/).size : 0
  end

  def test_workspaces_are_isolated_and_rebind_is_not_allowed
    Dir.mktmpdir do |root|
      first  = File.join(root, "first")
      second = File.join(root, "second")
      Dir.mkdir(first)
      Dir.mkdir(second)

      write_stub(first, "first")
      write_stub(second, "second")
      runtime = new_runtime(write_runner(first))

      first_context  = runtime.compile("", workspace: workspace(first))
      second_context = runtime.compile("", workspace: workspace(second))

      assert_equal "first",  first_context.eval("1")
      assert_equal "second", second_context.eval("1")
      assert_equal "first",  first_context.eval("1")

      assert_equal File.join(first,  "#{COMMAND}.CMD"), first_context.binary
      assert_equal File.join(second, "#{COMMAND}.CMD"), second_context.binary
    end
  end

  def test_replaced_binding_is_rejected_but_identity_survives
    Dir.mktmpdir do |root|
      directory = File.join(root, "workspace")
      Dir.mkdir(directory)
      stub = write_stub(directory, "first")
      runtime = new_runtime(write_runner(directory))

      context = runtime.compile("", workspace: workspace(directory))
      assert_equal "first", context.eval("1")
      original_identity = context.binding_identity.dup

      # Replace the file in place, keeping the same path.
      write_stub(directory, "replaced")
      assert context.binding_stale?

      error = assert_raises(ExecJS::RuntimeBindingInvalid) { context.eval("1") }
      assert_match(/#{Regexp.escape(stub)}/, error.message)

      # The remembered identity is still queryable and no re-resolution happens.
      assert_equal original_identity, context.binding_identity
      assert_equal 2, invocation_count(directory)

      # A fresh context binds the replacement at the same path.
      replacement = runtime.compile("", workspace: workspace(directory))
      assert_equal "replaced", replacement.eval("1")
      refute_equal context.binding_identity, replacement.binding_identity
    end
  end

  def test_vanished_binding_does_not_fall_back_to_another_program
    Dir.mktmpdir do |root|
      directory = File.join(root, "workspace")
      Dir.mkdir(directory)
      stub = write_stub(directory, "first")
      runtime = new_runtime(write_runner(directory))

      context = runtime.compile("", workspace: workspace(directory))
      assert_equal "first", context.eval("1")

      File.unlink(stub)
      assert context.binding_stale?
      assert_raises(ExecJS::RuntimeBindingInvalid) { context.eval("1") }
      assert_raises(ExecJS::RuntimeBindingInvalid) { context.exec("return 1") }

      # No further invocation happened after the binding became invalid.
      assert_equal 2, invocation_count(directory)
      assert_equal stub, context.binding_identity[:path]
    end
  end

  def test_second_context_keeps_working_after_first_is_invalidated
    Dir.mktmpdir do |root|
      first  = File.join(root, "first")
      second = File.join(root, "second")
      Dir.mkdir(first)
      Dir.mkdir(second)

      write_stub(first, "first")
      write_stub(second, "second")
      runtime = new_runtime(write_runner(first))

      first_context  = runtime.compile("", workspace: workspace(first))
      second_context = runtime.compile("", workspace: workspace(second))

      write_stub(first, "replaced")
      assert_raises(ExecJS::RuntimeBindingInvalid) { first_context.eval("1") }
      assert_equal "second", second_context.eval("1")
      assert first_context.binding_stale?
      refute second_context.binding_stale?
    end
  end

  def test_failed_discovery_is_not_memoized
    Dir.mktmpdir do |root|
      directory = File.join(root, "workspace")
      Dir.mkdir(directory)
      runtime = new_runtime(write_runner(directory))
      settings = workspace(directory)

      error = assert_raises(ExecJS::RuntimeUnavailable) do
        runtime.compile("", workspace: settings)
      end
      assert_match(/searched in order/, error.message)

      write_stub(directory, "later")
      context = runtime.compile("", workspace: settings)
      assert_equal "later", context.eval("1")
    end
  end

  def test_local_paths_take_priority_and_extensions_are_honored
    Dir.mktmpdir do |root|
      local = File.join(root, "local")
      Dir.mkdir(local)
      write_stub(local, "local")
      runtime = new_runtime(write_runner(local))

      settings = workspace(local)
      context = runtime.compile("", workspace: settings)

      assert_equal File.join(local, "#{COMMAND}.CMD"), context.binary
      assert_equal File.join(local, COMMAND), context.candidate_order.first
      assert_includes context.candidate_order, File.join(local, "#{COMMAND}.CMD")

      local_candidates, path_candidates = context.candidate_order.partition do |candidate|
        candidate.start_with?(File.expand_path(local))
      end
      refute_empty path_candidates
      assert_equal local_candidates, context.candidate_order.first(local_candidates.length)
      assert_includes local_candidates, context.binary
    end
  end

  def test_process_environment_is_untouched
    Dir.mktmpdir do |root|
      directory = File.join(root, "workspace")
      Dir.mkdir(directory)
      write_stub(directory, "first")
      runtime = new_runtime(write_runner(directory))

      original_path    = ENV["PATH"].dup
      original_pathext = ENV["PATHEXT"].dup

      context = runtime.compile("", workspace: workspace(directory))
      context.eval("1")

      assert_equal original_path, ENV["PATH"]
      assert_equal original_pathext, ENV["PATHEXT"]
    end
  end

  def test_workspace_accepts_hash_settings
    Dir.mktmpdir do |root|
      directory = File.join(root, "workspace")
      Dir.mkdir(directory)
      write_stub(directory, "first")
      runtime = new_runtime(write_runner(directory))

      context = runtime.compile("", workspace: { paths: [directory], extensions: ["cmd"] })
      assert_equal "first", context.eval("1")
      assert_equal [".cmd"], context.instance_variable_get(:@workspace).extensions
    end
  end

  def test_without_workspace_the_legacy_lookup_is_used
    runtime = ExecJS::ExternalRuntime.new(command: "nonexistent")
    refute runtime.available?
    assert_raises(ExecJS::RuntimeUnavailable) { runtime.compile("") }
  end
end
