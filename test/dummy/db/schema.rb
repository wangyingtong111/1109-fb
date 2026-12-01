# This file is auto-generated from the current state of the database. Instead
# of editing this file, please use the migrations feature of Active Record to
# incrementally modify your database, and then regenerate this schema definition.
#
# This file is the source Rails uses to define your schema when running `bin/rails
# db:schema:load`. When creating a new database, `bin/rails db:schema:load` tends to
# be faster and is potentially less error prone than running all of your
# migrations from scratch. Old migrations may fail to apply correctly if those
# migrations use external dependencies or application code.
#
# It's strongly recommended that you check this file into your version control system.

ActiveRecord::Schema.define(version: 2024_06_01_000000) do
  create_table "accounts", force: :cascade do |t|
    t.string "name"
    t.datetime "created_at", null: false
    t.datetime "updated_at", null: false
  end

  create_table "noticed_events", force: :cascade do |t|
    t.string "type"
    t.string "record_type"
    t.integer "record_id"
    if t.respond_to?(:jsonb)
      t.jsonb "params"
    else
      t.json "params"
    end
    t.integer "notifications_count"
    t.datetime "created_at", null: false
    t.datetime "updated_at", null: false
    t.index ["record_type", "record_id"], name: "index_noticed_events_on_record"
  end

  create_table "noticed_notifications", force: :cascade do |t|
    t.string "type"
    t.integer "event_id", null: false
    t.string "recipient_type", null: false
    t.integer "recipient_id", null: false
    t.datetime "read_at"
    t.datetime "seen_at"
    t.integer "read_version", default: 0, null: false
    t.integer "seen_version", default: 0, null: false
    t.datetime "created_at", null: false
    t.datetime "updated_at", null: false
    t.index ["event_id"], name: "index_noticed_notifications_on_event_id"
    t.index ["recipient_type", "recipient_id"], name: "index_noticed_notifications_on_recipient"
  end

  create_table "noticed_state_events", force: :cascade do |t|
    t.integer "notification_id", null: false
    t.string "channel", null: false
    t.boolean "active", null: false
    t.datetime "observed_at", null: false
    t.datetime "applied_at", null: false
    t.integer "sequence", null: false
    t.string "source", null: false
    t.string "idempotency_key"
    t.string "batch_id"
    t.integer "expected_version"
    t.string "decision", null: false
    t.boolean "governed", default: false, null: false
    t.string "reason"
    t.datetime "created_at", null: false
    t.datetime "updated_at", null: false
    t.index ["notification_id", "channel", "observed_at", "source"], name: "index_noticed_state_events_channel_ordering"
    t.index ["idempotency_key"], name: "index_noticed_state_events_on_idempotency_key", unique: true
    t.index ["notification_id", "sequence"], name: "index_noticed_state_events_reception_order", unique: true
    t.index ["notification_id"], name: "index_noticed_state_events_on_notification_id"
  end

  create_table "users", force: :cascade do |t|
    t.string "type"
    t.string "email"
    t.datetime "created_at", null: false
    t.datetime "updated_at", null: false
  end
end
