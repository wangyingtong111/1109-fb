# frozen_string_literal: true

module Grape
  module Exceptions
    # Raised when two `present ..., deep: true` calls fill in the same response
    # path with different values. Reporting the path keeps the answer from
    # depending on the order the two calls ran in.
    class ConflictingPresent < Base
      # The conflicting paths, each an Array of keys from the response root.
      attr_reader :paths

      def path
        paths.first
      end

      def initialize(paths)
        @paths = paths
        super(message: compose_message(:conflicting_present, paths: paths.map { |path| path.empty? ? '(root)' : path.join('.') }.join(', ')))
      end
    end
  end
end
