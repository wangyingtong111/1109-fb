require "set"

module Noticed
  class Event < ApplicationRecord
    include Deliverable
    include NotificationMethods
    include Translation
    include Rails.application.routes.url_helpers

    belongs_to :record, polymorphic: true, optional: true
    has_many :notifications, dependent: :delete_all
    has_many :deliveries, dependent: :delete_all, class_name: "Noticed::Delivery"

    scope :newest_first, -> { order(created_at: :desc) }

    attribute :params, :json, default: {}

    serialize :params, coder: Coder

    # Replays one business channel for this event. Existing Noticed::Delivery
    # rows are reused, so a retry never creates a second stage for the same
    # event + channel (+ notification) combination.
    def retry_delivery(delivery_method_name, status: :enqueued)
      deliver_by = bulk_delivery_methods[delivery_method_name.to_sym] || delivery_methods[delivery_method_name.to_sym]
      raise ArgumentError, "Unknown delivery method `#{delivery_method_name}` for #{self.class.name}." unless deliver_by

      deliveries.where(delivery_method: delivery_method_name.to_s, status:).map do |delivery|
        delivery.reenqueue(deliver_by)
      end
    end

    # Provisions any missing business stages once, so reprocessing the same
    # event only fills the gaps instead of re-enqueueing every channel.
    def provision_deliveries!
      with_lock do
        existing = deliveries.pluck(:notification_id, :delivery_method).to_set
        attributes = missing_delivery_attributes(existing)
        deliveries.insert_all!(attributes, record_timestamps: true) if attributes.any?
      end
    end

    private

    def missing_delivery_attributes(existing)
      timestamp = Time.current
      attributes = []

      bulk_delivery_methods.each_value do |deliver_by|
        next unless deliver_by.perform?(self)
        next if existing.include?([nil, deliver_by.name.to_s])

        attributes << {
          event_id: id,
          notification_id: nil,
          delivery_method: deliver_by.name.to_s,
          bulk: true,
          status: Noticed::Delivery.statuses[:enqueued],
          created_at: timestamp,
          updated_at: timestamp
        }
      end

      notifications.find_in_batches do |batch|
        batch.each do |notification|
          delivery_methods.each_value do |deliver_by|
            next unless deliver_by.perform?(notification)
            next if existing.include?([notification.id, deliver_by.name.to_s])

            attributes << {
              event_id: id,
              notification_id: notification.id,
              delivery_method: deliver_by.name.to_s,
              bulk: false,
              status: Noticed::Delivery.statuses[:enqueued],
              created_at: timestamp,
              updated_at: timestamp
            }
          end
        end
      end

      attributes
    end
  end
end

ActiveSupport.run_load_hooks :noticed_event, Noticed::Event
