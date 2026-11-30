module Interactor
  module Parallel
    # Public: Raised when two or more parallel branches attempt to merge
    # different values into the same context key. The error captures enough
    # information to locate the offending branch group, the conflicting key,
    # and the branch that produced each value.
    class ConflictError < StandardError
      # Public: Gets the Interactor::Context whose merge was rejected. The
      # context retains its pre-branch-group field values because no output was
      # committed before the conflict was detected.
      attr_reader :context

      # Public: Gets the Array of conflict descriptors. Each descriptor is a
      # Hash with the following keys:
      #
      #   :key     - The Symbol context key whose values disagreed.
      #   :group   - The Interactor::Parallel branch group instance.
      #   :values  - An Array of [branch_name, value] pairs in branch order.
      #
      # Returns an Array of Hash conflict descriptors.
      attr_reader :conflicts

      # Internal: Initialize a ConflictError.
      #
      # conflicts - An Array of conflict descriptor Hashes as described above.
      # context   - The shared Interactor::Context left untouched by the merge.
      #
      # Returns nothing.
      def initialize(conflicts, context = nil)
        @conflicts = conflicts
        @context = context
        super(build_message)
      end

      private

      # Internal: Build a human-readable, locatable error message.
      #
      # Returns a String describing every conflicting key.
      def build_message
        details = conflicts.map do |conflict|
          values = conflict[:values].map { |name, value|
            "#{name.inspect}=#{value.inspect}"
          }.join(", ")
          "#{conflict[:key].inspect} (#{values})"
        end
        "Parallel branch merge conflict on: #{details.join('; ')}"
      end
    end
  end
end
