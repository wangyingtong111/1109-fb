module Noticed
  # An immutable record of a single read/seen action received for a notification.
  #
  # Every submission through the time-aware protocol is appended here, including
  # actions that did not change the current state. The row captures both the time
  # the action was collected on the device (+observed_at+) and the time it was
  # actually resolved on the server (+applied_at+), so the full history always
  # explains why an action was adopted or merely seen as an expired record.
  class StateEvent < ApplicationRecord
    CHANNELS = %w[read seen].freeze
    DECISIONS = %w[applied stale conflict version_conflict duplicate].freeze

    belongs_to :notification, class_name: "Noticed::Notification"

    validates :channel, inclusion: {in: CHANNELS}
    validates :decision, inclusion: {in: DECISIONS}
    validates :observed_at, :applied_at, :sequence, :source, presence: true

    scope :read_channel, -> { where(channel: "read") }
    scope :seen_channel, -> { where(channel: "seen") }
    scope :reception_order, -> { order(:sequence) }
    scope :governing, -> { where(governed: true) }
    scope :decided, ->(decision) { where(decision: decision) }
    scope :collected_between, ->(start_time, end_time) { where(observed_at: start_time..end_time) }

    def read_channel?
      channel == "read"
    end

    def seen_channel?
      channel == "seen"
    end

    def applied?
      decision == "applied"
    end

    # The observation currently authoritative for the channel's state.
    def governing?
      governed?
    end
  end
end

ActiveSupport.run_load_hooks :noticed_state_event, Noticed::StateEvent
