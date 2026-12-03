module Noticed
  class EventJob < Noticed.parent_class.constantize
    def perform(event, delivery_options = nil)
      delivery_options ||= {}

      # Enqueue bulk deliveries
      event.bulk_delivery_methods.each_value do |deliver_by|
        deliver_by.perform_later(event, delivery_options) if deliver_by.perform?(event)
      end

      # Enqueue individual deliveries in batches so large recipient lists don't load into memory all at once
      event.notifications.find_in_batches do |notifications|
        ActiveJob.perform_all_later notifications.flat_map { |notification| delivery_jobs_for(event, notification, delivery_options) }
      end
    end

    private

    def delivery_jobs_for(event, notification, delivery_options)
      event.delivery_methods.values.filter_map do |deliver_by|
        deliver_by.job(notification, delivery_options) if deliver_by.perform?(notification)
      end
    end
  end
end
