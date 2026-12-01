# frozen_string_literal: true

module ActiveRecord
  module Acts
    module List
      module Pagination
        # A single page read from a {SortVersion}.
        #
        # The object deliberately separates *which* ordering was read from
        # *what* it contains. +sort_version_id+ lets a client prove it kept
        # reading the same frozen ordering, while +switched_version+ tells a
        # client that asked for the current list that a newer ordering was
        # selected for it.
        class Page
          # Business objects on this page, in snapshot order.
          attr_reader :records

          # Sort version this page was actually read from.
          attr_reader :sort_version_id

          # +true+ when the request asked for the current list and the current
          # ordering differs from the cursor's ordering.
          attr_reader :switched_version

          # The sort version carried by the incoming cursor, if any. Reported
          # alongside +switched_version+ so the receipt names both the old and
          # the new ordering.
          attr_reader :previous_sort_version_id

          # Opaque token for the following page, or nil when this is the last
          # page. It never exposes an integer position.
          attr_reader :next_cursor

          def initialize(records:, sort_version_id:, switched_version:, previous_sort_version_id:, next_cursor:)
            @records = records
            @sort_version_id = sort_version_id
            @switched_version = switched_version
            @previous_sort_version_id = previous_sort_version_id
            @next_cursor = next_cursor
          end

          def switched_version?
            !!@switched_version
          end

          def last_page?
            @next_cursor.nil?
          end
        end
      end
    end
  end
end
