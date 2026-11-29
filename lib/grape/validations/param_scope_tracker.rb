# frozen_string_literal: true

module Grape
  module Validations
    # Holds per-request mutable state that must not live on shared ParamsScope
    # or validator instances. The trackers are identity-keyed hashes so that
    # ParamsScope and validator objects can serve as keys without relying on
    # value equality.
    #
    # Lifecycle is managed by Endpoint#run_validators via +.track+.
    # Use +.current+ to access the instance for the running request.
    class ParamScopeTracker
      # Fiber-local key used to store the current tracker.
      # Fiber[] (Ruby 3.0+) is used instead of Thread.current[] so that
      # fiber-based servers (e.g. Falcon with async) isolate each request's
      # tracker within its own fiber rather than sharing state across all
      # fibers running on the same thread.
      FIBER_KEY = :grape_param_scope_tracker
      EMPTY_PARAMS = [].freeze

      def self.track
        previous = Fiber[FIBER_KEY]
        Fiber[FIBER_KEY] = new
        yield
      ensure
        Fiber[FIBER_KEY] = previous
      end

      def self.current
        Fiber[FIBER_KEY]
      end

      def store_index(scope, index)
        index_tracker.store(scope, index)
      end

      def index_for(scope)
        index_tracker[scope]
      end

      # Returns qualifying params for +scope+, or EMPTY_PARAMS if none were stored.
      # Note: an explicitly stored empty array and "never stored" are treated identically
      # by callers (both yield a blank result that falls through to the parent params).
      def qualifying_params(scope)
        qualifying_params_tracker.fetch(scope, EMPTY_PARAMS)
      end

      def store_qualifying_params(scope, params)
        qualifying_params_tracker.store(scope, params)
      end

      # The allow-list a validator's zero-arity values proc answered on its
      # first ask of this request, computing and storing it on that ask. Every
      # element of an Array scope then validates against one read of the
      # dictionary. A stored nil is a real answer (no list, no constraint),
      # hence the key? check rather than fetch-or-assign.
      def values_snapshot(validator)
        snapshots = values_snapshot_tracker
        return snapshots[validator] if snapshots.key?(validator)

        snapshots[validator] = yield
      end

      private

      def index_tracker
        @index_tracker ||= {}.compare_by_identity
      end

      def qualifying_params_tracker
        @qualifying_params_tracker ||= {}.compare_by_identity
      end

      def values_snapshot_tracker
        @values_snapshot_tracker ||= {}.compare_by_identity
      end
    end
  end
end
