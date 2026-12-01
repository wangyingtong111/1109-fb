require "digest"

module Noticed
  # Time-aware state protocol for the two independent entry points:
  # read (我已处理) and seen (我看到过).
  #
  # Each channel is an independent Last-Writer-Wins register keyed by the time
  # the action was collected (+observed_at+). Late submissions from a device
  # that was offline are therefore judged against the observations already
  # known to the server instead of blindly overwriting current state.
  #
  # Every submission is appended to Noticed::StateEvent, even when it loses, so
  # the history can always show both reception order and collection time and
  # explain why an action was adopted or merely retained as an expired record.
  module Stateful
    extend ActiveSupport::Concern

    included do
      has_many :state_events,
        -> { order(:sequence) },
        class_name: "Noticed::StateEvent",
        foreign_key: :notification_id,
        dependent: :delete_all
    end

    class_methods do
      # Submit the same action for every notification in the relation.
      #
      # Returns a Noticed::State::BatchResult with one Outcome per notification.
      # Previously decided items are never rewritten; retrying simply reports
      # which items remain valid.
      def submit_state_action(action, batch_id: nil)
        action = State::Action.build(action)
        outcomes = lock_for_state_update do
          all.map { |notification| notification.submit_state_action(action, batch_id) }
        end
        State::BatchResult.new(outcomes, batch_id: batch_id)
      end

      # Submit one action each for several notifications, optionally carrying a
      # shared batch id. Items are +{ notification_id => action }+ pairs.
      def submit_state_actions(items, batch_id: nil)
        outcomes = lock_for_state_update do
          items.flat_map do |notification_id, action|
            find(notification_id).submit_state_action(State::Action.build(action), batch_id)
          end
        end
        State::BatchResult.new(outcomes, batch_id: batch_id)
      end

      # Serializes concurrent writers so equal timestamps from different sources
      # always resolve the same way regardless of scheduling.
      def lock_for_state_update
        transaction do
          if connection.adapter_name =~ /postg/i
            connection.execute("SELECT pg_advisory_xact_lock(#{advisory_lock_key})")
          end
          yield
        end
      end

      def advisory_lock_key
        @advisory_lock_key ||= connection.quote(advisory_lock_number)
      end

      # Stable 64-bit key derived from the table name so each model locks its own space.
      def advisory_lock_number
        Digest::SHA256.digest(table_name).unpack1("q>")
      end
    end

    # Apply one read/seen action using the time-aware protocol.
    def submit_state_action(action = nil, batch_id = nil, **attributes)
      action =
        if action.is_a?(State::Action) || action.is_a?(Hash)
          State::Action.build(action)
        elsif action.nil?
          State::Action.new(attributes)
        else
          raise ArgumentError, "expected a Noticed::State::Action or attributes Hash"
        end
      raise ActiveModel::ValidationError, action unless action.valid?

      self.class.lock_for_state_update do
        reload
        handle_duplicate(action, batch_id) || apply_channel_action(action, batch_id)
      end
    end

    # Submit both entry points at once for this notification. A client may pass
    # a confirmed prior observation version per channel via +expected_version+.
    #
    # The two channels never block each other: the read action can apply while
    # the seen action is rejected, and each gets its own Outcome.
    def submit_state_actions(actions, batch_id: nil)
      Array(actions).map { |action| submit_state_action(action, batch_id) }
        .then { |outcomes| State::BatchResult.new(outcomes, batch_id: batch_id) }
    end

    # All actions ever received, in the order the server actually accepted them.
    def state_history
      state_events.reception_order
    end

    # The observation currently authoritative for a channel. Its +observed_at+
    # is the collection time; the notification timestamp stores +applied_at+.
    def governing_state_event(channel)
      state_events.governing.public_send(channel == "read" ? :read_channel : :seen_channel).first
    end

    # Compact audit trail used when explaining why each action was accepted or
    # expired. Pairs reception order with the original collection time.
    def state_event_timeline
      state_history.map do |event|
        {
          sequence: event.sequence,
          channel: event.channel,
          source: event.source,
          observed_at: event.observed_at,
          applied_at: event.applied_at,
          decision: event.decision,
          governed: event.governed,
          reason: event.reason
        }
      end
    end

    private

    def handle_duplicate(action, batch_id)
      existing =
        if action.idempotency_key.present?
          state_events.find_by(idempotency_key: action.idempotency_key)
        else
          state_events.find_by(
            channel: action.channel,
            source: action.source,
            observed_at: action.observed_at
          )
        end
      return unless existing

      build_outcome(existing,
        decision: "duplicate",
        applied: existing.governing?,
        state_changed: false,
        reason: I18n.t("noticed.state.duplicate",
          default: "The same observation was already received; replaying it creates no new event."))
    end

    def apply_channel_action(action, batch_id)
      governing = governing_event(action.channel)
      decision, reason = decide(action, governing)
      sequence = next_sequence
      applied_at = Time.current

      # A newer observation always wins. An equal-timestamp conflict is won by
      # the lexicographically smaller real source, regardless of arrival order.
      wins = wins?(action, governing, decision)
      # Versions only advance when the state actually changes, so a rejected
      # observation never consumes the client's expected version slot.
      version = wins ? next_version(action.channel) : public_send(:"#{action.channel}_version")

      if wins
        state_events.where(channel: action.channel).update_all(governed: false)
      end

      event = state_events.create!(
        channel: action.channel,
        active: action.active,
        observed_at: action.observed_at,
        applied_at: applied_at,
        sequence: sequence,
        source: action.source,
        idempotency_key: action.idempotency_key.presence,
        batch_id: batch_id,
        expected_version: action.expected_version,
        decision: decision,
        reason: reason,
        governed: wins
      )

      # If this conflict winner displaced an event that was previously governing
      # (the other source arrived first), that earlier row is no longer governing.
      state_changed = wins ? update_current_state(action, version, applied_at) : false

      build_outcome(event,
        decision: decision,
        applied: wins,
        state_changed: state_changed,
        reason: reason,
        version: version)
    end

    # LWW decision for a single channel. Returns [decision, reason].
    def decide(action, governing)
      if stale_expected_version?(action)
        ["version_conflict",
          I18n.t("noticed.state.version_conflict",
            default: "Based on an older observation version; the channel has since changed.")]
      elsif governing.nil?
        ["applied", I18n.t("noticed.state.first", default: "First observation for this channel.")]
      elsif newer?(action, governing)
        ["applied",
          I18n.t("noticed.state.newer",
            default: "Collected later than the governing observation, so it takes effect.")]
      elsif older?(action, governing)
        ["stale",
          I18n.t("noticed.state.stale",
            default: "Collected before the governing observation; retained as history without changing state.")]
      else
        ["conflict", tie_reason(action, governing)]
      end
    end

    def wins?(action, governing, decision)
      return true if decision == "applied"
      return false unless decision == "conflict"

      # Same timestamp: the smaller source id always wins, even if it arrives later.
      action.source < governing.source
    end

    # Equal observed_at: the real source decides deterministically. A clearing
    # action and a marking action at the same instant from different sources
    # cannot randomly win. The lexicographically smaller source id wins.
    def tie_reason(action, governing)
      if action.source == governing.source
        I18n.t("noticed.state.same_source_tie",
          default: "Same source and timestamp already recorded; retained without changing state.")
      elsif action.source < governing.source
        I18n.t("noticed.state.conflict_won",
          default: "Same timestamp from another source; this source has deterministic priority.")
      else
        I18n.t("noticed.state.conflict_lost",
          default: "Same timestamp from another source; the previously received source has priority.")
      end
    end

    def stale_expected_version?(action)
      return false if action.expected_version.nil?

      action.expected_version != public_send(:"#{action.channel}_version")
    end

    def newer?(action, governing)
      action.observed_at > governing.observed_at
    end

    def older?(action, governing)
      action.observed_at < governing.observed_at
    end

    def governing_event(channel)
      state_events.where(channel: channel, governed: true).order(observed_at: :desc, sequence: :desc).first
    end

    def update_current_state(action, version, applied_at)
      timestamp = action.active ? applied_at : nil
      before = public_send(:"#{action.channel}_at")
      update!(
        :"#{action.channel}_at" => timestamp,
        :"#{action.channel}_version" => version,
        :updated_at => applied_at
      )
      before != timestamp
    end

    def next_version(channel)
      public_send(:"#{channel}_version") + 1
    end

    def next_sequence
      (state_events.maximum(:sequence) || 0) + 1
    end

    def build_outcome(event, attributes)
      State::Outcome.new(attributes.merge(
        notification_id: id,
        channel: event.channel,
        observed_at: event.observed_at,
        applied_at: event.applied_at,
        sequence: event.sequence,
        idempotency_key: event.idempotency_key,
        event: event
      ))
    end
  end
end
