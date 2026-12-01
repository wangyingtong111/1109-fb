module Noticed
  class EventJob < Noticed.parent_class.constantize
    def perform(event)
      # Pre-check every business stage once. Re-running the job only provisions
      # missing stages, leaving previously enqueued or delivered history intact.
      event.provision_deliveries!

      # Bulk deliveries: one job per bulk delivery method for the whole event.
      event.deliveries.bulk.enqueued.find_each do |delivery|
        deliver_by = event.bulk_delivery_methods.fetch(delivery.delivery_method.to_sym)
        deliver_by.job(event).enqueue
      end

      # Individual deliveries stay batched so large recipient lists aren't
      # loaded into memory all at once. Each job is still tied to its stage,
      # so dispatch order does not affect reconciliation.
      event.deliveries.individual.enqueued.includes(:notification).find_in_batches do |deliveries|
        jobs = deliveries.filter_map do |delivery|
          deliver_by = event.delivery_methods.fetch(delivery.delivery_method.to_sym)
          deliver_by.job(delivery.notification)
        end
        ActiveJob.perform_all_later(jobs) if jobs.any?
      end
    end
  end
end
