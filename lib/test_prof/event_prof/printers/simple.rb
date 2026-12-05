# frozen_string_literal: true

require "test_prof/event_prof/printers/base"
require "test_prof/ext/float_duration"
require "test_prof/ext/string_truncate"

module TestProf
  module EventProf
    module Printers
      module Simple # :nodoc: all
        class << self
          using TestProf::FloatDuration
          using TestProf::StringTruncate

          include Base

          def dump(profilers)
            profilers.each { |profiler| dump_profiler(profiler) }
          end

          private

          def dump_profiler(profiler)
            result = profiler.results
            time_percentage = time_percentage(profiler.total_time, profiler.absolute_run_time)

            msgs = []

            msgs <<
              <<~MSG
                EventProf results for #{profiler.event}

                Total time: #{profiler.total_time.duration} of #{profiler.absolute_run_time.duration} (#{time_percentage}%)
                Total events: #{profiler.total_count}

                Top #{profiler.top_count} slowest suites (by #{profiler.rank_by}):

              MSG

            result[:groups].each do |group|
              msgs << format_group(group)
            end

            if result[:examples]
              msgs << "\nTop #{profiler.top_count} slowest tests (by #{profiler.rank_by}):\n\n"

              result[:examples].each do |example|
                description = describe_example(example[:id])
                location = locate(example[:id])
                time = example[:time]
                run_time = example[:run_time]
                time_percentage = time_percentage(time, run_time)

                msgs <<
                  <<~GROUP
                    #{description.truncate} (#{location}) – #{time.duration} (#{example[:count]}) of #{run_time.duration} (#{time_percentage}%)
                  GROUP

                msgs << format_breakdown(example[:breakdown]) if example[:breakdown]
              end
            end

            if result[:stale_handoffs]
              msgs << "\nStale handoffs (events from invalidated contexts):\n\n"

              result[:stale_handoffs].each do |stale|
                description = describe_group(stale[:id])
                location = locate(stale[:id])

                msgs <<
                  <<~STALE
                    #{description.truncate} (#{location}) – #{stale[:time].duration} (#{stale[:count]})
                  STALE
              end
            end

            log :info, msgs.join
          end

          def format_group(group, indent: "")
            description = describe_group(group[:id])
            location = locate(group[:id])
            time = group[:time]
            run_time = group[:run_time]
            time_percentage = time_percentage(time, run_time)

            line = +"#{indent}#{description.truncate} (#{location}) – #{time.duration} (#{group[:count]} / #{group[:examples]}) of #{run_time.duration} (#{time_percentage}%)"
            line << " (own: #{group[:own_time].duration} (#{group[:own_count]}))" if group[:own_time]
            line << "\n"

            msgs = [line]

            msgs << format_breakdown(group[:breakdown], indent: "#{indent}  ") if group[:breakdown]

            group[:groups]&.each do |subgroup|
              msgs << format_group(subgroup, indent: "#{indent}  ")
            end

            msgs.join
          end

          def format_breakdown(breakdown, indent: "  ")
            lines = breakdown.map do |row|
              "#{indent}#{row[:label]} → #{row[:time].duration} (#{row[:count]})"
            end
            "#{lines.join("\n")}\n"
          end
        end
      end
    end
  end
end
