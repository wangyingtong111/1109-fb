# typed: strict
# frozen_string_literal: true

require "parallel"
require "packwerk/check_progress"

module Packwerk
  class ParseRun
    #: type process_file_proc = ^(String path) -> Array[Offense]

    #: (
    #|   relative_file_set: FilesForProcessing::relative_file_set,
    #|   parallel: bool,
    #|   ?progress: CheckProgress::Ledger?
    #| ) -> void
    def initialize(relative_file_set:, parallel:, progress: nil)
      @relative_file_set = relative_file_set
      @parallel = parallel
      @progress = progress #: CheckProgress::Ledger?
    end

    #: (RunContext run_context, ?on_interrupt: (^-> void)?) ?{ (Array[Packwerk::Offense] offenses) -> void } -> Array[Offense]
    def find_offenses(run_context, on_interrupt: nil, &block)
      process_file_proc = process_file_proc(run_context, &block)

      offenses = if @parallel
        Parallel.flat_map(@relative_file_set, &process_file_proc)
      else
        ledger = progress_ledger_for(run_context)
        serial_find_offenses(ledger, on_interrupt: on_interrupt, &process_file_proc)
      end

      offenses
    end

    private

    #: (RunContext run_context) -> CheckProgress::Ledger
    def progress_ledger_for(run_context)
      @progress || CheckProgress.ledger_for(run_context)
    end

    #: (RunContext run_context) ?{ (Array[Offense] offenses) -> void } -> process_file_proc
    def process_file_proc(run_context, &block)
      if block
        proc do |relative_file|
          run_context.process_file(relative_file: relative_file).tap(&block)
        end #: process_file_proc
      else
        proc do |relative_file|
          run_context.process_file(relative_file: relative_file)
        end #: process_file_proc
      end
    end

    #: (CheckProgress::Ledger ledger, ?on_interrupt: (^-> void)?) { (String) -> Array[Offense] } -> Array[Offense]
    def serial_find_offenses(ledger, on_interrupt: nil, &block)
      all_offenses = [] #: Array[Offense]
      current_file = nil #: String?
      begin
        @relative_file_set.each do |relative_file|
          current_file = relative_file
          offenses = process_file_with_progress(relative_file, ledger, &block)
          all_offenses.concat(offenses)
        end
      rescue Interrupt
        ledger.mark_incomplete(current_file) if current_file
        on_interrupt&.call
        all_offenses
      rescue StandardError => e
        ledger.mark_failed(current_file, error: e) if current_file
        raise
      end
      all_offenses
    end

    #: (String relative_file, CheckProgress::Ledger ledger) { (String) -> Array[Offense] } -> Array[Offense]
    def process_file_with_progress(relative_file, ledger, &process_file_proc)
      identity = ledger.identity_for(relative_file)

      if ledger.reusable?(relative_file, identity)
        return ledger.result_for(relative_file) || []
      end

      offenses = yield(relative_file)
      ledger.record_passed(relative_file, result: offenses, identity: identity)
      offenses
    end
  end

  private_constant :ParseRun
end
