# frozen_string_literal: true

module ActiveRecord
  module Acts
    module List #:nodoc:

      # Raised by the bang variant of the cross-scope move when the coordinated
      # request cannot be committed. The associated +MoveResult+ is available
      # as +result+.
      class MoveError < StandardError
        attr_reader :result

        def initialize(result)
          @result = result
          super(result[:error_message] || result[:error] || "move request failed")
        end
      end

      # Receipt returned by the cross-scope move entry points. It is a Hash so
      # callers can read it with either +result[:success]+ or
      # +result["success"]+, and it also exposes predicate/accessor helpers.
      class MoveResult < Hash
        def initialize(attributes = {})
          super()
          (attributes || {}).each { |key, value| self[key.to_sym] = value }
        end

        def success?
          self[:success] == true
        end

        alias successful? success?
        alias ok? success?

        def failed?
          !success?
        end

        def changed?
          self[:changed] == true
        end

        def error
          self[:error]
        end

        def error_message
          self[:error_message] || self[:error]
        end

        def moves
          self[:moves] || self[:exchanges] || []
        end

        def exchanges
          self[:exchanges] || self[:moves] || []
        end

        def [](key)
          super(key.is_a?(::String) ? key.to_sym : key)
        end

        def to_h
          Hash[self]
        end

        def inspect
          "#<#{self.class.name} #{to_h.inspect}>"
        end
      end

      # Coordinates atomic list migrations that span one or more scope
      # dimensions (for example a composite +[:team, :area]+ scope) and the
      # linked two-queue exchanges built on top of them.
      #
      # Every request is planned against the database state that exists before
      # the coordinated write, validated as a whole and applied inside a single
      # transaction. Position shuffles use out-of-range temporary slots so a
      # unique +(scope, position)+ constraint can never observe a duplicated
      # position, and ordinary model update callbacks are only emitted once the
      # whole plan is in its final state. The receipt therefore lists only the
      # business records that actually migrated.
      module MoveCoordinator
        module_function

        TEMP_POSITION_GAP = 10_000

        # Move a single record to an explicit target scope and landing position.
        #
        # +target_scope+ accepts a Hash of scope columns
        # (<tt>{ team: "red", area: "check" }</tt>), an Array of values in the
        # configured scope column order, a scalar for a single-column scope, or
        # +nil+ to keep the current scope. Dimensions omitted from a partial
        # target keep the record's current value. +position+ is the 1-based (or
        # +top_of_list+-based) landing slot; +nil+ appends to the target list.
        def move_one(record, target_scope, position, options = {})
          options = (options || {}).dup
          position = options.delete(:position) if position.nil? && options.key?(:position)
          nested_target = options.delete(:scope) || options.delete(:target_scope) || options.delete(:target)
          scope_overrides = options.except(:raise)

          request = {
            record: record,
            target: target_scope || nested_target,
            position: position,
            scope_overrides: scope_overrides
          }
          move_batch(record.class, [request], kind: :move)
        rescue StandardError => error
          failure_result(kind: :move, error: error, requests: [])
        end

        # Apply a batch of move requests atomically. Each request is a Hash with
        # +:record+, optional +:target+ scope spec, optional +:position+ and
        # optional scope keyword overrides.
        def move_batch(klass, requests, kind: :batch)
          requests = Array(requests)
          return failure_result(kind: kind, error: ArgumentError.new("at least one move request is required")) if requests.empty?

          items = requests.map { |request| prepare_item(klass, request) }

          result = nil
          klass.transaction do
            plan = build_plan(klass, items)
            validate_items!(items, plan)
            apply_plan!(klass, items, plan)
            emit_callbacks!(klass, items, plan)

            migrations = items.map { |item| migration_receipt(item, plan) }
            result = MoveResult.new(
              success: true,
              changed: migrations.any? { |migration| migration[:changed] },
              kind: kind,
              moves: migrations,
              exchanges: kind == :exchange ? migrations : nil,
              affected_scopes: plan[:scope_hashes].values.uniq,
              count: migrations.size
            )
          end

          sync_records!(items)
          result
        rescue MoveValidationError => error
          MoveResult.new(
            success: false,
            changed: false,
            kind: kind,
            error: error.message,
            error_class: error.class.name,
            validation_errors: error.errors,
            rolled_back: true,
            moves: [],
            exchanges: []
          )
        rescue StandardError => error
          restore_records!(items) if defined?(items) && items
          failure_result(kind: kind, error: error, requests: requests)
        end

        # Exchange the exact queue slots occupied by +first+ and +second+:
        # each record lands in the other record's current scope and position.
        def exchange(klass, first, second)
          first_location = current_location(klass, first)
          second_location = current_location(klass, second)

          requests = [
            { record: first, target: first_target_from(second_location), position: second_location[:position] },
            { record: second, target: first_target_from(first_location), position: first_location[:position] }
          ]
          move_batch(klass, requests, kind: :exchange)
        end

        # -- preparation -------------------------------------------------------

        def prepare_item(klass, request)
          record = request[:record] || request["record"]
          raise ArgumentError, "move request requires an ActiveRecord record" unless record.is_a?(ActiveRecord::Base)
          unless record.is_a?(klass)
            raise ArgumentError, "move request record #{record.class} does not belong to #{klass}"
          end

          position_column = record.position_column
          columns, fixed = scope_dimensions(klass)
          current_condition = record.scope_condition.to_h.symbolize_keys
          current_scope = current_condition.slice(*columns)

          target_columns = resolve_target_columns(
            columns,
            current_scope,
            request[:target] || request["target"],
            request[:scope_overrides] || {}
          )

          {
            record: record,
            position_column: position_column,
            top: klass.acts_as_list_top,
            columns: columns,
            fixed: fixed,
            from_scope: current_condition,
            from_columns: current_scope,
            from_position: record.current_position,
            target_columns: target_columns,
            to_scope: fixed.merge(target_columns),
            position_spec: normalized_position_spec(request[:position], klass.acts_as_list_top)
          }
        end

        # Returns the writable scope columns and the fixed scope entries for a
        # class configured with +acts_as_list scope: ...+.
        def scope_dimensions(klass)
          scope = klass.acts_as_list_options[:scope]
          columns = []
          fixed = {}

          case scope
          when Symbol
            resolved = ActiveRecord::Acts::List::ScopeMethodDefiner.idify(klass, scope)
            Array(resolved).each { |column| columns << column.to_sym }
          when Array
            scope.each do |element|
              case element
              when Symbol, String
                columns << element.to_sym
              when Hash
                element.each { |key, value| fixed[key.to_sym] = value }
              end
            end
          when Hash
            scope.each { |key, value| fixed[key.to_sym] = value }
          end

          [columns.uniq, fixed]
        end

        def resolve_target_columns(columns, current_scope, target, overrides)
          resolved = current_scope.dup
          provided = {}

          case target
          when Hash
            target.each { |key, value| provided[key.to_sym] = value }
          when Array
            target.each_with_index { |value, index| provided[columns[index]] = value if columns[index] }
          when nil
            # no explicit scope spec
          else
            if columns.size == 1
              provided[columns.first] = target
            else
              raise ArgumentError, "scalar target scope is only supported for a single-column scope"
            end
          end

          overrides.each do |key, value|
            key = key.to_sym
            provided[key] = value if columns.include?(key)
          end

          provided.each do |key, value|
            next unless columns.include?(key)
            resolved[key] = value
          end

          resolved
        end

        def normalized_position_spec(position, top)
          return nil if position.nil?
          normalized = position.respond_to?(:to_i) ? position.to_i : position
          if normalized.is_a?(Integer) && normalized < top
            raise ArgumentError, "position cannot be lower than top_of_list (#{top})"
          end
          normalized
        end

        # -- planning ----------------------------------------------------------

        def build_plan(klass, items)
          scope_hashes = {}
          scope_order = []

          items.each do |item|
            [item[:from_scope], item[:to_scope]].each do |scope_hash|
              key = scope_key(scope_hash)
              unless scope_hashes.key?(key)
                scope_hashes[key] = scope_hash
                scope_order << key
              end
            end
          end

          current_rows = {}
          current_location = {}
          position_column = items.first[:position_column]
          scope_order.each do |key|
            scope_hash = scope_hashes[key]
            rows = klass.where(scope_hash).where.not(position_column => nil)
                        .order(position_column => :asc, klass.primary_key => :asc)
                        .pluck(klass.primary_key, position_column)
            current_rows[key] = rows
            rows.each do |id, position|
              current_location[id] = [key, position]
            end
          end

          final_location = {}
          scope_order.each do |key|
            rows = current_rows[key]
            current_ids = rows.map(&:first)

            leaving_ids = items.select { |item| scope_key(item[:from_scope]) == key }
                              .map { |item| item[:record].id }
            ordered = current_ids.reject { |id| leaving_ids.include?(id) }

            items.each_with_index do |item, index|
              next unless scope_key(item[:to_scope]) == key
              record_id = item[:record].id
              spec = item[:position_spec]
              top = item[:top]
              insert_index =
                if spec.nil?
                  ordered.length
                else
                  [spec - top, 0].max
                end
              insert_index = [insert_index, ordered.length].min
              ordered.insert(insert_index, record_id)
            end

            ordered.each_with_index do |id, index|
              final_location[id] = [key, top_for(items, key) + index]
            end
          end

          changed_ids = final_location.keys.select do |id|
            current = current_location[id]
            final_key, final_position = final_location[id]
            current.nil? || current[0] != final_key || current[1] != final_position
          end

          item_final_positions = {}
          items.each do |item|
            key = scope_key(item[:to_scope])
            item_final_positions[item[:record].id] = final_location[item[:record].id]&.last
          end

          {
            scope_hashes: scope_hashes,
            scope_order: scope_order,
            current_rows: current_rows,
            current_location: current_location,
            final_location: final_location,
            changed_ids: changed_ids,
            item_final_positions: item_final_positions
          }
        end

        def top_for(items, key)
          item = items.find { |candidate| scope_key(candidate[:to_scope]) == key || scope_key(candidate[:from_scope]) == key }
          item ? item[:top] : 1
        end

        # -- validation --------------------------------------------------------

        def validate_items!(items, plan)
          errors_by_record = {}

          items.each do |item|
            record = item[:record]
            snapshot = snapshot_list_attributes(item, record)
            begin
              item[:columns].each { |column| record[column] = item[:target_columns][column] }
              final_position = plan[:item_final_positions][record.id] || item[:position_spec]
              record[item[:position_column]] = final_position if final_position

              unless record.valid?
                errors_by_record[record.id] = record.errors.full_messages.dup
              end
            ensure
              restore_list_attributes!(item, record, snapshot)
            end
          end

          return if errors_by_record.empty?

          messages = errors_by_record.values.flatten
          raise MoveValidationError.new(messages, errors_by_record)
        end

        def snapshot_list_attributes(item, record)
          (item[:columns] + [item[:position_column]]).each_with_object({}) do |column, snapshot|
            snapshot[column] = record.read_attribute(column)
          end
        end

        def restore_list_attributes!(item, record, snapshot)
          snapshot.each { |column, value| record[column] = value }
        end

        def restore_records!(items)
          Array(items).each do |item|
            record = item[:record]
            next unless record&.persisted?
            record.reload
          rescue StandardError
            # The transaction rollback already restored the database; the
            # in-memory object is best-effort only.
          end
        end

        def sync_records!(items)
          items.each { |item| item[:record].reload if item[:record]&.persisted? }
        rescue StandardError
          # Receipt values are authoritative even if a caller-owned object can
          # no longer be reloaded.
        end

        # -- application -------------------------------------------------------

        def apply_plan!(klass, items, plan)
          position_column = items.first[:position_column]
          primary_key = klass.primary_key
          changed_ids = plan[:changed_ids]

          return if changed_ids.empty?

          max_position = klass.maximum(position_column)
          temp_base = (max_position.is_a?(Integer) ? max_position : (max_position || 0)) + TEMP_POSITION_GAP

          # Phase 1: move every row that will change onto a unique temporary
          # slot inside its current scope. This frees every final key without
          # ever creating a duplicate (scope, position) pair.
          changed_ids.each_with_index do |id, index|
            klass.where(primary_key => id).update_all(position_column => temp_base + index + 1)
          end

          # Phase 2: write the planned final scope and position. Target keys are
          # free because every displaced row already hopped in phase 1.
          changed_ids.each do |id|
            key, final_position = plan[:final_location][id]
            scope_hash = plan[:scope_hashes][key]
            attributes = {}
            scope_hash.each do |column, value|
              column_name = column.to_s
              attributes[column_name] = value if klass.column_names.include?(column_name)
            end
            attributes[position_column] = final_position
            klass.where(primary_key => id).update_all(attributes)
          end
        end

        # Emit the ordinary model update callbacks exactly once per migrated
        # record, now that the coordinated final state is visible. The list
        # gem's own maintenance callbacks are disabled for this notification
        # because all ordering work was already performed by the planner.
        def emit_callbacks!(klass, items, plan)
          klass.acts_as_list_no_update do
            items.each do |item|
              next unless plan[:changed_ids].include?(item[:record].id)
              notification = klass.find_by(klass.primary_key => item[:record].id)
              next unless notification
              notification.save!
            end
          end
        end

        # -- receipts ----------------------------------------------------------

        def migration_receipt(item, plan)
          record = item[:record]
          final_position = plan[:item_final_positions][record.id]
          changed = scope_key(item[:from_columns]) != scope_key(item[:target_columns]) ||
                    item[:from_position] != final_position

          entry = {
            id: record.id,
            changed: changed,
            from_scope: symbolize_hash(item[:from_columns]),
            to_scope: symbolize_hash(item[:target_columns]),
            from_position: item[:from_position],
            to_position: final_position,
            from: symbolize_hash(item[:from_columns]).merge(position: item[:from_position]),
            to: symbolize_hash(item[:target_columns]).merge(position: final_position),
            record: record
          }
          if record.respond_to?(:label) && record.class.column_names.include?("label")
            entry[:label] = record.label
          end
          entry
        end

        def current_location(klass, record)
          columns, = scope_dimensions(klass)
          condition = record.scope_condition.to_h.symbolize_keys
          scope = condition.slice(*columns)
          { scope: scope, position: record.current_position }
        end

        def first_target_from(location)
          location[:scope]
        end

        def scope_key(scope_hash)
          Array(scope_hash).map { |key, value| [key.to_s, value.nil? ? nil : value.to_s] }
                           .sort_by { |pair| pair.first }
        end

        def symbolize_hash(hash)
          (hash || {}).each_with_object({}) { |(key, value), result| result[key.to_sym] = value }
        end

        def failure_result(kind:, error:, requests:)
          message = error.is_a?(Exception) ? "#{error.class}: #{error.message}" : error.to_s
          MoveResult.new(
            success: false,
            changed: false,
            kind: kind,
            error: message,
            error_class: error.is_a?(Exception) ? error.class.name : nil,
            error_message: message,
            rolled_back: true,
            moves: [],
            exchanges: []
          )
        end
      end

      class MoveValidationError < StandardError
        attr_reader :errors

        def initialize(message, errors)
          super(message)
          @errors = errors
        end
      end
    end
  end
end
