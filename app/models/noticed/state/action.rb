module Noticed
  module State
    # A single read (我已处理) or seen (我看到过) action submitted by a client.
    #
    # +observed_at+ is when the action happened on the device. It may be older
    # than the server clock when a device reconnects and submits late events.
    # +source+ identifies the real origin (device id, admin id) and is used to
    # break ties deterministically when two sources submit the same timestamp.
    class Action
      include ActiveModel::Model
      include ActiveModel::Attributes

      attribute :channel, :string
      attribute :active, :boolean, default: true
      attribute :observed_at, :datetime
      attribute :source, :string
      attribute :idempotency_key, :string
      attribute :expected_version, :integer

      validates :channel, inclusion: {in: StateEvent::CHANNELS}
      validates :observed_at, :source, presence: true

      def self.build(attributes)
        attributes.is_a?(Action) ? attributes : new(attributes)
      end

      def read?
        channel.to_s == "read"
      end

      def seen?
        channel.to_s == "seen"
      end
    end
  end
end
