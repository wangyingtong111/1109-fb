# -*- coding: utf-8 -*-
require "minitest/autorun"
require "execjs/module"
require "execjs/external_runtime"

if defined? Minitest::Test
  Test = Minitest::Test
elsif defined? MiniTest::Unit::TestCase
  Test = MiniTest::Unit::TestCase
end

class TestExternalRuntimeResult < Test
  FIXTURES = File.expand_path("../fixtures", __FILE__)

  def runtime_for(fixture)
    ExecJS::ExternalRuntime.new(
      name:        "Test Adapter",
      command:     ["node"],
      runner_path: File.join(FIXTURES, fixture),
      encoding:    "UTF-8"
    )
  end

  def test_result_entry_returns_actual_value_not_a_result_shaped_log
    runtime = runtime_for("debug_adapter_runner.js")
    result = runtime.exec_result("return 7")

    assert_instance_of ExecJS::Result, result
    assert_equal 7, result.value
  end

  def test_logs_keep_order_and_contents
    runtime = runtime_for("debug_adapter_runner.js")
    result = runtime.exec_result("return 7")

    assert_equal(
      ["first log line", "second log line", '["ok",9]'],
      result.logs
    )
  end

  def test_receipt_reports_real_process_status
    runtime = runtime_for("debug_adapter_runner.js")
    result = runtime.exec_result("return 7")

    assert result.success?
    assert_equal 0, result.exitstatus
    assert_instance_of Process::Status, result.status
  end

  def test_status_matches_process_that_keeps_working_after_the_result
    runtime = runtime_for("hanging_adapter_runner.js")
    started = Time.now
    result = runtime.exec_result("return 7")
    elapsed = Time.now - started

    assert_equal 7, result.value
    assert result.success?
    # The call only returns once the still-running process actually exits.
    assert elapsed >= 0.25
    assert_equal ["before result", "after result"], result.logs
  end

  def test_broken_result_raises_instead_of_falling_back_to_old_value
    good_runtime = runtime_for("debug_adapter_runner.js")
    good = good_runtime.exec_result("return 7")
    assert_equal 7, good.value

    broken_runtime = runtime_for("broken_adapter_runner.js")
    error = assert_raises(ExecJS::ResultError) do
      broken_runtime.exec_result("return 7")
    end

    assert_match(/disconnected|incomplete|result/i, error.message)
  end

  def test_logs_are_visible_from_the_same_reader_without_changing_normal_runner
    runtime = runtime_for("debug_adapter_runner.js")
    context = runtime.compile("")
    result = context.exec_result("return 7")

    assert_equal 7, result.value
    assert_includes result.logs, "first log line"
    assert_includes result.logs, '["ok",9]'
  end

  def test_legacy_single_line_stdout_is_still_the_return_value
    # A legacy adapter that ignores the result channel and prints one JSON
    # line on stdout keeps the historical value-only behavior.
    Dir.mktmpdir do |dir|
      runner = File.join(dir, "legacy_runner.js")
      File.write(runner, 'console.log(JSON.stringify(["ok", 42]));')

      runtime = ExecJS::ExternalRuntime.new(
        name:        "Legacy Adapter",
        command:     ["node"],
        runner_path: runner,
        encoding:    "UTF-8"
      )

      assert_equal 42, runtime.exec("return 42")
    end
  end

  def test_legacy_exec_remains_value_only
    runtime = runtime_for("debug_adapter_runner.js")

    # The side channel carries the value; the legacy entry still returns just
    # the value and never the receipt or the result-shaped log.
    assert_equal 7, runtime.exec("return 7")
  end

  def test_logs_after_multiple_results_are_all_visible
    Dir.mktmpdir do |dir|
      runner = File.join(dir, "multi_runner.js")
      File.write(runner, <<~JS)
        var fs = require("fs");
        console.log("log one");
        fs.writeFileSync(process.env.EXECJS_RESULT_PATH, JSON.stringify(["ok", 1]));
        console.log(JSON.stringify(["ok", 2]));
        console.log(JSON.stringify(["ok", 3]));
      JS

      runtime = ExecJS::ExternalRuntime.new(
        name:        "Multi Adapter",
        command:     ["node"],
        runner_path: runner,
        encoding:    "UTF-8"
      )

      result = runtime.exec_result("return 1")
      assert_equal 1, result.value
      assert_equal ["log one", '["ok",2]', '["ok",3]'], result.logs
    end
  end
end
