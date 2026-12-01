module Noticed
  class Notification < ApplicationRecord
    include Rails.application.routes.url_helpers
    include Readable
    include Translation

    belongs_to :event, counter_cache: true
    belongs_to :recipient, polymorphic: true
    has_many :deliveries, dependent: :delete_all, class_name: "Noticed::Delivery"

    scope :newest_first, -> { order(created_at: :desc) }

    delegate :params, :record, to: :event

    # Replays the channel(s) for this original notification record only,
    # keeping retries scoped to a single recipient's notification rather than
    # the whole business channel across the event.
    def retry_delivery(delivery_method_name = nil, status: :enqueued)
      scope = deliveries.where(status:)
      scope = scope.where(delivery_method: delivery_method_name.to_s) if delivery_method_name

      scope.map do |delivery|
        deliver_by = event.delivery_methods.fetch(delivery.delivery_method.to_sym)
        delivery.reenqueue(deliver_by)
      end
    end
  end
end

ActiveSupport.run_load_hooks :noticed_notification, Noticed::Notification
