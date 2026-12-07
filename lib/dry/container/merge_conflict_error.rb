# frozen_string_literal: true

module Dry
  class Container
    # Raised when merging container entries would map two declarations onto the
    # same receiver key and the chosen conflict policy is `:raise`.
    #
    # Every conflict carries the original declarations and imported addresses
    # of both sides so the source plugins can be identified while debugging.
    #
    # @api public
    class MergeConflictError < Error
      # @return [Array<Hash>] the detailed conflicts
      attr_reader :conflicts

      # @param [Array<Hash>] conflicts
      def initialize(conflicts)
        @conflicts = conflicts
        super(build_message(conflicts))
      end

      private

      def build_message(conflicts)
        lines = [
          "Merge conflict detected while importing container services " \
          "(#{conflicts.size} conflicting key#{conflicts.size == 1 ? '' : 's'}):"
        ]

        conflicts.each_with_index do |conflict, index|
          lines << format_conflict(conflict, index + 1)
        end

        lines <<
          "Resolve with `merge(other, on_conflict: :keep)` to retain the " \
          "existing entries, `on_conflict: :overwrite` to replace them, or " \
          "pass a block `{ |key, existing, incoming| ... }`."

        lines.join("\n")
      end

      def format_conflict(conflict, index)
        [
          "  [#{index}] imported address #{conflict[:key].inspect}",
          "      existing: #{describe_side(conflict[:existing])}",
          "      incoming: #{describe_side(conflict[:incoming])}"
        ].join("\n")
      end

      def describe_side(side)
        return "unknown declaration" unless side

        parts = [
          "source=#{side[:source].inspect}",
          "declaration=#{side[:original_key].inspect}",
          "kind=#{side[:kind]}",
          "address=#{side[:address].inspect}"
        ]
        parts << "segments=#{side[:segments].inspect}" if side[:segments]
        parts.join(", ")
      end
    end
  end
end
