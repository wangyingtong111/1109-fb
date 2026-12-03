module Noticed
  class Notification < ApplicationRecord
    include Rails.application.routes.url_helpers
    include Readable
    include Translation

    belongs_to :event, counter_cache: true
    belongs_to :recipient, polymorphic: true

    scope :newest_first, -> { order(created_at: :desc) }

    delegate :params, :record, to: :event

    def recipient_sources
      event.recipient_sources_for(self)
    end
    alias_method :sources, :recipient_sources

    def delivery_channels
      event.scheduled_channels_for(self)
    end
    alias_method :channels, :delivery_channels

    def scheduled_channels
      event.scheduled_channels_for(self)
    end
  end
end

ActiveSupport.run_load_hooks :noticed_notification, Noticed::Notification
