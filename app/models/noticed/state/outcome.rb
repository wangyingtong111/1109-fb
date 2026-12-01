module Noticed
  module State
    # The resolution of one Action against one notification.
    #
    # +decision+ mirrors Noticed::StateEvent#DECISIONS:
    # - +applied+          the action won and changed (or confirmed) the current state
    # - +stale+            the observation is older than the governing one and is kept only as history
    # - +conflict+         same timestamp as another source; the deterministic source rule decided
    # - +version_conflict+ +expected_version+ no longer matches the channel version
    # - +duplicate+        the idempotency key was already processed; no new event was created
    class Outcome
      include ActiveModel::Model
      include ActiveModel::Attributes

      attribute :notification_id, :integer
      attribute :channel, :string
      attribute :decision, :string
      attribute :applied, :boolean, default: false
      attribute :state_changed, :boolean, default: false
      attribute :reason, :string
      attribute :observed_at, :datetime
      attribute :applied_at, :datetime
      attribute :version, :integer
      attribute :sequence, :integer
      attribute :idempotency_key, :string
      attribute :event

      alias applied? applied
      alias state_changed? state_changed

      def rejected?
        !applied?
      end
    end
  end
end
