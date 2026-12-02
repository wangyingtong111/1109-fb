module Dentaku
  module AST
    class Node
      # reserved context key (double-underscore prefix, like
      # __evaluation_mode) that switches dependencies() into static mode:
      # guards are never evaluated and every branch is reported
      STATIC_MODE_KEY = "__static_dependencies".freeze
      STATIC_CONTEXT = { STATIC_MODE_KEY => true }.freeze

      # reserved context key used by the batch solver to observe the
      # conditional expressions that were actually evaluated, without
      # asking the AST to run a separate dependency pass
      ACTIVE_TRACKER_KEY = "__active_dependency_tracker".freeze

      def self.precedence
        0
      end

      def self.arity
        nil
      end

      def self.resolve_class(*)
        self
      end

      def dependencies(context = {})
        []
      end

      # whether this subtree may be evaluated during dependency resolution
      # without running volatile user code; a property of the parsed AST,
      # computed once and memoized
      def pure?
        return @pure if defined?(@pure)

        @pure = compute_pure?
      end

      def type
        nil
      end

      # Evaluate a guard through the active-path tracker when one is
      # present.  Outside the batch solver this is a plain yield, so
      # evaluation semantics do not change.
      def track_condition(context)
        tracker = context[ACTIVE_TRACKER_KEY]
        return yield unless tracker

        tracker.evaluating_condition(self) { yield }
      end

      def name
        self.class.name.to_s.split("::").last.upcase
      end

      private

      def static_mode?(context)
        context[STATIC_MODE_KEY] == true
      end

      def compute_pure?
        true
      end
    end
  end
end
