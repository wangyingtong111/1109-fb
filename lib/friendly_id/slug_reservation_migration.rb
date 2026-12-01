unless defined?(MIGRATION_CLASS)
  MIGRATION_CLASS =
    if ActiveRecord::VERSION::MAJOR >= 5
      ActiveRecord::Migration["#{ActiveRecord::VERSION::MAJOR}.#{ActiveRecord::VERSION::MINOR}"]
    else
      ActiveRecord::Migration
    end
end

class CreateFriendlyIdSlugReservations < MIGRATION_CLASS
  def change
    create_table :friendly_id_slug_reservations do |t|
      t.string :slug, null: false
      t.integer :sluggable_id, null: false
      t.string :sluggable_type, limit: 50
      t.string :scope
      t.datetime :created_at
    end
    add_index :friendly_id_slug_reservations, [:sluggable_type, :sluggable_id],
      name: "index_friendly_id_reservations_on_sluggable"
    add_index :friendly_id_slug_reservations, [:slug, :sluggable_type, :scope],
      length: {slug: 70, sluggable_type: 50, scope: 70},
      unique: true,
      name: "index_friendly_id_reservations_uniqueness"
  end
end
