# frozen_string_literal: true

module ActiveRecord
  module Acts
    module List
      # Describes the externally visible position change of a single list item
      # within one adjustment batch.
      #
      # +original_position+ and +final_position+ hold the real values stored in
      # the position column (not array indexes), so they line up with what a
      # freshly reloaded list shows. Items whose position did not change are
      # never emitted. +scope_identifier+ identifies the concrete list (queue)
      # the item belongs to, allowing a single batch spanning several lists to
      # be split back apart without merging equal integer positions.
      class PositionChange
        attr_reader :klass, :record_id, :scope_identifier,
                    :original_position, :final_position, :batch_id

        def initialize(klass:, record_id:, scope_identifier:, original_position:, final_position:, batch_id:)
          @klass = klass
          @record_id = record_id
          @scope_identifier = scope_identifier
          @original_position = original_position
          @final_position = final_position
          @batch_id = batch_id
          freeze
        end

        # Returns true when the item moved within a single list.
        def moved?
          original_position != final_position
        end

        # Returns true when the item joined the list during the batch
        # (it had no position beforehand).
        def added?
          original_position.nil? && !final_position.nil?
        end

        # Returns true when the item left the list during the batch
        # (it ended up without a position).
        def removed?
          !original_position.nil? && final_position.nil?
        end

        # Convenience accessor for the item's primary key value.
        def id
          record_id
        end

        def to_h
          {
            klass: klass,
            record_id: record_id,
            scope_identifier: scope_identifier,
            original_position: original_position,
            final_position: final_position,
            batch_id: batch_id
          }
        end

        def ==(other)
          other.is_a?(PositionChange) && to_h == other.to_h
        end
        alias eql? ==

        def hash
          to_h.hash
        end

        def inspect
          "#<ActiveRecord::Acts::List::PositionChange #{klass}##{record_id} " \
            "scope=#{scope_identifier.inspect} #{original_position.inspect}->#{final_position.inspect} " \
            "batch=#{batch_id}>"
        end
      end

      # Collects, for the duration of one adjustment batch, the real position
      # values before and after the reordering and turns the difference into
      # PositionChange records.
      #
      # A session is stored on the current thread so every list mutation
      # performed inside the batch (including the internal neighbour shuffles
      # issued by acts_as_list) contributes to the same result, and nested
      # adjustments join the active session instead of starting a new one.
      class AdjustmentSession
        THREAD_KEY = :acts_as_list_adjustment_sessions

        attr_reader :batch_id

        def self.current
          Thread.current[THREAD_KEY]&.last
        end

        # Opens a new adjustment session. If one is already active on this
        # thread, the existing session is reused (its batch id and notifier are
        # preserved). The returned pair tells the caller whether it owns this
        # session, so nested calls avoid a second commit hook and never pop the
        # shared session prematurely.
        #
        # Returns [session, owned].
        def self.open(notifier = nil)
          existing = current
          return [existing, false] if existing

          session = new(notifier)
          stack << session
          [session, true]
        end

        def self.close
          stack.pop
          Thread.current[THREAD_KEY] = nil if stack.empty?
        end

        # Shared driver for the class- and instance-level adjustment entry
        # points. Opens (or joins) a session, wraps the block in a model
        # transaction, and arms the reviewer notification so it can only fire
        # once the outermost transaction has actually committed.
        def self.execute(klass, notifier)
          session, owned = open(notifier)
          begin
            klass.transaction do
              yield session
              session.deliver_on_commit(klass.connection) if owned
            end
          ensure
            close if owned
          end
          session
        end

        def self.stack
          Thread.current[THREAD_KEY] ||= []
        end

        def initialize(notifier = nil)
          @batch_id = SecureRandom.uuid
          @notifier = notifier
          @snapshots = {}
          @touched = {}
        end

        # Called by every acts_as_list mutation. Snapshots are taken lazily the
        # first time a given list (class + scope) is touched, so the captured
        # values always predate any write of this batch.
        def note_mutation(klass, scope_identifier)
          key = [klass, scope_identifier]
          return if @touched.key?(key)

          @touched[key] = true
          @snapshots[key] = snapshot(klass, scope_identifier)
        end

        # Computes the committed changes. Only items whose stored position
        # actually differs from the snapshot are returned. The changes are
        # grouped per list (class + scope) and ordered by the same viewing
        # order the refreshed list uses (final position ascending, then id).
        def changes
          @touched.keys.flat_map do |key|
            klass, scope_identifier = key
            before = @snapshots.fetch(key)
            after = snapshot(klass, scope_identifier)
            ids = before.keys | after.keys

            ids.filter_map do |record_id|
              original_position = before[record_id]
              final_position = after[record_id]
              next if original_position == final_position

              PositionChange.new(
                klass: klass,
                record_id: record_id,
                scope_identifier: scope_identifier,
                original_position: original_position,
                final_position: final_position,
                batch_id: batch_id
              )
            end
          end.sort_by do |change|
            [
              change.klass.name.to_s,
              change.scope_identifier.is_a?(Hash) ? change.scope_identifier.to_a.map(&:to_s) : change.scope_identifier.to_s,
              change.final_position.nil? ? (1.0 / 0.0) : change.final_position,
              change.original_position.nil? ? (1.0 / 0.0) : change.original_position,
              change.record_id.to_s
            ]
          end
        end

        # Filters #changes down to a single list, identified the same way
        # #note_mutation identifies it. Equal integer positions in different
        # lists are therefore never merged. When no scope is given, every list
        # of the class in the batch is returned.
        def changes_for(klass, scope_identifier = nil)
          changes.select do |change|
            next false unless change.klass == klass
            next true if scope_identifier.nil?

            change.scope_identifier == scope_identifier
          end
        end

        # Delivers the result to the reviewer notification registered for this
        # batch. Registration happens against the outermost database
        # transaction so an outer rollback (or any raised exception) prevents
        # the notification from ever being delivered.
        def deliver_on_commit(connection)
          result = changes
          return if result.empty? || @notifier.nil?

          register_commit_hook(connection) do
            @notifier.call(result)
          end
        end

        private

        def snapshot(klass, scope_identifier)
          position_column = position_column_for(klass)
          primary_key = klass.primary_key
          relation = klass.unscoped.where(scope_identifier)

          if composite_primary_key?(primary_key)
            relation.pluck(*primary_key, position_column).each_with_object({}) do |row, hash|
              *ids, position = row
              hash[ids.length == 1 ? ids.first : ids] = normalize(position)
            end
          else
            relation.pluck(primary_key, position_column).each_with_object({}) do |(id, position), hash|
              hash[id] = normalize(position)
            end
          end
        end

        def normalize(position)
          position.nil? ? nil : position.to_i
        end

        def composite_primary_key?(primary_key)
          primary_key.is_a?(Array)
        end

        def position_column_for(klass)
          @position_columns ||= {}
          @position_columns[klass] ||= klass.new.position_column
        end

        def register_commit_hook(connection, &block)
          connection.current_transaction.after_commit(&block)
        end
      end
    end
  end
end
