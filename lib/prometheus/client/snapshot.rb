# encoding: UTF-8

module Prometheus
  module Client
    # A fixed view of the values read from one or more metrics.
    #
    # MetricSnapshots keep both the metric metadata and the values that were read
    # when the snapshot was taken. Formatting a snapshot must not read from the
    # live data stores again.
    class MetricSnapshot
      attr_reader :metric, :name, :type, :docstring, :labels, :preset_labels,
                  :values

      alias sample_state values
      alias state values

      def initialize(metric, values)
        @metric = metric
        @name = metric.name
        @type = metric.type
        @docstring = deep_freeze(deep_copy(metric.docstring))
        @labels = deep_copy(metric.labels).freeze
        @preset_labels = deep_copy(metric.preset_labels).freeze
        @values = deep_freeze(deep_copy(values))
        freeze
      end

      # Returns the value recorded in this snapshot for the given label set.
      def get(labels: {})
        label_set = labels.each_with_object({}) do |(key, value), memo|
          memo[key.to_sym] = value.to_s
        end

        return @values.fetch(label_set, 0.0) unless summary_or_histogram?

        deep_copy(@values.fetch(label_set, empty_value))
      end

      def all_values
        @values
      end

      def snapshot
        self
      end

      def ==(other)
        return true if other.equal?(@metric)
        return false unless other.is_a?(MetricSnapshot)

        name == other.name &&
          type == other.type &&
          docstring == other.docstring &&
          labels == other.labels &&
          preset_labels == other.preset_labels &&
          values == other.values
      end
      alias eql? ==

      def summary_or_histogram?
        @type == :summary || @type == :histogram
      end
      private :summary_or_histogram?

      private

      def empty_value
        if @type == :summary
          { "count" => 0.0, "sum" => 0.0 }
        else
          {}
        end
      end

      def deep_copy(value)
        case value
        when Hash
          value.each_with_object({}) do |(key, item), memo|
            memo[deep_copy(key)] = deep_copy(item)
          end
        when Array
          value.map { |item| deep_copy(item) }
        when String
          value.dup
        else
          value
        end
      end

      def deep_freeze(value)
        case value
        when Hash
          value.each do |key, item|
            deep_freeze(key)
            deep_freeze(item)
          end
        when Array
          value.each { |item| deep_freeze(item) }
        end

        value.freeze
      end
    end

    # An array of MetricSnapshots that can also be looked up by metric name.
    class MetricSnapshots < Array
      def [](index, *rest)
        if rest.empty? && (index.is_a?(Symbol) || index.is_a?(String))
          find { |metric| metric.name == index.to_sym }
        else
          super
        end
      end

      def fetch(index, *args, &block)
        if index.is_a?(Symbol) || index.is_a?(String)
          found = self[index]
          return found unless found.nil?
          return block.call(index) if block
          return args.first unless args.empty?

          raise IndexError, "metric not found: #{index}"
        end

        super
      end

      def keys
        map(&:name)
      end

      def values
        map(&:values)
      end

      def to_h
        each_with_object({}) do |metric, memo|
          memo[metric.name] = metric
        end
      end
    end

    # A fixed view of a registry, including the metric list and the values read
    # for this scrape.
    class Snapshot
      attr_reader :scrape_id, :metrics, :timestamp

      alias id scrape_id
      alias snapshot_id scrape_id
      alias metric_snapshots metrics

      def initialize(metrics:, scrape_id:, timestamp: Time.now)
        @scrape_id = scrape_id
        @metrics = MetricSnapshots.new(metrics).freeze
        @timestamp = timestamp.freeze
        freeze
      end

      # Snapshots are already fixed, so returning self makes them safe to pass
      # to formatters that also accept a Registry.
      def snapshot
        self
      end

      def metric_names
        @metrics.keys
      end

      def metric(name)
        @metrics[name]
      end

      def fetch(name, *args, &block)
        @metrics.fetch(name, *args, &block)
      end

      def [](name)
        metric(name)
      end

      def values
        @metrics.values
      end

      def values_by_name
        @metrics.each_with_object({}) do |metric, memo|
          memo[metric.name] = metric.values
        end
      end
      alias sampled_values values_by_name
      alias sample_state values_by_name
      alias state values_by_name

      def to_h
        {
          scrape_id: @scrape_id,
          timestamp: @timestamp,
          metrics: @metrics,
        }
      end

      def each(&block)
        @metrics.each(&block)
      end
      include Enumerable
    end
  end
end
