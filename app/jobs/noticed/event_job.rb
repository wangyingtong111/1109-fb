module Noticed
  class EventJob < Noticed.parent_class.constantize
    def perform(event)
      # Enqueue bulk deliveries
      bulk_evaluator = Deliverable::DeliveryConditionEvaluator.new(event)
      event.bulk_delivery_methods.each_value do |deliver_by|
        plan = deliver_by.condition_plan
        result = plan.evaluate_enqueue(event, evaluator: bulk_evaluator)
        deliver_by.perform_later(event, condition_receipt: plan.snapshot_for(bulk_evaluator)) if result.allowed?
      end

      # Enqueue individual deliveries in batches so large recipient lists don't load into memory all at once
      event.notifications.find_in_batches do |notifications|
        ActiveJob.perform_all_later notifications.flat_map { |notification| delivery_jobs_for(event, notification) }
      end
    end

    private

    def delivery_jobs_for(event, notification)
      plans = event.delivery_methods.values.map do |deliver_by|
        [deliver_by, deliver_by.condition_plan]
      end
      evaluator = Deliverable::DeliveryConditionEvaluator.new(notification)
      results = plans.map do |deliver_by, plan|
        [deliver_by, plan, plan.evaluate_enqueue(notification, evaluator: evaluator)]
      end

      receipt_methods = {}
      jobs = results.filter_map do |deliver_by, plan, result|
        snapshot = plan.snapshot_for(evaluator)
        if plan.any?
          receipt_methods[deliver_by.name] = {
            allowed: result.allowed?,
            conditions: result.decisions.map(&:to_h) + plan.delivery_conditions.map(&:pending_decision_hash),
            snapshot: snapshot
          }
        end

        deliver_by.job(notification, condition_receipt: snapshot) if result.allowed?
      end

      DeliveryReceipt.record_prepare(notification, methods: receipt_methods) if receipt_methods.any?
      jobs
    end
  end
end
