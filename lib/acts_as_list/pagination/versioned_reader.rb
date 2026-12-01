# frozen_string_literal: true

require_relative "cursor"
require_relative "errors"
require_relative "fingerprint"
require_relative "models"
require_relative "page"

module ActiveRecord
  module Acts
    module List
      module Pagination
        # Reads pages of an +acts_as_list+ queue with stable, versioned cursors.
        #
        # Two read modes are deliberately distinguishable at the API boundary:
        #
        # * +:version+ continues the immutable sort version named by the
        #   incoming cursor until that version is exhausted. Reorders that
        #   happen mid-walk cannot change or duplicate what the client sees.
        # * +:current+ always starts from the queue's present ordering. When
        #   that ordering is newer than the cursor's, a fresh version is
        #   published and the returned {Page} declares the switch.
        #
        # The reader only ever loads one page of business objects per request.
        # Freezing an ordering is a set-based operation, so large queues never
        # have to be fully instantiated into the process.
        class VersionedReader
          # @param model_class [Class] the ActiveRecord model that calls +acts_as_list+
          # @param scope [Hash] the queue scope, matching the model's +scope+ option
          # @param filter [ActiveRecord::Relation, nil] an optional relation
          #   describing the list-filtering habit shared by both entry points
          def initialize(model_class, scope: {}, filter: nil)
            @model_class = model_class
            @scope = scope
            @filter = filter
            @list_key = Fingerprint.list_key(model_class, scope)
            @filter_digest = Fingerprint.filter_digest(filter_relation)
          end

          # Read one page.
          #
          # @param mode [Symbol] +:version+ or +:current+
          # @param cursor_token [String, nil] opaque token from a previous page
          # @param per_page [Integer] maximum number of records to return
          # @return [Page]
          def read_page(mode:, cursor_token: nil, per_page: 25)
            raise UnknownReadModeError, mode unless %i[version current].include?(mode)
            raise ArgumentError, "per_page must be positive" unless per_page.is_a?(Integer) && per_page.positive?

            cursor = cursor_token ? Cursor.decode(cursor_token) : nil
            guard_cursor_scope!(cursor)

            case mode
            when :version
              read_versioned_page(cursor, per_page)
            when :current
              read_current_page(cursor, per_page)
            end
          end

          # Publish a new immutable version from the queue's present ordering.
          #
          # Call this from the same transaction that performs a reorder so the
          # frozen ordering always matches the newly committed positions.
          #
          # @return [SortVersion]
          def publish_version!
            now = Time.current
            ordered = ordered_snapshot_relation
            content_hash = compute_content_hash(ordered)

            existing = versions_relation.find_by(content_hash: content_hash)
            return existing if existing

            version = SortVersion.create!(
              list_key: @list_key,
              scope_fingerprint: Fingerprint.stable_digest(Fingerprint.canonical(@scope)),
              filter_digest: @filter_digest,
              item_table: @model_class.table_name,
              content_hash: content_hash,
              created_at: now,
              updated_at: now
            )

            freeze_ordering!(version, now, ordered)
            version
          end

          # The newest published version for this list/filter, regardless of
          # whether it still matches the live positions.
          def latest_version
            versions_relation.order(id: :desc).first
          end

          private

          # --- :version mode -------------------------------------------------

          def read_versioned_page(cursor, per_page)
            version = resolve_version_for_continuation(cursor)
            entries = entries_after(version, cursor&.last_entry_id, per_page)
            build_page(entries, version, switched: false, previous_version_id: cursor&.version_id)
          end

          # A continuation must keep using the exact version the prior page was
          # read from. The integer position is never consulted; the cursor's
          # version id plus last entry id locate the next slice.
          def resolve_version_for_continuation(cursor)
            version_id = cursor ? cursor.version_id : publish_version!.id
            find_version(version_id)
          end

          # --- :current mode -------------------------------------------------

          def read_current_page(cursor, per_page)
            current_version = publish_version!
            previous_version_id = cursor&.version_id
            switched = previous_version_id && previous_version_id != current_version.id

            # A current read always restarts at the top of the present ordering.
            # The old anchor is intentionally discarded rather than borrowed.
            entries = entries_after(current_version, nil, per_page)
            build_page(entries, current_version, switched: switched, previous_version_id: previous_version_id)
          end

          # --- page assembly -------------------------------------------------

          def build_page(entries, version, switched:, previous_version_id:)
            page_entries = entries.first(@current_per_page)
            records = load_records(page_entries)
            next_cursor =
              if entries.length <= @current_per_page
                nil
              else
                Cursor.for_page(
                  list_key: @list_key,
                  filter_digest: @filter_digest,
                  version_id: version.id,
                  last_entry_id: page_entries.last.id
                ).encode
              end

            Page.new(
              records: records,
              sort_version_id: version.id,
              switched_version: switched,
              previous_sort_version_id: previous_version_id,
              next_cursor: next_cursor
            )
          end

          # --- snapshot queries ---------------------------------------------

          def entries_after(version, last_entry_id, per_page)
            @current_per_page = per_page
            relation = SortVersionEntry.where(list_sort_version_id: version.id)
            relation = relation.where(SortVersionEntry.arel_table[:id].gt(last_entry_id)) if last_entry_id
            relation.order(:id).limit(per_page + 1).to_a
          end

          # Loads only the business objects on this page, preserving snapshot
          # order. Objects that have since left the queue are simply absent
          # from the result; the snapshot still explains why they were present.
          def load_records(entries)
            return [] if entries.empty?

            ids = entries.map(&:item_id)
            indexed = @model_class.where(@model_class.primary_key => ids).index_by(&:id)
            entries.filter_map { |entry| indexed[entry.item_id] }
          end

          # Set-based snapshot: the database writes every row of the frozen
          # ordering in one statement, so the full queue is never loaded into
          # the process.
          def freeze_ordering!(version, now, ordered)
            sql = <<~SQL
              INSERT INTO list_sort_version_entries
                (list_sort_version_id, item_table, item_id, sequence, created_at, updated_at)
              SELECT ?, ?, frozen_item_id, ROW_NUMBER() OVER (ORDER BY frozen_position ASC, frozen_item_id ASC), ?, ?
              FROM (#{ordered.to_sql}) AS frozen_items
            SQL

            binds = [
              ActiveRecord::Relation::QueryAttribute.new(nil, version.id, ActiveRecord::Type::Integer.new),
              ActiveRecord::Relation::QueryAttribute.new(nil, @model_class.table_name, ActiveRecord::Type::String.new),
              ActiveRecord::Relation::QueryAttribute.new(nil, now, ActiveRecord::Type::DateTime.new),
              ActiveRecord::Relation::QueryAttribute.new(nil, now, ActiveRecord::Type::DateTime.new)
            ]

            SortVersionEntry.connection.exec_insert(sql, "Sort Version Snapshot", binds)
          end

          # A compact, content-addressed signature of the current membership and
          # ordering. The aggregate is evaluated by the database over the same
          # ordered relation used for the snapshot, so no rows are loaded into
          # the process. Identical orderings reuse one sort version.
          def compute_content_hash(ordered)
            sql = <<~SQL
              SELECT COALESCE(
                #{ordered_aggregate_sql},
                ''
              ) AS content_signature
              FROM (#{ordered.to_sql}) AS frozen_items
            SQL
            signature = SortVersionEntry.connection.select_value(sql)
            Fingerprint.stable_digest(signature.to_s)
          end

          # The member signature is built with an explicit ORDER BY so it does
          # not depend on whether a particular database preserves the ordering
          # of an inner subquery inside an aggregate.
          def ordered_aggregate_sql
            adapter = SortVersionEntry.connection.adapter_name.downcase
            if adapter.include?("postg")
              expression = "frozen_item_id || ':' || frozen_position"
              "STRING_AGG(#{expression}, ',' ORDER BY frozen_position ASC, frozen_item_id ASC)"
            elsif adapter.include?("mysql")
              expression = "CONCAT_WS(':', frozen_item_id, frozen_position)"
              "GROUP_CONCAT(#{expression} ORDER BY frozen_position ASC, frozen_item_id ASC SEPARATOR ',')"
            else
              expression = "frozen_item_id || ':' || frozen_position"
              "GROUP_CONCAT(#{expression}, ',' ORDER BY frozen_position ASC, frozen_item_id ASC)"
            end
          end

          # Project both the id and the live position so the window function can
          # order inside the outer INSERT without reaching back to the source
          # table (whose columns are not visible outside the subquery).
          def ordered_snapshot_relation
            table = @model_class.arel_table
            filtered_live_relation
              .order(table[position_column].asc, table[@model_class.primary_key].asc)
              .select(
                table[@model_class.primary_key].as("frozen_item_id"),
                table[position_column].as("frozen_position")
              )
          end

          def position_column
            if @model_class.respond_to?(:acts_as_list_options)
              @model_class.acts_as_list_options[:column]
            else
              "position"
            end
          end

          def filtered_live_relation
            relation = filter_relation
            relation = relation.where(@scope) unless @scope.empty?
            relation.in_list
          end

          # Both entry points reuse the same filtering habit. A nil filter means
          # the unscoped list relation, which still carries acts_as_list scopes.
          def filter_relation
            @filter_relation ||=
              if @filter.nil?
                @model_class.all
              elsif @filter.is_a?(ActiveRecord::Relation)
                @filter
              else
                raise ArgumentError, "filter must be an ActiveRecord::Relation or nil"
              end
          end

          def versions_relation
            SortVersion.where(list_key: @list_key, filter_digest: @filter_digest)
          end

          def find_version(version_id)
            version = SortVersion.find_by(id: version_id, list_key: @list_key, filter_digest: @filter_digest)
            raise StaleCursorError, version_id unless version
            version
          end

          def guard_cursor_scope!(cursor)
            return unless cursor
            raise CursorScopeMismatchError unless cursor.match?(list_key: @list_key, filter_digest: @filter_digest)
          end
        end
      end
    end
  end
end
