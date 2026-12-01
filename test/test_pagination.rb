# frozen_string_literal: true

# Standalone test for the versioned pagination subsystem.
#
# It deliberately does not rely on test/helper.rb so it can run with only
# Active Record + SQLite available, mirroring the minimal gem environment.
$LOAD_PATH.unshift File.expand_path("../lib", __dir__)

require "minitest/autorun"
require "active_record"
require "acts_as_list"

module ActiveRecord
  module Acts
    module List
      module Pagination
        class PaginationTestCase < Minitest::Test
          def setup
            ActiveRecord::Base.establish_connection(
              adapter: "sqlite3",
              database: "file::memory:?cache=shared"
            )
            ActiveRecord::Base.connection.drop_table(:list_sort_version_entries, if_exists: true)
            ActiveRecord::Base.connection.drop_table(:list_sort_versions, if_exists: true)
            ActiveRecord::Base.connection.drop_table(:queued_items, if_exists: true)
            ActiveRecord::Base.connection.drop_table(:other_queue_items, if_exists: true)

            ActiveRecord::Schema.verbose = false
            ActiveRecord::Acts::List::Pagination::Schema.create_version_tables
            ActiveRecord::Schema.define do
              create_table :queued_items do |table|
                table.string :name
                table.integer :position
                table.boolean :active, default: true
                table.integer :queue_id
              end

              create_table :other_queue_items do |table|
                table.string :name
                table.integer :position
                table.integer :queue_id
              end
            end
          end

          def teardown
            ActiveRecord::Base.connection.drop_table(:list_sort_version_entries, if_exists: true)
            ActiveRecord::Base.connection.drop_table(:list_sort_versions, if_exists: true)
            ActiveRecord::Base.connection.drop_table(:queued_items, if_exists: true)
            ActiveRecord::Base.connection.drop_table(:other_queue_items, if_exists: true)
          end

          # Build A, B, C, D in that order inside the given queue.
          def seed(names = %w[A B C D], queue_id: nil)
            names.each { |name| QueuedItem.create!(name: name, queue_id: queue_id) }
          end

          def move_to_top(name)
            QueuedItem.find_by(name: name).move_to_top
          end

          # Continue a version until exhausted and collect every record name.
          def drain_version(first_page, per_page:)
            names = first_page.records.map(&:name)
            token = first_page.next_cursor
            while token
              page = QueuedItem.paginate_list_version(cursor_token: token, per_page: per_page)
              names.concat(page.records.map(&:name))
              token = page.next_cursor
            end
            names
          end
        end

        # The headline scenario: page A,B; move D to top; continuing the old
        # version still yields C,D with every item returned exactly once.
        class ContinueOldVersionTest < PaginationTestCase
          def test_continues_original_ordering_after_a_reorder
            seed

            first = QueuedItem.paginate_list_version(per_page: 2)
            assert_equal %w[A B], first.records.map(&:name)
            refute first.switched_version?

            QueuedItem.transaction do
              move_to_top("D")
              QueuedItem.publish_list_version!
            end
            assert_equal %w[D A B C], QueuedItem.order(:position).pluck(:name)

            second = QueuedItem.paginate_list_version(cursor_token: first.next_cursor, per_page: 2)
            assert_equal first.sort_version_id, second.sort_version_id
            assert_equal %w[C D], second.records.map(&:name)
            assert second.last_page?

            all_names = drain_version(first, per_page: 2)
            assert_equal %w[A B C D], all_names
            assert_equal all_names.uniq, all_names
          end
        end

        # Refreshing must declare that a newer sort version was selected.
        class SwitchToCurrentTest < PaginationTestCase
          def test_current_read_switches_version_and_restarts_at_top
            seed
            first = QueuedItem.paginate_list_version(per_page: 2)

            QueuedItem.transaction do
              move_to_top("D")
              QueuedItem.publish_list_version!
            end

            refreshed = QueuedItem.paginate_list_current(cursor_token: first.next_cursor, per_page: 2)
            assert refreshed.switched_version?
            assert_equal first.sort_version_id, refreshed.previous_sort_version_id
            refute_equal refreshed.previous_sort_version_id, refreshed.sort_version_id
            assert_equal %w[D A], refreshed.records.map(&:name)
          end

          def test_current_read_without_prior_cursor_does_not_report_a_switch
            seed
            page = QueuedItem.paginate_list_current(per_page: 2)
            refute page.switched_version?
            assert_nil page.previous_sort_version_id
          end

          def test_current_read_against_unchanged_list_is_not_a_switch
            seed
            first = QueuedItem.paginate_list_version(per_page: 2)
            refreshed = QueuedItem.paginate_list_current(cursor_token: first.next_cursor, per_page: 2)
            # No publish happened between the two reads, so versions stay equal.
            refute refreshed.switched_version?
            assert_equal first.sort_version_id, refreshed.sort_version_id
          end
        end

        # Cursors are opaque tokens that never encode an integer position.
        class CursorShapeTest < PaginationTestCase
          def test_token_is_opaque_and_carries_no_integer_position
            seed
            page = QueuedItem.paginate_list_version(per_page: 2)
            token = page.next_cursor

            refute_match(/position/i, token)
            decoded = JSON.parse(Base64.urlsafe_decode64(token))
            refute decoded.key?("position")
            assert_equal "aal1", decoded["e"]
            assert decoded.key?("v") # version id
            assert decoded.key?("a") # last snapshot entry id, not a position
          end

          def test_garbage_tokens_are_rejected
            seed
            assert_raises(InvalidCursorError) do
              QueuedItem.paginate_list_version(cursor_token: "not-a-token", per_page: 2)
            end
          end

          def test_unknown_read_mode_is_rejected
            seed
            reader = VersionedReader.new(QueuedItem)
            assert_raises(UnknownReadModeError) { reader.read_page(mode: :wat, per_page: 2) }
          end
        end

        # Once an item leaves the queue, the old version still explains why it
        # appears in history while a new range cannot reuse the old anchor.
        class ItemLeavesQueueTest < PaginationTestCase
          def test_old_version_keeps_history_while_new_version_drops_left_item
            seed
            first = QueuedItem.paginate_list_version(per_page: 2)
            old_version = first.sort_version_id
            assert_equal %w[A B], first.records.map(&:name)
            refute_nil first.next_cursor

            QueuedItem.transaction do
              QueuedItem.find_by(name: "B").remove_from_list
              QueuedItem.publish_list_version!
            end

            # The historical snapshot still contains B and can explain its place.
            historical_entries = SortVersionEntry.where(list_sort_version_id: old_version).order(:sequence)
            assert_includes historical_entries.map { |entry| entry.item_id }, QueuedItem.find_by(name: "B").id

            refreshed = QueuedItem.paginate_list_current(cursor_token: first.next_cursor, per_page: 4)
            assert refreshed.switched_version?
            assert_equal %w[A C D], refreshed.records.map(&:name)
          end

          def test_anchor_cannot_be_borrowed_into_a_different_filter
            seed
            first = QueuedItem.paginate_list_version(per_page: 2)

            assert_raises(CursorScopeMismatchError) do
              QueuedItem.paginate_list_version(
                filter: QueuedItem.where(active: true),
                cursor_token: first.next_cursor,
                per_page: 2
              )
            end
          end
        end

        # A different queue's activity must not invalidate an in-flight walk.
        class QueueIsolationTest < PaginationTestCase
          def test_other_queue_reorder_does_not_touch_this_versions_cursor
            seed(%w[A B C D])
            first = QueuedItem.paginate_list_version(per_page: 2)

            # A separate queue lives in its own table and therefore has its own
            # list_key and its own independent sort versions.
            %w[X Y Z].each { |name| OtherQueueItem.create!(name: name) }
            OtherQueueItem.transaction do
              OtherQueueItem.find_by(name: "Z").move_to_top
              OtherQueueItem.publish_list_version!
            end

            second = QueuedItem.paginate_list_version(cursor_token: first.next_cursor, per_page: 2)
            assert_equal first.sort_version_id, second.sort_version_id
            assert_equal %w[C D], second.records.map(&:name)
          end

          def test_scoped_queues_within_one_table_are_isolated
            seed(%w[A B], queue_id: 1)
            seed(%w[X Y], queue_id: 2)

            queue_one = QueuedItem.paginate_list_version(scope: { queue_id: 1 }, per_page: 5)
            QueuedItem.transaction do
              QueuedItem.find_by(name: "Y").move_to_top
              QueuedItem.publish_list_version!(scope: { queue_id: 2 })
            end

            again = QueuedItem.paginate_list_version(scope: { queue_id: 1 }, per_page: 5)
            assert_equal queue_one.sort_version_id, again.sort_version_id
            assert_equal %w[A B], again.records.map(&:name)
          end

          def test_cursor_from_one_scope_is_rejected_for_another_scope
            5.times { |index| QueuedItem.create!(name: "S#{index}", queue_id: 1) }
            page = QueuedItem.paginate_list_version(scope: { queue_id: 1 }, per_page: 2)
            refute_nil page.next_cursor

            assert_raises(CursorScopeMismatchError) do
              QueuedItem.paginate_list_version(
                scope: { queue_id: 2 },
                cursor_token: page.next_cursor,
                per_page: 2
              )
            end
          end
        end

        # Both entry points share the list-filtering habit; an inactive item
        # becoming active only surfaces in a new version.
        class SharedFilterTest < PaginationTestCase
          ACTIVE_FILTER = -> { QueuedItem.where(active: true) }

          def test_inactive_item_only_appears_in_the_new_version
            seed
            # First version is frozen while all four items are active.
            first = QueuedItem.paginate_list_version(filter: ACTIVE_FILTER.call, per_page: 2)
            assert_equal %w[A B], first.records.map(&:name)
            refute_nil first.next_cursor

            # C leaves the filtered view in the live list, but the frozen old
            # version keeps its original membership untouched.
            QueuedItem.find_by(name: "C").update!(active: false)
            hidden_version = QueuedItem.publish_list_version!(filter: ACTIVE_FILTER.call)
            assert_equal 3, SortVersionEntry.where(list_sort_version_id: hidden_version.id).count

            # The original frozen version still contains all four members and
            # can explain C's place even though it is currently hidden.
            assert_equal 4, SortVersionEntry.where(list_sort_version_id: first.sort_version_id).count

            # A current read while C is inactive restarts from the present
            # ordering and declares the switch away from the cursor version.
            hidden_page = QueuedItem.paginate_list_current(
              filter: ACTIVE_FILTER.call,
              cursor_token: first.next_cursor,
              per_page: 4
            )
            assert hidden_page.switched_version?
            assert_equal %w[A B D], hidden_page.records.map(&:name)

            # C becoming active again only surfaces through a fresh version.
            QueuedItem.find_by(name: "C").update!(active: true)
            refreshed = QueuedItem.paginate_list_current(
              filter: ACTIVE_FILTER.call,
              cursor_token: first.next_cursor,
              per_page: 4
            )
            # Reactivating C restores all four members to the current view and
            # differs from the three-member version captured while hidden.
            assert_equal %w[A B C D], refreshed.records.map(&:name)
            refute_equal hidden_version.id, refreshed.sort_version_id
          end

          def test_both_entry_points_share_the_same_filter_signature
            seed
            filter = ACTIVE_FILTER.call
            version_page = QueuedItem.paginate_list_version(filter: filter, per_page: 2)
            current_page = QueuedItem.paginate_list_current(filter: filter, per_page: 2)

            version_cursor = Cursor.decode(version_page.next_cursor)
            current_cursor = Cursor.decode(current_page.next_cursor)
            assert_equal version_cursor.filter_digest, current_cursor.filter_digest
          end
        end

        # Publishing must be set-based: large queues are frozen without loading
        # every business object into the process.
        class SegmentedReadTest < PaginationTestCase
          def test_snapshot_does_not_instantiate_the_whole_queue
            100.times { |index| QueuedItem.create!(name: "N#{index}") }

            instantiated = []
            subscriber = lambda { |*_args| instantiated << true }
            ActiveSupport::Notifications.subscribed(subscriber, "instantiation.active_record") do
              QueuedItem.publish_list_version!
            end

            # Freezing the ordering runs as one INSERT ... SELECT; no business
            # objects are instantiated while building the snapshot.
            assert_empty instantiated
          end

          def test_reads_load_only_one_page_of_records
            10.times { |index| QueuedItem.create!(name: "N#{index}") }
            instantiated_count = 0
            subscriber = lambda { |_name, _start, _finish, _id, payload|
              instantiated_count += payload[:record_count] if payload[:class_name].end_with?("QueuedItem")
            }

            ActiveSupport::Notifications.subscribed(subscriber, "instantiation.active_record") do
              page = QueuedItem.paginate_list_version(per_page: 3)
              assert_equal 3, page.records.length
            end

            assert_equal 3, instantiated_count
          end

          def test_pagination_walks_every_record_once_across_pages
            10.times { |index| QueuedItem.create!(name: "N#{index}") }
            first = QueuedItem.paginate_list_version(per_page: 3)
            names = drain_version(first, per_page: 3)

            assert_equal 10, names.length
            assert_equal names.uniq, names
            assert_equal (0..9).map { |index| "N#{index}" }, names
          end
        end

        # higher_items/lower_items keep using current positions and are
        # untouched by the pagination subsystem.
        class AdjacentItemsUnchangedTest < PaginationTestCase
          def test_higher_and_lower_items_follow_live_positions
            seed
            move_to_top("D") # live order is now D, A, B, C
            c_item = QueuedItem.find_by(name: "C")

            assert_equal %w[B A D], c_item.higher_items.pluck(:name)
            assert_empty c_item.lower_items.pluck(:name)

            a_item = QueuedItem.find_by(name: "A")
            assert_equal %w[D], a_item.higher_items.pluck(:name)
            assert_equal %w[B C], a_item.lower_items.pluck(:name)
          end
        end

        class EmptyQueueTest < PaginationTestCase
          def test_empty_queue_returns_no_records_and_no_cursor
            page = QueuedItem.paginate_list_version(per_page: 5)
            assert_empty page.records
            assert_nil page.next_cursor
            assert page.last_page?

            current = QueuedItem.paginate_list_current(per_page: 5)
            assert_empty current.records
            refute current.switched_version?
          end
        end

        class FingerprintTest < PaginationTestCase
          def test_distinct_scope_values_get_distinct_list_keys
            one = Fingerprint.list_key(QueuedItem, { queue_id: 1 })
            two = Fingerprint.list_key(QueuedItem, { queue_id: 2 })
            refute_equal one, two
          end

          def test_hash_key_order_does_not_change_the_fingerprint
            assert_equal(
              Fingerprint.list_key(QueuedItem, { a: 1, b: 2 }),
              Fingerprint.list_key(QueuedItem, { b: 2, a: 1 })
            )
          end

          def test_symbol_and_string_keys_describe_the_same_scope
            assert_equal(
              Fingerprint.list_key(QueuedItem, { queue_id: 1 }),
              Fingerprint.list_key(QueuedItem, { "queue_id" => 1 })
            )
          end

          def test_different_filters_get_different_digests
            active = Fingerprint.filter_digest(QueuedItem.where(active: true))
            inactive = Fingerprint.filter_digest(QueuedItem.where(active: false))
            refute_equal active, inactive
          end
        end

        class QueuedItem < ActiveRecord::Base
          acts_as_list scope: :queue_id
          extend ActiveRecord::Acts::List::Pagination::ListPaginator
        end

        class OtherQueueItem < ActiveRecord::Base
          acts_as_list scope: :queue_id
          extend ActiveRecord::Acts::List::Pagination::ListPaginator
        end
      end
    end
  end
end
