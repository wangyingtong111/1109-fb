unless defined?(MIGRATION_CLASS)
  MIGRATION_CLASS =
    if ActiveRecord::VERSION::MAJOR >= 5
      ActiveRecord::Migration["#{ActiveRecord::VERSION::MAJOR}.#{ActiveRecord::VERSION::MINOR}"]
    else
      ActiveRecord::Migration
    end
end

class CreateFriendlyIdSlugProposals < MIGRATION_CLASS
  def change
    create_table :friendly_id_slug_proposals do |t|
      t.string :slug, null: false
      t.integer :sluggable_id, null: false
      t.string :sluggable_type, limit: 50
      t.string :scope
      t.integer :position, null: false, default: 0
      t.datetime :created_at
    end
    add_index :friendly_id_slug_proposals, [:sluggable_type, :sluggable_id],
      name: "index_friendly_id_proposals_on_sluggable"
    add_index :friendly_id_slug_proposals, [:slug, :sluggable_type],
      length: {slug: 140, sluggable_type: 50},
      name: "index_friendly_id_proposals_on_slug_and_type"
  end
end
