# typed: true
# frozen_string_literal: true

require "minitest/autorun"
require "tmpdir"
require "fileutils"
require "set"
require "packwerk"
require "packwerk/parse_run"
require "packwerk/check_progress"

module Packwerk
  class ParseRunProgressTest < Minitest::Test
    def test_normal_one_shot_run_keeps_original_behavior
      calls = []
      run = stub_run(calls, interrupt: false)

      result = ParseRun.new(relative_file_set: %w[hit], parallel: false).find_offenses(run)

      assert_equal(["hit"], calls)
      assert_equal(["hit"], result)
    end

    def test_resume_reuses_completed_files_including_clean_ones
      calls = []
      run = stub_run(calls, interrupt: true)
      names = %w[clean hit last after]

      first = ParseRun.new(relative_file_set: names, parallel: false).find_offenses(run)
      assert_equal(["hit"], first)
      assert_equal(%w[clean hit last], calls)

      # The caller rebuilds the remaining set from the first result (the
      # offense-only shortcut); the ledger still knows clean/hit are confirmed.
      second = ParseRun.new(
        relative_file_set: names - first,
        parallel: false
      ).find_offenses(run)

      assert_equal(%w[last after], second)
      assert_equal(1, calls.count("clean"))
      assert_equal(1, calls.count("hit"))
      assert_equal(2, calls.count("last"))
      assert_equal(1, calls.count("after"))
      assert_equal(%w[hit last after], first + Array(second))

      ledger = CheckProgress.ledger_for(run)
      assert_equal(CheckProgress::STATUS_PASSED, ledger.status_for("clean"))
      assert_equal(CheckProgress::STATUS_PASSED, ledger.status_for("hit"))
      assert_equal(CheckProgress::STATUS_PASSED, ledger.status_for("last"))
      assert_equal(CheckProgress::STATUS_PASSED, ledger.status_for("after"))
    end

    def test_interrupted_file_is_marked_incomplete_not_passed
      calls = []
      run = stub_run(calls, interrupt: true)

      ParseRun.new(relative_file_set: %w[last], parallel: false).find_offenses(run)

      ledger = CheckProgress.ledger_for(run)
      assert_equal(CheckProgress::STATUS_INCOMPLETE, ledger.status_for("last"))
      assert_nil(ledger.result_for("last"))
    end

    def test_new_run_context_has_independent_progress
      first_calls = []
      first_run = stub_run(first_calls, interrupt: false)
      ParseRun.new(relative_file_set: %w[hit], parallel: false).find_offenses(first_run)

      second_calls = []
      second_run = stub_run(second_calls, interrupt: false)
      ParseRun.new(relative_file_set: %w[hit], parallel: false).find_offenses(second_run)

      assert_equal(1, first_calls.count("hit"))
      assert_equal(1, second_calls.count("hit"))
    end

    def test_changed_source_invalidates_only_that_files_entry
      Dir.mktmpdir do |dir|
        Dir.chdir(dir) do
          File.write("a.rb", "class A; end\n")
          File.write("b.rb", "class B; end\n")
          ledger = CheckProgress::Ledger.new(config_digest: "config-v1")

          identity_a = ledger.identity_for("a.rb")
          identity_b = ledger.identity_for("b.rb")
          ledger.record_passed("a.rb", result: [], identity: identity_a)
          ledger.record_passed("b.rb", result: ["b"], identity: identity_b)

          assert ledger.reusable?("a.rb", ledger.identity_for("a.rb"))
          assert ledger.reusable?("b.rb", ledger.identity_for("b.rb"))

          File.write("a.rb", "class A; changed; end\n")

          refute ledger.reusable?("a.rb", ledger.identity_for("a.rb"))
          assert ledger.reusable?("b.rb", ledger.identity_for("b.rb"))
        end
      end
    end

    def test_changed_configuration_invalidates_every_entry
      ledger = CheckProgress::Ledger.new(config_digest: "config-v1")
      identity = CheckProgress::Identity.new(source_digest: "src", config_digest: "config-v1")
      ledger.record_passed("a.rb", result: [], identity: identity)

      new_ledger = CheckProgress::Ledger.new(config_digest: "config-v2")
      new_identity = new_ledger.identity_for("a.rb").then do |current|
        CheckProgress::Identity.new(source_digest: current.source_digest, config_digest: "config-v2")
      end

      refute new_ledger.reusable?("a.rb", new_identity)
    end

    def test_store_round_trips_statuses_and_offense_results
      Dir.mktmpdir do |dir|
        path = File.join(dir, "check-progress.json")
        File.write(File.join(dir, "a.rb"), "class A; end\n")

        ledger = CheckProgress::Ledger.new(config_digest: "cfg").attach_store(
          CheckProgress::Store.new(path)
        )
        location = Node::Location.new(2, 3)
        offense = Offense.new(file: "a.rb", message: "boom", location: location)
        ledger.record_passed("a.rb", result: [offense], identity: ledger.identity_for("a.rb"))
        ledger.mark_incomplete("b.rb")

        reloaded = CheckProgress::Store.new(path).load_ledger(config_digest: "cfg")
        assert_equal(CheckProgress::STATUS_PASSED, reloaded.status_for("a.rb"))
        assert_equal(CheckProgress::STATUS_INCOMPLETE, reloaded.status_for("b.rb"))

        restored_offense = reloaded.result_for("a.rb").first
        assert_instance_of(Offense, restored_offense)
        assert_equal("a.rb", restored_offense.file)
        assert_equal("boom", restored_offense.message)
        assert_equal(2, restored_offense.location.line)
        assert_equal(3, restored_offense.location.column)
      end
    end

    def test_missing_entries_are_pending_and_counts_are_reported
      ledger = CheckProgress::Ledger.new
      ledger.record_passed("done.rb", result: [], identity: ledger.identity_for("done.rb"))
      ledger.mark_failed("broken.rb", error: RuntimeError.new("parse boom"))

      assert_equal(CheckProgress::STATUS_PENDING, ledger.status_for("missing.rb"))
      counts = ledger.counts(%w[done.rb broken.rb missing.rb])
      assert_equal(1, counts[CheckProgress::STATUS_PASSED])
      assert_equal(1, counts[CheckProgress::STATUS_FAILED])
      assert_equal(1, counts[CheckProgress::STATUS_PENDING])
      refute ledger.all_passed?(%w[done.rb broken.rb missing.rb])

      failed_entry = ledger.entry_for("broken.rb")
      assert_equal("RuntimeError", failed_entry.error_class)
      assert_equal("parse boom", failed_entry.error_message)
    end

    private

    def stub_run(calls, interrupt:)
      run = Object.new
      run.define_singleton_method(:process_file) do |relative_file:|
        calls << relative_file
        if interrupt && relative_file == "last" && calls.count("last") == 1
          raise Interrupt
        end
        relative_file == "clean" ? [] : [relative_file]
      end
      run
    end
  end
end
