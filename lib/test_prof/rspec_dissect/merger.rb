# frozen_string_literal: true

require "set"

module TestProf
  module RSpecDissect
    # Aggregates per-shard slow group reports into a single report.
    #
    # A group is identified by its stable identity — the file location
    # (:loc). Groups sharing the same description (:desc) but defined in
    # different files are therefore never merged together.
    #
    # Every shard contributes at most once per group: delivering the same
    # shard again is a no-op and never doubles the recorded time.
    #
    # Reports carry a round identity, so reports produced by different runs
    # are never mixed together (a mismatching round raises RoundMismatch).
    class Merger
      class RoundMismatch < ArgumentError
      end

      NUMERIC_FIELDS = %i[
        total
        count
        total_setup
        total_lazy_let
        total_before_let
      ].freeze

      attr_reader :round, :groups

      def initialize(round: nil)
        @round = round
        # Stable group identity (loc) => aggregated group hash
        @groups = {}
        # Shard identifiers already accepted by this merger
        @shards = Set.new
        # Group identity => set of shards that contributed to it
        @group_shards = Hash.new { |h, k| h[k] = Set.new }
      end

      # Returns the identifiers of the shards whose reports have been
      # accepted so far.
      def shards
        @shards.to_a
      end

      # Merges a per-shard report.
      #
      # The report must be a hash carrying +:round+ and a list of +:groups+.
      # Returns true when the shard contributed new data and false when the
      # very same shard was delivered again (idempotent re-delivery).
      def add_report(report, shard:)
        shard = shard.to_s

        report_round = report[:round]
        @round ||= report_round

        if !report_round.nil? && !@round.nil? && report_round != @round
          raise RoundMismatch,
            "report from round #{report_round.inspect} cannot be merged " \
            "into round #{@round.inspect}"
        end

        return false if @shards.include?(shard)

        @shards << shard

        report[:groups].each do |group|
          merge_group(group, shard)
        end

        true
      end

      # Returns the shard identifiers from +expected_shards+ that have not
      # delivered a report yet. The caller can use this to tell a complete
      # report apart from an incomplete one without consulting another run.
      def missing_shards(expected_shards)
        expected = Array(expected_shards).map(&:to_s)
        expected.reject { |shard| @shards.include?(shard) }
      end

      def complete?(expected_shards)
        missing_shards(expected_shards).empty?
      end

      # Returns the merged groups sorted by the very same key used by the
      # single-run collector (setup time, descending).
      #
      # The optional +top_count+ only truncates the returned display list;
      # all accepted groups keep participating in the merge regardless.
      def results(top_count: nil)
        sorted = @groups.map do |identity, group|
          group.merge(shards: @group_shards[identity].to_a)
        end.sort_by { |group| -group[:total_setup] }
        return sorted if top_count.nil?

        sorted.take(top_count)
      end

      private

      def merge_group(group, shard)
        identity = group[:loc]

        if @groups.key?(identity)
          return unless @group_shards[identity].add?(shard)

          combine!(@groups[identity], group)
        else
          @groups[identity] = build_group(group)
          @group_shards[identity] << shard
        end
      end

      def build_group(group)
        merged = group.dup
        merged[:top_lets] = merge_lets([], group[:top_lets])
        merged
      end

      def combine!(merged, group)
        NUMERIC_FIELDS.each do |field|
          next if merged[field].nil? || group[field].nil?

          merged[field] += group[field]
        end

        merged[:top_lets] = merge_lets(merged[:top_lets], group[:top_lets])
        merged
      end

      def merge_lets(left, right)
        (left + Array(right))
          .group_by { |let_entry| let_entry[:name] }
          .values
          .map do |entries|
            entries.each_with_object(
              {name: entries.first[:name], duration: 0.0, size: 0}
            ) do |entry, acc|
              acc[:duration] += entry[:duration]
              acc[:size] += entry[:size]
            end
          end
          .sort_by { |let_entry| -let_entry[:duration] }
      end
    end
  end
end
