# encoding: UTF-8

require 'monitor'

module Prometheus
  module Client
    # Aggregates histogram observations produced by processes/versions whose
    # bucket layouts do not match.
    #
    # Every member must explicitly declare the finite upper bounds it actually
    # records with. There is no global default bucket layout: a boundary is only
    # reported for the whole rollout when every active member records it, so
    # exclusive boundaries never get presented as fleet-wide results.
    #
    # Member snapshots are taken from `Histogram#get`, which already returns
    # cumulative bucket counts, the "+Inf" total count and the real "sum".
    # Missing observations are never re-sampled, and a registered sum is kept
    # even when a member later migrates to a different layout.
    class HistogramAggregation
      class UnknownMemberError < StandardError; end

      Member = Struct.new(:id, :buckets, :bucket_labels, :version, :snapshot,
                          keyword_init: true)

      # +known_buckets+, when given, only lets +unrecognized_members+ point at
      # active versions whose layout is not part of the known rollout. It is
      # never used to guess a member's buckets.
      def initialize(known_buckets: nil)
        @known_buckets = known_buckets && normalize_buckets(known_buckets)
        @members = {}
        @monitor = Monitor.new
      end

      # Registers (or replaces the snapshot of) one process/version.
      #
      # +snapshot+ is the hash returned by +Histogram#get+ for one label set,
      # containing cumulative bucket counts, "+Inf" and "sum".
      def register(id:, buckets:, snapshot:, version: nil)
        numeric_buckets = normalize_buckets(buckets)
        bucket_labels = numeric_buckets.each_with_object({}) do |boundary, acc|
          acc[boundary] = boundary_label(boundary)
        end

        member = Member.new(
          id: id,
          buckets: numeric_buckets,
          bucket_labels: bucket_labels,
          version: version,
          snapshot: normalize_snapshot(snapshot)
        )

        @monitor.synchronize { @members[id.to_s] = member }
      end

      # Convenience constructor from Histogram instances sharing one label set.
      def self.from_histograms(sources, labels: {})
        aggregation = new
        sources.each_with_index do |source, index|
          aggregation.register(
            id: source.aggregation_member_id || "member-#{index}",
            buckets: source.buckets,
            version: source.aggregation_version,
            snapshot: source.get(labels: labels)
          )
        end
        aggregation
      end

      def remove(id)
        @monitor.synchronize do
          raise UnknownMemberError, "no histogram member registered as #{id.inspect}" unless @members.key?(id.to_s)

          @members.delete(id.to_s)
        end
      end

      def member_ids
        @monitor.synchronize { @members.keys }
      end

      # Finite upper bounds recorded by every active member, in ascending
      # order. These are the only boundaries the fleet-wide merge can report.
      def common_buckets
        @monitor.synchronize do
          return [] if @members.empty?

          @members.values.map(&:buckets).reduce(:&).sort
        end
      end

      # Finite upper bounds recorded by some, but not all, members. Each entry
      # keeps the members that own the boundary so it is not mistaken for a
      # fleet-wide result.
      def exclusive_buckets
        common = common_buckets

        @monitor.synchronize do
          each_recorded_boundary.reject { |boundary, _| common.include?(boundary) }
        end
      end

      # Fleet-wide cumulative view. The shape matches +Histogram#get+: string
      # bucket keys (cumulative), "+Inf" total count and "sum". Only common
      # boundaries are included; exclusive ones stay in +exclusive_buckets+ and
      # +member_view+.
      def get
        @monitor.synchronize do
          result = common_buckets.each_with_object({}) do |boundary, acc|
            acc[display_label(boundary)] =
              @members.values.sum { |member| snapshot_value(member, boundary) }
          end

          result["+Inf"] = @members.values.sum { |member| member.snapshot["+Inf"].to_f }
          result["sum"] = @members.values.sum { |member| member.snapshot["sum"].to_f }
          result
        end
      end

      # The original per-process buckets, exactly as each member reported them.
      def member_view(id = nil)
        @monitor.synchronize do
          if id.nil?
            @members.values.each_with_object({}) do |member, acc|
              acc[member.id] = member.snapshot.dup
            end
          else
            member = fetch_member(id)
            member.snapshot.dup
          end
        end
      end

      def member_schemas
        @monitor.synchronize do
          @members.values.each_with_object({}) do |member, acc|
            acc[member.id] = { buckets: member.buckets.dup, version: member.version }
          end
        end
      end

      # Which members back each boundary. Common entries cover every active
      # member; exclusive entries only cover their owning members. Watching a
      # boundary move from exclusive to common shows when the rollout makes it
      # comparable fleet-wide again.
      def rollout
        @monitor.synchronize do
          each_recorded_boundary.transform_values do |owners|
            { members: owners, common: owners.size == @members.size }
          end
        end
      end

      # Members whose declared layout is not part of the configured
      # +known_buckets+, with the active version they report. Without
      # +known_buckets+ every explicitly declared layout is accepted and this
      # list stays empty rather than guessing.
      def unrecognized_members
        return [] if @known_buckets.nil?

        @monitor.synchronize do
          @members.values.reject { |member| member.buckets == @known_buckets }
                         .map do |member|
                           {
                             id: member.id,
                             version: member.version,
                             buckets: member.buckets.dup
                           }
                         end
        end
      end

      # Prometheus text lines. Common buckets and the merged sum/count carry
      # the fleet-wide value; exclusive buckets stay on their owning member and
      # are explicitly attributed with +source_member+/+schema_version+.
      def to_text(metric_name, base_labels: {})
        lines = []
        bucket_name = "#{metric_name}_bucket"
        merged = get

        merged.each do |boundary, value|
          next if boundary == "sum"

          labels = base_labels.merge(le: boundary)
          lines << format_line(bucket_name, labels, value)
        end

        exclusive_buckets.each do |boundary, owners|
          owners.each do |member_id|
            member = @monitor.synchronize { @members.fetch(member_id) }
            labels = base_labels.merge(
              le: member.bucket_labels[boundary],
              source_member: member.id,
              schema_version: member.version.to_s
            )
            lines << format_line(bucket_name, labels, snapshot_value(member, boundary))
          end
        end

        lines << format_line("#{metric_name}_sum", base_labels, merged["sum"])
        lines << format_line("#{metric_name}_count", base_labels, merged["+Inf"])
        lines
      end

      private

      def fetch_member(id)
        @members.fetch(id.to_s) do
          raise UnknownMemberError, "no histogram member registered as #{id.inspect}"
        end
      end

      def each_recorded_boundary
        @members.values.each_with_object({}) do |member, acc|
          member.buckets.each do |boundary|
            (acc[boundary] ||= []) << member.id
          end
        end
      end

      def normalize_buckets(buckets)
        buckets.map { |boundary| boundary.to_f }
      end

      # Histogram#get keys buckets with the configured literal's +to_s+ (so an
      # integer 5 becomes "5" while 5.0 stays "5.0"). Render the same label.
      def boundary_label(boundary)
        boundary == boundary.to_i ? boundary.to_i.to_s : boundary.to_s
      end

      def display_label(boundary)
        owner = @members.values.find { |member| member.bucket_labels.key?(boundary) }
        owner ? owner.bucket_labels[boundary] : boundary.to_s
      end

      def normalize_snapshot(snapshot)
        snapshot.each_with_object({}) do |(boundary, value), acc|
          acc[boundary.to_s] = value.to_f
        end
      end

      # Snapshot keys come from each member's configured literal, so an integer
      # bucket ("5") and a float bucket ("5.0") spell the same boundary
      # differently. Look up by numeric identity, accepting either spelling.
      def snapshot_value(member, boundary)
        member.snapshot[member.bucket_labels[boundary]] ||
          member.snapshot[boundary.to_s] ||
          member.snapshot[boundary_label(boundary)] ||
          0.0
      end

      def format_line(name, labels, value)
        rendered = labels.reject { |_, label_value| label_value.nil? || label_value.to_s.empty? }
                         .map { |key, label_value| %(#{key}="#{escape(label_value)}") }
        label_part = rendered.empty? ? "" : "{#{rendered.join(',')}}"
        "#{name}#{label_part} #{value}"
      end

      def escape(value)
        value.to_s.gsub('\\', '\\\\').gsub("\n", '\\n').gsub('"', '\\"')
      end
    end
  end
end
