class CreateNoticedDeliveries < ActiveRecord::Migration[6.1]
  def change
    primary_key_type, foreign_key_type = primary_and_foreign_key_types

    create_table :noticed_deliveries, id: primary_key_type do |t|
      t.belongs_to :event, null: false, type: foreign_key_type
      t.belongs_to :notification, type: foreign_key_type
      t.string :delivery_method, null: false
      t.boolean :bulk, null: false, default: false
      t.string :status, null: false, default: "enqueued"
      t.datetime :delivered_at

      t.timestamps
    end

    add_index :noticed_deliveries, [:event_id, :notification_id, :delivery_method],
      unique: true,
      name: "index_noticed_deliveries_uniqueness"
  end

  private

  def primary_and_foreign_key_types
    config = Rails.configuration.generators
    setting = config.options[config.orm][:primary_key_type]
    primary_key_type = setting || :primary_key
    foreign_key_type = setting || :bigint
    [primary_key_type, foreign_key_type]
  end
end
