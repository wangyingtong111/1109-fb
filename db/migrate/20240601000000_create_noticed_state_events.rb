class CreateNoticedStateEvents < ActiveRecord::Migration[7.1]
  def change
    add_column :noticed_notifications, :read_version, :integer, null: false, default: 0
    add_column :noticed_notifications, :seen_version, :integer, null: false, default: 0

    create_table :noticed_state_events do |t|
      t.references :notification, null: false, foreign_key: {to_table: :noticed_notifications}
      # Which entry point produced the action: "read" (我已处理) or "seen" (我看到过)
      t.string :channel, null: false
      # true marks the state, false clears it (explicit revoke / unread)
      t.boolean :active, null: false
      # Time the action was collected on the device
      t.datetime :observed_at, null: false
      # Time the action actually took effect on the server
      t.datetime :applied_at, null: false
      # Monotonic reception order, scoped to one notification
      t.integer :sequence, null: false
      # Deterministic identity of the real source (device / admin), used for ties
      t.string :source, null: false
      # Optional client supplied key. Replaying the same key never creates a new event
      t.string :idempotency_key
      # Optional grouping key for a batch submission
      t.string :batch_id
      # Observed version the client based the action on (optimistic concurrency)
      t.integer :expected_version
      # How the action was resolved: applied, stale, conflict, version_conflict, duplicate
      t.string :decision, null: false
      # True while this event is the observation currently governing the channel's state
      t.boolean :governed, null: false, default: false
      # Human/developer readable explanation of why the decision was made
      t.string :reason

      t.timestamps
    end

    add_index :noticed_state_events, [:notification_id, :sequence],
      unique: true, name: "index_noticed_state_events_reception_order"
    add_index :noticed_state_events, [:notification_id, :channel, :observed_at, :source],
      name: "index_noticed_state_events_channel_ordering"
    add_index :noticed_state_events, :idempotency_key, unique: true
  end
end
