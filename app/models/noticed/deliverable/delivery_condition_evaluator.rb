module Noticed
  module Deliverable
    class DeliveryConditionEvaluator
      attr_reader :context

      def initialize(context)
        @context = context
        @cache = {}
        @decisions = {}
      end

      def evaluate(condition, cache: true)
        key = condition.cache_token(context)

        decision =
          if cache && @cache.key?(key)
            cached = @cache[key]
            condition.build_decision(cached[:value], aborted: cached[:aborted], cached: true)
          else
            condition.evaluate(context).tap do |evaluated|
              @cache[key] = {value: evaluated.value, aborted: evaluated.aborted} if cache
            end
          end

        @decisions[condition.slot] = decision
      end

      def decision_for(condition)
        @decisions[condition.slot]
      end
    end
  end
end
