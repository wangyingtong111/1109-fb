# frozen_string_literal: true

module ActiveRecord
  module Acts
    module List
      module Pagination
        # An immutable, point-in-time ordering of one queue.
        #
        # A version is created whenever the queue's ordering changes. Its
        # {SortVersionEntry} rows freeze the member sequence at that moment, so
        # pages handed out against this version stay stable even after later
        # shuffles move, add, or remove items.
        class SortVersion < ActiveRecord::Base
          self.table_name = "list_sort_versions"

          has_many :entries,
                   -> { order(:sequence) },
                   class_name: "ActiveRecord::Acts::List::Pagination::SortVersionEntry",
                   foreign_key: :list_sort_version_id,
                   dependent: :delete_all,
                   inverse_of: :sort_version
        end

        # One member of a {SortVersion}, stored in display order via +sequence+.
        #
        # +entry_id+ is the stable, position-free anchor used by cursors: it is
        # the primary key of this row and never changes when the underlying
        # business object is reordered in a later version.
        class SortVersionEntry < ActiveRecord::Base
          self.table_name = "list_sort_version_entries"

          belongs_to :sort_version,
                     class_name: "ActiveRecord::Acts::List::Pagination::SortVersion",
                     inverse_of: :entries
        end
      end
    end
  end
end
