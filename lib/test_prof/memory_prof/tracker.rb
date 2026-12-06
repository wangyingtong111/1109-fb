# frozen_string_literal: true

require "test_prof/memory_prof/tracker/linked_list"
require "test_prof/memory_prof/tracker/rss_tool"

module TestProf
  module MemoryProf
    # Tracker is responsible for tracking memory usage and determining
    # the top n examples and groups. There are two types of trackers:
    # AllocTracker and RssTracker.
    #
    # A tracker consists of four main parts:
    #  * list - a linked list that is being used to track memmory for individual groups/examples.
    #    list is an instance of LinkedList (for more info see tracker/linked_list.rb)
    #  * examples – the top n examples, an instance of Utils::SizedOrderedSet.
    #  * groups – the top n groups, an instance of Utils::SizedOrderedSet.
    #  * track - a method that fetches the amount of memory in use at a certain point.
    #
    # Besides nested examples and groups, a tracker can observe examples that run concurrently.
    # Every memory sample is stored in the `samples` collection together with the examples
    # running at that moment. Consecutive samples define intervals; intervals with a single
    # running example are exclusive, while intervals with several running examples are shared.
    # Shared intervals are never attributed to a single example.
    class Tracker
      attr_reader :top_count, :examples, :groups, :total_memory, :list,
        :samples, :intervals, :shared_intervals, :exclusive_intervals,
        :shared_memory, :observed_memory

      alias_method :observations, :samples
      alias_method :snapshots, :samples
      alias_method :windows, :intervals
      alias_method :segments, :intervals
      alias_method :overlaps, :shared_intervals
      alias_method :shared_windows, :shared_intervals
      alias_method :observed_increase, :observed_memory
      alias_method :total_increase, :observed_memory

      def initialize(top_count)
        raise "Your Ruby Engine or OS is not supported" unless supported?

        @top_count = top_count

        @examples = Utils::SizedOrderedSet.new(top_count, sort_by: :memory)
        @groups = Utils::SizedOrderedSet.new(top_count, sort_by: :memory)
        @samples = []
        @intervals = []
        @exclusive_intervals = []
        @shared_intervals = []
        @last_sample = nil
        @shared_memory = 0
        @observed_memory = 0
      end

      def start
        memory = track
        @list = LinkedList.new(memory)
        record_observation(memory, [], [], event: :start)
      end

      def finish
        memory = track
        record_observation(memory, active_example_ids, [], event: :finish)

        node = list.remove_node(:total, memory)
        @total_memory = node.total_memory
        @observed_memory = samples.last[:memory] - samples.first[:memory] unless samples.empty?
      end

      def example_started(id, example = id, **metadata)
        example = metadata unless metadata.empty?

        memory = track
        active_before = active_example_ids
        list.add_node(id, example, memory, kind: :example)
        active_after = active_example_ids

        record_observation(
          memory, active_before, active_after,
          event: :example_started, id: id, item: example
        )
      end

      def example_finished(id)
        memory = track
        active_before = active_example_ids
        active_after = active_before.reject { |active_id| active_id == id }
        node = list.find_node(id)

        record_observation(
          memory, active_before, active_after,
          event: :example_finished, id: id, item: node&.item
        )

        attributed_memory = intervals.empty? ? nil : exclusive_memory_for(id)
        node = list.remove_node(id, memory, attributed_memory: attributed_memory)
        return unless node

        examples << {**node.item, memory: node.attributed_memory || node.total_memory}
      end

      def group_started(id, group = id, **metadata)
        group = metadata unless metadata.empty?

        memory = track
        active_before = active_example_ids
        list.add_node(id, group, memory, kind: :group)
        active_after = active_example_ids

        record_observation(
          memory, active_before, active_after,
          event: :group_started, id: id, item: group
        )
      end

      def group_finished(id)
        memory = track
        active_before = active_example_ids
        active_after = active_before
        node = list.find_node(id)

        record_observation(
          memory, active_before, active_after,
          event: :group_finished, id: id, item: node&.item
        )

        node = list.remove_node(id, memory)
        return unless node

        groups << {**node.item, memory: node.total_memory}
      end

      def shared
        shared_intervals.group_by { |interval| interval[:active] }.map do |active, group|
          {
            active: active,
            active_examples: active,
            running: active,
            examples: group.last[:examples],
            memory: group.sum { |interval| interval[:memory] },
            delta: group.sum { |interval| interval[:memory] },
            before: group.first[:before],
            after: group.last[:after],
            memory_before: group.first[:before],
            memory_after: group.last[:after],
            shared: true,
            exclusive: false,
            kind: :shared,
            active_count: active.length,
            before_sample: group.first[:before_sample],
            after_sample: group.last[:after_sample],
            before_observation: group.first[:before_observation],
            after_observation: group.last[:after_observation],
            from: group.first[:from],
            to: group.last[:to],
            intervals: group
          }
        end
      end

      alias_method :shared_regions, :shared
      alias_method :shared_segments, :shared
      alias_method :memory_samples, :samples
      alias_method :rss_samples, :samples
      alias_method :exclusive_windows, :exclusive_intervals

      def shared_example_ids
        shared.map { |region| region[:active] }
      end

      def shared_memory_by_examples
        shared.each_with_object({}) do |region, result|
          result[region[:active]] = region[:memory]
        end
      end

      def unattributed_intervals
        intervals.select { |interval| interval[:active].empty? }
      end

      def unattributed_memory
        unattributed_intervals.sum { |interval| interval[:memory] }
      end

      def exclusive_memory
        exclusive_intervals.sum { |interval| interval[:memory] }
      end

      def concurrent?
        !shared_intervals.empty?
      end

      def active_examples
        active_example_ids
      end

      alias_method :running_examples, :active_examples
      alias_method :running_example_ids, :active_examples

      private

      def active_example_ids
        return [] unless list

        list.active_nodes.reject { |node| node.kind == :group }.map(&:id)
      end

      def exclusive_memory_for(id)
        exclusive_intervals.sum do |interval|
          (interval[:active].length == 1 && interval[:active].first == id) ? interval[:memory] : 0
        end
      end

      def record_observation(memory, active_before, active_after, event:, id: nil, item: nil)
        running = active_after

        observation = {
          memory: memory,
          active: running,
          ids: running,
          active_ids: running,
          active_examples: running,
          running: running,
          examples: items_for(running),
          running_examples: items_for(running),
          active_before: active_before,
          active_after: active_after,
          active_before_examples: items_for(active_before),
          active_after_examples: items_for(active_after),
          event: event,
          id: id,
          item: item
        }

        samples << observation
        close_interval(observation) if @last_sample
        @last_sample = observation
      end

      def close_interval(observation)
        delta = observation[:memory] - @last_sample[:memory]
        active = @last_sample[:active_after]
        return if active.empty? && delta.zero?

        interval = {
          memory: delta,
          delta: delta,
          active: active,
          active_examples: active,
          running: active,
          examples: @last_sample[:active_after_examples],
          before: @last_sample[:memory],
          after: observation[:memory],
          memory_before: @last_sample[:memory],
          memory_after: observation[:memory],
          before_memory: @last_sample[:memory],
          after_memory: observation[:memory],
          from: @last_sample[:memory],
          to: observation[:memory],
          before_sample: @last_sample,
          after_sample: observation,
          before_observation: @last_sample,
          after_observation: observation,
          sample_before: @last_sample,
          sample_after: observation,
          active_count: active.length,
          shared: active.length > 1,
          exclusive: active.length == 1,
          kind: interval_kind(active)
        }

        intervals << interval
        exclusive_intervals << interval if interval[:exclusive]
        return unless interval[:shared]

        shared_intervals << interval
        @shared_memory += delta
      end

      def interval_kind(active)
        if active.empty?
          :unattributed
        elsif active.length == 1
          :exclusive
        else
          :shared
        end
      end

      def items_for(ids)
        ids.map do |id|
          item = list&.find_node(id)&.item
          item || id
        end
      end
    end

    class AllocTracker < Tracker
      def track
        GC.stat[:total_allocated_objects]
      end

      def supported?
        RUBY_ENGINE != "jruby"
      end
    end

    class RssTracker < Tracker
      def initialize(top_count)
        @rss_tool = RssTool.tool

        super
      end

      def track
        @rss_tool.track
      end

      def supported?
        !!@rss_tool
      end
    end

    class GCTracker < Tracker
      def track
        ::GC.total_time
      end

      def supported?
        ::GC.respond_to?(:total_time)
      end
    end
  end
end
