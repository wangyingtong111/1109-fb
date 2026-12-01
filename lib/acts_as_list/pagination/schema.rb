# frozen_string_literal: true

module ActiveRecord
  module Acts
    module List
      module Pagination
        # Creates the backing tables for immutable sort versions.
        #
        # Requiring a host migration (rather than auto-creating tables) keeps
        # the subsystem compatible with every database adapter supported by
        # Active Record and leaves schema ownership with the application.
        module Schema
          module_function

          def create_version_tables(connection = ActiveRecord::Base.connection)
            connection.create_table :list_sort_versions do |table|
              table.string :list_key, null: false
              table.string :scope_fingerprint, null: false
              table.string :filter_digest, null: false
              table.string :item_table, null: false
              table.string :content_hash, null: false
              table.timestamps null: false
            end

            connection.add_index :list_sort_versions,
                                 [:list_key, :filter_digest, :content_hash],
                                 unique: true,
                                 name: "index_list_sort_versions_on_lookup"

            connection.create_table :list_sort_version_entries do |table|
              table.references :list_sort_version, null: false, foreign_key: true
              table.string :item_table, null: false
              table.integer :item_id, null: false
              table.integer :sequence, null: false
              table.timestamps null: false
            end

            connection.add_index :list_sort_version_entries,
                                 [:list_sort_version_id, :sequence],
                                 unique: true,
                                 name: "index_list_sort_entries_on_version_sequence"
            connection.add_index :list_sort_version_entries,
                                 [:list_sort_version_id, :item_id],
                                 unique: true,
                                 name: "index_list_sort_entries_on_version_item"
          end
        end
      end
    end
  end
end
