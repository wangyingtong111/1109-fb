module Noticed
  class EventJob < Noticed.parent_class.constantize
    def perform(event)
      event.refresh_recipient_plan if event.respond_to?(:refresh_recipient_plan)

      # Enqueue bulk deliveries
      event.bulk_delivery_methods.each_value do |deliver_by|
        deliver_by.perform_later(event) if deliver_by.perform?(event)
      end

      # Enqueue individual deliveries in batches so large recipient lists don't load into memory all at once
      scheduled = Set.new
      receipts = {}
      event.notifications.find_in_batches do |notifications|
        jobs = notifications.flat_map do |notification|
          channels = []
          delivery_jobs = delivery_jobs_for(event, notification, scheduled: scheduled, receipt: channels)
          if event.respond_to?(:record_delivery_receipts) && notification.respond_to?(:recipient_type)
            receipts[[notification.recipient_type, notification.recipient_id.to_s]] = channels
          end
          delivery_jobs
        end
        ActiveJob.perform_all_later jobs
      end
      event.record_delivery_receipts(receipts) if receipts.any? && event.respond_to?(:record_delivery_receipts)
    end

    private

    def delivery_jobs_for(event, notification, scheduled: nil, receipt: nil)
      channels = event.respond_to?(:delivery_channels_for) ? event.delivery_channels_for(notification) : nil

      event.delivery_methods.values.filter_map do |deliver_by|
        next unless channels.nil? || channels.any? { |channel| channel.to_s == deliver_by.name.to_s }
        next unless deliver_by.perform?(notification)

        if scheduled
          key = [notification.respond_to?(:id) ? notification.id : notification.object_id, deliver_by.name]
          next if scheduled.include?(key)

          scheduled << key
        end

        receipt << deliver_by.name if receipt
        deliver_by.job(notification)
      end
    end
  end
end
