# frozen_string_literal: true

module I18n
  # Walks a translation tree without evaluating deferred translations and
  # collects the interpolation variables of every string node together with
  # the path where that node is stored.
  #
  # Path segments are the original Hash keys and Array indices. Hash keys are
  # therefore not converted to strings, and Array positions stay Integers.
  class InterpolationScanner
    Node = Struct.new(:path, :keys, :value, :status, :cycle_to, keyword_init: true) do
      def checked?
        status == :checked
      end

      def unchecked?
        status == :unchecked
      end

      def cycle?
        status == :cycle
      end

      alias variables keys

      def to_h
        hash = { path: path.dup, keys: keys.dup, status: status }
        hash[:cycle_to] = cycle_to.dup if cycle?
        hash
      end
    end

    class Report
      attr_reader :nodes

      def initialize(nodes = [])
        @nodes = nodes.freeze
      end

      def checked
        nodes.select(&:checked?)
      end

      def unchecked
        nodes.select(&:unchecked?)
      end

      def unchecked_paths
        unchecked.map { |node| node.path.dup }
      end

      def cycles
        nodes.select(&:cycle?)
      end

      def cycle_paths
        cycles.map { |node| node.path.dup }
      end

      # Variables mapped to every path where they occur. A normal shared node
      # is reported once for each of its occurrences.
      def variables
        result = {}
        nodes.each do |node|
          next if node.cycle?

          node.keys.each do |key|
            (result[key] ||= []) << node.path.dup
          end
        end
        result
      end

      # Variable-bearing nodes as [path, keys] pairs.
      def paths
        nodes.each_with_object([]) do |node, result|
          next if node.cycle? || node.keys.empty?

          result << [node.path.dup, node.keys.dup]
        end
      end
      alias variable_paths paths

      # Every visited node as [path, keys] pairs, including literal text and
      # deferred (unchecked) nodes.
      def entries
        nodes.map { |node| [node.path.dup, node.keys.dup] }
      end

      def empty?
        nodes.empty?
      end

      def to_h
        {
          nodes: nodes.map(&:to_h),
          paths: paths,
          variables: variables,
          unchecked: unchecked_paths,
          cycles: cycles.map(&:to_h),
          cycle_paths: cycle_paths
        }
      end
    end

    class << self
      def scan(translation)
        new.scan(translation)
      end

      def keys_in(string)
        new.interpolation_keys(string)
      end
    end

    def initialize(interpolation_patterns = I18n.config.interpolation_patterns)
      @pattern = Regexp.union(interpolation_patterns)
      @nodes = []
    end

    def scan(translation)
      walk(translation, [], {}.compare_by_identity)
      Report.new(@nodes)
    end

    # Mirrors I18n.interpolate's token handling, but only records the names.
    # The escaped percent token never produces a variable.
    def interpolation_keys(string)
      keys = []
      string.gsub(@pattern) do |match|
        if match == '%%'
          match
        else
          match_data = Regexp.last_match
          keys << (match_data[1] || match_data[2] || match.tr('%{}', '')).to_s
          match
        end
      end
      keys
    end

    private

    def walk(value, path, ancestors)
      case value
      when ::String
        @nodes << Node.new(
          path: path.dup,
          keys: interpolation_keys(value),
          value: value,
          status: :checked,
          cycle_to: nil
        )
      when ::Proc
        @nodes << Node.new(
          path: path.dup,
          keys: [],
          value: value,
          status: :unchecked,
          cycle_to: nil
        )
      when ::Hash
        walk_container(value, path, ancestors) do
          value.each { |key, child| walk(child, path + [key], ancestors) }
        end
      when ::Array
        walk_container(value, path, ancestors) do
          value.each_with_index { |child, index| walk(child, path + [index], ancestors) }
        end
      end
    end

    def walk_container(value, path, ancestors)
      if ancestors.key?(value)
        @nodes << Node.new(
          path: path.dup,
          keys: [],
          value: value,
          status: :cycle,
          cycle_to: ancestors[value].dup
        )
        return
      end

      ancestors[value] = path.dup
      begin
        yield
      ensure
        ancestors.delete(value)
      end
    end
  end
end
