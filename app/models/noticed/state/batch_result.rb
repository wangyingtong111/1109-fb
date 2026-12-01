module Noticed
  module State
    # Aggregates the per-notification outcomes of a batch submission.
    #
    # Each entry of +results+ corresponds, in order, to one requested item.
    # Read and seen actions inside the same item are reported separately, so a
    # batch where the read action applied but the seen action was revoked while
    # saving still reports each channel's own decision.
    class BatchResult
      include Enumerable

      attr_reader :results, :batch_id

      def initialize(results, batch_id: nil)
        @results = Array(results)
        @batch_id = batch_id
      end

      def each(&block)
        results.each(&block)
      end

      def applied
        results.select(&:applied?)
      end

      def rejected
        results.reject(&:applied?)
      end

      def changed
        results.select(&:state_changed?)
      end

      # Notification ids whose submission still represents the governing state.
      # Retrying a batch can use this to skip work that does not need redoing.
      def still_valid_ids
        applied.map(&:notification_id).uniq
      end

      def all_applied?
        results.all?(&:applied?)
      end

      def any_applied?
        results.any?(&:applied?)
      end

      def size
        results.size
      end

      def to_a
        results
      end
    end
  end
end
