# frozen_string_literal: true

require "test_prof/ext/float_duration"
require "test_prof/memory_prof/printer/number_to_human"
require "test_prof/ext/string_truncate"

module TestProf
  module MemoryProf
    class Printer
      include Logging

      using StringTruncate

      def initialize(tracker)
        @tracker = tracker
      end

      def print
        messages = [
          "MemoryProf results\n\n",
          print_total,
          print_shared,
          print_block("groups", tracker.groups),
          print_block("examples", tracker.examples)
        ]

        log :info, messages.join
      end

      private

      attr_reader :tracker

      def print_block(name, items)
        return if items.empty?

        <<~GROUP
          Top #{tracker.top_count} #{name} (by #{mode}):

          #{print_items(items)}
        GROUP
      end

      def print_shared
        return unless tracker.respond_to?(:shared)

        shared = tracker.shared
        return if shared.empty?

        <<~SHARED
          Shared #{mode} (by overlapping examples):

          #{print_shared_items(shared)}
          #{print_samples}
        SHARED
      end

      def print_shared_items(items)
        items.map do |item|
          delta = "#{memory_delta(item)} (#{memory_percentage(item)}%)"
          observations = "#{observation_amount(item[:before])} -> #{observation_amount(item[:after])}"

          <<~ITEM
            #{example_names(item[:examples]).truncate(30)} – #{delta} (#{observations})
          ITEM
        end.join
      end

      def print_samples
        return unless tracker.respond_to?(:concurrent?) && tracker.concurrent?
        return unless tracker.respond_to?(:samples)

        samples = tracker.samples
        return if samples.empty?

        messages = samples.map do |sample|
          <<~SAMPLE
            #{observation_amount(sample[:memory])} – running: #{example_names(sample[:running_examples])}
          SAMPLE
        end

        <<~SAMPLES

          #{mode} samples:

          #{messages.join}
        SAMPLES
      end

      def print_items(items)
        messages =
          items.map do |item|
            <<~ITEM
              #{item[:name].truncate(30)} (#{item[:location]}) – +#{memory_amount(item)} (#{memory_percentage(item)}%)
            ITEM
          end

        messages.join
      end

      def memory_percentage(item)
        return 0 if tracker.total_memory.zero? || item[:memory].zero?

        (100.0 * item[:memory] / tracker.total_memory).round(2)
      end

      def memory_delta(item)
        sign = item[:memory].positive? ? "+" : ""
        "#{sign}#{memory_amount(item)}"
      end

      def example_names(items)
        names = items.map do |item|
          item.is_a?(Hash) ? item[:name] : item
        end

        names = names.compact.map(&:to_s)
        return "(none)" if names.empty?

        names.join(", ")
      end

      def number_to_human(value)
        NumberToHuman.convert(value)
      end

      def observation_amount(value)
        number_to_human(value)
      end
    end

    class AllocPrinter < Printer
      private

      def mode
        "allocations"
      end

      def print_total
        "Total allocations: #{tracker.total_memory}\n\n"
      end

      def memory_amount(item)
        item[:memory]
      end

      def observation_amount(value)
        value.to_s
      end
    end

    class RssPrinter < Printer
      private

      def mode
        "RSS"
      end

      def print_total
        "Final RSS: #{number_to_human(tracker.total_memory)}\n\n"
      end

      def memory_amount(item)
        number_to_human(item[:memory])
      end
    end

    class GCPrinter < Printer
      using StringTruncate
      using FloatDuration

      private

      def mode
        "GC time"
      end

      def print_total
        "Total GC time: #{(GC.total_time.to_f / 1_000_000_000).duration}\n\n"
      end

      def print_items(items)
        messages =
          items.map do |item|
            <<~ITEM
              #{item[:name].truncate(30)} (#{item[:location]}) – #{gc_time(item)}
            ITEM
          end

        messages.join
      end

      def gc_time(item)
        (item[:memory].to_f / 1_000_000_000).duration
      end

      def memory_amount(item)
        gc_time(item)
      end

      def observation_amount(value)
        (value.to_f / 1_000_000_000).duration
      end
    end
  end
end
