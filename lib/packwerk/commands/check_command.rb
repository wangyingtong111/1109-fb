# typed: strict
# frozen_string_literal: true

module Packwerk
  module Commands
    class CheckCommand < BaseCommand
      include UsesParseRun

      description "run all checks"

      # @override
      #: -> bool
      def run
        return show_progress_status if parsed_options[:progress_status]

        if @files_for_processing.files.empty?
          out.puts(<<~MSG.squish)
            No files found or given.
            Specify files or check the include and exclude glob in the config file.
          MSG

          return true
        end

        ledger = check_progress_ledger

        all_offenses = [] #: Array[Offense]
        on_interrupt = -> { progress_formatter.interrupted } #: ^-> void

        progress_formatter.started_inspection(@files_for_processing.files) do
          all_offenses = parse_run.find_offenses(run_context, on_interrupt: on_interrupt) do |offenses|
            failed = offenses.any? { |offense| !offense_collection.listed?(offense) }
            progress_formatter.increment_progress(failed)
          end
        end
        offense_collection.add_offenses(all_offenses)

        unlisted_strict_mode_violations = offense_collection.unlisted_strict_mode_violations

        messages = [
          offenses_formatter.show_offenses(offense_collection.outstanding_offenses),
          offenses_formatter.show_stale_violations(offense_collection, @files_for_processing.files),
          offenses_formatter.show_strict_mode_violations(unlisted_strict_mode_violations),
        ]

        out.puts(messages.select(&:present?).join("\n") + "\n")

        print_unfinished_progress(ledger)

        offense_collection.outstanding_offenses.empty? &&
          !offense_collection.stale_violations?(@files_for_processing.files) &&
          unlisted_strict_mode_violations.empty?
      end

      private

      #: -> bool
      def show_progress_status
        ledger = if progress_store.exists?
          progress_store.load_ledger(config_digest: progress_config_digest)
        else
          Packwerk::CheckProgress::Ledger.new
        end

        files = @files_for_processing.files.to_a.sort
        out.puts("Check progress for #{files.size} file(s):")
        ledger.statuses_for(files).each do |path, status|
          label = status == Packwerk::CheckProgress::STATUS_PENDING ? "not executed" : status
          out.puts("  #{label.ljust(12)} #{path}")
        end

        counts = ledger.counts(files)
        out.puts
        out.puts(
          "passed=#{counts[Packwerk::CheckProgress::STATUS_PASSED]} " \
          "incomplete=#{counts[Packwerk::CheckProgress::STATUS_INCOMPLETE]} " \
          "failed=#{counts[Packwerk::CheckProgress::STATUS_FAILED]} " \
          "not_executed=#{counts[Packwerk::CheckProgress::STATUS_PENDING]}"
        )

        ledger.all_passed?(files)
      end

      #: -> CheckProgress::Ledger
      def check_progress_ledger
        @check_progress_ledger ||= if parsed_options[:resume] && progress_store.exists?
          progress_store.load_ledger(config_digest: progress_config_digest)
        else
          ledger = Packwerk::CheckProgress::Ledger.new(config_digest: progress_config_digest)
          ledger.attach_store(progress_store)
          progress_store.save(ledger)
          ledger
        end #: CheckProgress::Ledger
      end

      #: -> CheckProgress::Store
      def progress_store
        @progress_store ||= Packwerk::CheckProgress::Store.new(
          configuration.cache_directory.join(Packwerk::CheckProgress::STORE_FILE_NAME)
        ) #: CheckProgress::Store?
      end

      #: -> String
      def progress_config_digest
        @progress_config_digest ||= Packwerk::CheckProgress.config_fingerprint(configuration.root_path) #: String?
      end

      #: (CheckProgress::Ledger ledger) -> void
      def print_unfinished_progress(ledger)
        unfinished = @files_for_processing.files.reject do |path|
          ledger.status_for(path) == Packwerk::CheckProgress::STATUS_PASSED
        end
        return if unfinished.empty?

        out.puts
        out.puts("Check progress: #{unfinished.size} file(s) not confirmed as passed:")
        unfinished.sort.each do |path|
          status = ledger.status_for(path)
          label = status == Packwerk::CheckProgress::STATUS_PENDING ? "not executed" : status
          entry = ledger.entry_for(path)
          detail = entry&.error_message ? " (#{entry.error_class}: #{entry.error_message})" : ""
          out.puts("  #{label}: #{path}#{detail}")
        end
      end

      #: -> RunContext
      def run_context
        @run_context ||= RunContext.from_configuration(configuration) #: RunContext?
      end

      #: -> OffenseCollection
      def offense_collection
        @offense_collection ||= OffenseCollection.new(configuration.root_path) #: OffenseCollection?
      end
    end
  end
end
