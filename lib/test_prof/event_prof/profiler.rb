# frozen_string_literal: true

module TestProf
  module EventProf
    class Profiler # :nodoc:
      # Tracks event statistics for a single scope (a group or an example).
      class Stats
        attr_reader :time, :count

        def initialize
          @time = 0.0
          @count = 0
          @breakdown = Hash.new { |h, k| h[k] = {time: 0.0, count: 0} }
        end

        def track(time, label = nil)
          @time += time
          @count += 1

          return if label.nil?

          bucket = @breakdown[label]
          bucket[:time] += time
          bucket[:count] += 1
        end

        def breakdown?
          !@breakdown.empty?
        end

        def each_breakdown(&block)
          @breakdown.each(&block)
        end
      end

      # Represents an active (not yet finished) example group.
      class GroupFrame
        attr_reader :id, :stats, :own_stats, :children, :started_at
        attr_accessor :examples_count

        def initialize(id, top_count, rank_by)
          @id = id
          @stats = Stats.new
          @own_stats = Stats.new
          @children = Utils::SizedOrderedSet.new(top_count, sort_by: rank_by)
          @started_at = TestProf.now
          @examples_count = 0
          @active = true
        end

        def active?
          @active
        end

        def finish!
          @active = false
        end
      end

      # Represents an active example.
      class ExampleFrame
        attr_reader :id, :stats, :started_at

        def initialize(id)
          @id = id
          @stats = Stats.new
          @started_at = TestProf.now
        end
      end

      # Represents a profiling context handed off to another execution
      # context (e.g., a Fiber). Events triggered there are still attributed
      # to the groups and example captured at the handoff time.
      class Handoff
        attr_reader :frames, :example

        def initialize(frames, example)
          @frames = frames
          @example = example
        end

        # A handoff is valid only while the innermost group it was captured
        # from is still active.
        def valid?
          origin.active?
        end

        def origin
          frames.last
        end
      end

      attr_reader :event, :total_count, :total_time, :rank_by, :top_count, :per_example,
        :absolute_run_time

      alias_method :per_example?, :per_example

      def initialize(event:, instrumenter:, rank_by: :time, top_count: 5, per_example: false,
        hierarchical: false)
        @event = event
        @rank_by = rank_by
        @top_count = top_count
        @per_example = per_example
        @hierarchical = hierarchical

        instrumenter.subscribe(event) { |time, payload = nil| track(time, payload) }

        @groups = Utils::SizedOrderedSet.new(
          top_count, sort_by: rank_by
        )

        @examples = Utils::SizedOrderedSet.new(
          top_count, sort_by: rank_by
        )

        @group_stack = []

        if hierarchical?
          @handoffs = {}
          @stale_handoffs = {}
        end

        @total_count = 0
        @total_time = 0.0
        @absolute_run_time = 0.0
      end

      def hierarchical?
        @hierarchical == true
      end

      def track(time, payload = nil)
        label = payload[:label] if payload

        if hierarchical? && (handoff = @handoffs[Fiber.current])
          return track_handoff(handoff, time, label)
        end

        frame = @group_stack.last
        return if frame.nil?

        @total_time += time
        @total_count += 1

        @group_stack.each { |group| group.stats.track(time, label) }
        frame.own_stats.track(time, label)

        @current_example&.stats&.track(time, label)
      end

      # Captures the current profiling context (active groups and example) and
      # associates it with the specified execution context (defaults to the
      # current fiber), so events triggered there keep their original
      # attribution.
      #
      # Only takes effect in hierarchical mode.
      def handoff_context(context = Fiber.current)
        return unless hierarchical?
        return if @group_stack.empty?

        @handoffs[context] = Handoff.new(@group_stack.dup, @current_example)
      end

      def group_started(id)
        @group_stack << GroupFrame.new(id, top_count, rank_by)
      end

      def group_finished(id)
        frame = @group_stack.pop
        return if frame.nil?

        frame.finish!

        group_run_time = take_time(frame.started_at)
        @absolute_run_time += group_run_time if @group_stack.empty?

        data = {
          id: id,
          time: frame.stats.time,
          run_time: group_run_time,
          count: frame.stats.count,
          examples: frame.examples_count
        }

        if hierarchical?
          data[:own_time] = frame.own_stats.time
          data[:own_count] = frame.own_stats.count

          children = frame.children.to_a
          data[:groups] = children unless children.empty?
        end

        data[:breakdown] = snapshot_breakdown(frame.stats) if frame.stats.breakdown?

        store = (hierarchical? && !@group_stack.empty?) ? @group_stack.last.children : @groups
        store << data unless data[rank_by].zero?
      end

      def example_started(id)
        return unless per_example?
        @current_example = ExampleFrame.new(id)
      end

      def example_finished(id)
        @group_stack.each { |group| group.examples_count += 1 }
        return unless per_example?

        frame = @current_example
        @current_example = nil
        return if frame.nil?

        example_run_time = take_time(frame.started_at)
        data = {
          id: id,
          time: frame.stats.time,
          run_time: example_run_time,
          count: frame.stats.count
        }
        data[:breakdown] = snapshot_breakdown(frame.stats) if frame.stats.breakdown?

        @examples << data unless data[rank_by].zero?
      end

      def results
        {
          groups: @groups.to_a
        }.tap do |data|
          data[:examples] = @examples.to_a if per_example?

          if hierarchical? && !@stale_handoffs.empty?
            data[:stale_handoffs] = @stale_handoffs.values
          end
        end
      end

      def take_time(start_ts)
        TestProf.now - start_ts
      end

      private

      def track_handoff(handoff, time, label)
        return track_stale(handoff, time) unless handoff.valid?

        @total_time += time
        @total_count += 1

        handoff.frames.each { |frame| frame.stats.track(time, label) }
        handoff.origin.own_stats.track(time, label)

        handoff.example&.stats&.track(time, label)
      end

      def track_stale(handoff, time)
        origin = handoff.origin
        stale = (@stale_handoffs[origin] ||= {id: origin.id, time: 0.0, count: 0})
        stale[:time] += time
        stale[:count] += 1
      end

      def snapshot_breakdown(stats)
        stats
          .each_breakdown
          .map { |label, entry| {label: label, time: entry[:time], count: entry[:count]} }
          .sort { |a, b| b[rank_by] <=> a[rank_by] }
          .first(top_count)
          .reject { |row| row[rank_by].zero? }
      end
    end

    # Multiple profilers wrapper
    class ProfilersGroup
      attr_reader :profilers

      def initialize(event:, **options)
        events = event.split(",")
        @profilers = events.map do |ev|
          Profiler.new(event: ev, **options)
        end
      end

      def each(&block)
        if block
          @profilers.each(&block)
        else
          @profilers.each
        end
      end

      def events
        @profilers.map(&:event)
      end

      %i[group_started group_finished example_started example_finished handoff_context].each do |name|
        class_eval <<-CODE, __FILE__, __LINE__ + 1
          def #{name}(id)
            @profilers.each { |profiler| profiler.#{name}(id) }
          end
        CODE
      end
    end
  end
end
