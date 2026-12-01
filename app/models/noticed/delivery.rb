module Noticed
  class Delivery < ApplicationRecord
    belongs_to :event, class_name: "Noticed::Event"
    belongs_to :notification, class_name: "Noticed::Notification", optional: true

    enum :status, enqueued: "enqueued", delivered: "delivered"

    scope :bulk, -> { where(bulk: true) }
    scope :individual, -> { where(bulk: false) }

    # Marks the stage as delivered. A no-op when there is no persisted stage,
    # which keeps the direct enqueue path working when callers build jobs
    # without provisioning a Noticed::Delivery first.
    def self.mark_delivered!(event_or_notification, delivery_method_name)
      event = event_or_notification.is_a?(Notification) ? event_or_notification.event : event_or_notification
      return unless event.respond_to?(:persisted?) && event.persisted?

      attributes = {event: event, delivery_method: delivery_method_name.to_s}
      attributes[:notification] = event_or_notification if event_or_notification.is_a?(Notification)

      event.with_lock do
        delivery = find_or_create_by!(attributes)
        delivery.update!(status: :delivered, delivered_at: Time.current) unless delivery.delivered?
      end
    end

    # Re-enqueues a previously provisioned stage without creating a duplicate
    # Noticed::Delivery record, so retries stay attached to the same stage.
    def reenqueue(deliver_by)
      job = bulk? ? deliver_by.job(event) : deliver_by.job(notification)
      job.enqueue
      update!(status: :enqueued, delivered_at: nil)
      job
    end
  end
end

ActiveSupport.run_load_hooks :noticed_delivery, Noticed::Delivery
