# frozen_string_literal: true

module ActiveRecord
  module Acts
    module List
      # A single final position write performed while applying a fixed-slot
      # aware move.
      class MoveAction
        attr_reader :target, :action, :from, :to

        def initialize(target:, action:, from:, to:)
          @target = target
          @action = action
          @from = from
          @to = to
        end

        def inspect
          "#<#{self.class.name} action=#{action.inspect} target=#{target.class.name}##{target.id} from=#{from.inspect} to=#{to.inspect}>"
        end
      end

      # Raised by the bang variants when a fixed-slot aware move cannot be
      # applied.
      class FixedPositionError < StandardError
        attr_reader :result

        def initialize(result = nil)
          if result.is_a?(MoveResult)
            @result = result
            super(result.to_s)
          else
            super(result.to_s)
          end
        end
      end

      class FixedPositionUnavailable < FixedPositionError; end
      class TargetPositionUnavailable < FixedPositionUnavailable; end
      class FixedItemMoveError < FixedPositionUnavailable; end

      class MoveFailed < FixedPositionError
        def cause
          result && result.error
        end
      end

      # Friendly aliases for callers that use a different vocabulary.
      MoveConflictError = FixedPositionError
      FixedSlotError = FixedPositionUnavailable
      FixedTargetError = TargetPositionUnavailable
      TargetUnavailableError = TargetPositionUnavailable
      FixedItemError = FixedItemMoveError

      class MoveResult
        attr_reader :record, :target_position, :old_position, :final_position,
                    :status, :reason, :code, :error, :failed_action, :actions,
                    :moved_items, :fixed_items, :original_positions,
                    :final_positions, :original_order, :final_order,
                    :fixed_positions

        def initialize(record:, target_position:, old_position:, final_position:,
                       status:, reason: nil, code: nil, error: nil,
                       failed_action: nil, actions: [], moved_items: [],
                       fixed_items: [], original_positions: {},
                       final_positions: {}, original_order: [], final_order: [],
                       fixed_positions: [])
          @record = record
          @target_position = target_position
          @old_position = old_position
          @final_position = final_position
          @status = status
          @reason = reason
          @code = code || default_code
          @error = error
          @failed_action = failed_action
          @actions = actions
          @moved_items = moved_items
          @fixed_items = fixed_items
          @original_positions = original_positions
          @final_positions = final_positions
          @original_order = original_order
          @final_order = final_order
          @fixed_positions = fixed_positions
        end

        def success?
          status == :moved || status == :unchanged
        end
        alias ok? success?
        alias successful? success?
        alias applied? success?

        def failure?
          !success?
        end
        alias failed? failure?
        alias error? failure?

        def changed?
          status == :moved
        end
        alias moved? changed?
        alias changed changed?
        alias moved changed?

        def unchanged?
          status == :unchanged
        end
        alias noop? unchanged?
        alias no_op? unchanged?
        alias no_displacement? unchanged?
        alias same_position? unchanged?

        def unavailable?
          status == :unavailable
        end
        alias target_unavailable? unavailable?
        alias target_position_unavailable? unavailable?
        alias blocked? unavailable?
        alias rejected? unavailable?
        alias occupied? unavailable?

        def fixed_item?
          reason == :item_is_fixed
        end

        def fixed_target?
          reason == :target_position_fixed
        end
        alias target_fixed? fixed_target?
        alias fixed_slot_occupied? fixed_target?

        def kind
          reason
        end

        def type
          reason
        end

        def failure_reason
          reason
        end

        def reasons
          [reason, code].compact.uniq
        end

        def created?
          old_position.nil? && !final_position.nil?
        end

        def record_id
          record.id
        end

        alias item record
        alias position final_position
        alias new_position final_position
        alias to_position final_position
        alias from_position old_position
        alias target target_position

        def affected_records
          moved_items
        end
        alias moved_records moved_items
        alias moved_normal_items moved_items
        alias reordered_items moved_items
        alias changes moved_items

        def other_moved_items
          moved_items.reject { |item| same_record?(item) }
        end
        alias displaced_items other_moved_items
        alias moved_neighbors other_moved_items

        def positions
          final_positions
        end

        def position_of(item_or_id)
          key = item_or_id.respond_to?(:id) && !item_or_id.is_a?(Hash) ? item_or_id.id : item_or_id
          final_positions[key]
        end

        def original_position_of(item_or_id)
          key = item_or_id.respond_to?(:id) && !item_or_id.is_a?(Hash) ? item_or_id.id : item_or_id
          original_positions[key]
        end

        # A compact history of the list before and after the operation. Fixed
        # entries keep their original numeric slot in this view, which is what
        # a client reviewing the published rotation needs to reproduce.
        def history
          final_order.map do |item|
            {
              record: item,
              id: item.id,
              original_position: original_positions[item.id],
              final_position: final_positions[item.id],
              fixed: fixed_items.include?(item)
            }
          end
        end
        alias entries history
        alias position_history history

        def fixed_history
          history.select { |entry| entry[:fixed] }
        end

        def to_h
          {
            success: success?,
            failure: failure?,
            changed: changed?,
            moved: moved?,
            unchanged: unchanged?,
            unavailable: unavailable?,
            status: status,
            reason: reason,
            code: code,
            record: record,
            old_position: old_position,
            target_position: target_position,
            final_position: final_position,
            moved_items: moved_items,
            moved_records: moved_items,
            affected_records: moved_items,
            fixed_items: fixed_items,
            fixed_positions: fixed_positions,
            positions: final_positions,
            final_positions: final_positions,
            original_positions: original_positions,
            original_order: original_order,
            final_order: final_order,
            history: history,
            actions: actions,
            failed_action: failed_action,
            error: error,
            error_message: error && error.message
          }
        end
        alias to_hash to_h
        alias serializable_hash to_h

        def [](key)
          value = to_h[key.to_sym]
          value.nil? && respond_to?(key) ? public_send(key) : value
        end

        def dig(*keys)
          to_h.dig(*keys)
        end

        def to_s
          if success?
            if unchanged?
              "Move unchanged at position #{final_position.inspect}"
            else
              "Moved #{record.class.name}##{record.id} to position #{final_position.inspect}; " \
                "#{moved_items.length} normal item(s) reordered"
            end
          elsif error
            "Move failed at position #{target_position.inspect}: #{error.class}: #{error.message}"
          else
            "Move to position #{target_position.inspect} unavailable: #{reason}"
          end
        end
        alias message to_s

        def ==(other)
          if other.is_a?(Array)
            final_order == other
          elsif other.is_a?(Hash)
            to_h == other
          else
            super
          end
        end

        def to_a
          final_order
        end

        def to_ary
          final_order
        end

        def inspect
          "#<#{self.class.name} status=#{status.inspect} reason=#{reason.inspect} " \
            "record=#{record.class.name}##{record.id} old=#{old_position.inspect} " \
            "target=#{target_position.inspect} final=#{final_position.inspect}>"
        end

        private

        def default_code
          case status
          when :moved then :moved
          when :unchanged then :noop
          when :unavailable
            reason == :item_is_fixed ? :item_fixed : :target_unavailable
          when :failed then :write_failed
          else status
          end
        end

        def same_record?(other)
          return false unless other.respond_to?(:id)
          record.id == other.id && record.class.base_class == other.class.base_class
        end
      end

      MoveReceipt = MoveResult
      FixedMoveResult = MoveResult
      SlotMoveResult = MoveResult

      # Defines the class-level configuration readers exposed by
      # +acts_as_list fixed: ...+.
      module FixedPositionMethodDefiner #:nodoc:
        def self.call(caller_class, setting)
          resolved_column = FixedPositionSupport.resolve_column(caller_class, setting)

          caller_class.class_eval do
            define_singleton_method(:acts_as_list_fixed_setting) { setting }
            define_singleton_method(:acts_as_list_fixed_column) { resolved_column }
            define_singleton_method(:acts_as_list_fixed_enabled?) do
              !setting.nil? && setting != false
            end

            # All fixed records of the class, without a list scope. Instance
            # +fixed_items+ below gives the records in the current list.
            define_singleton_method(:fixed_items) do
              all.select(&:fixed?)
            end

            define_singleton_method(:fixed_positions) do
              fixed_items.map(&:current_position)
            end
          end
        end
      end

      # Fixed-slot aware reordering.
      #
      # A fixed record keeps its numeric position column value. Normal records
      # are reordered among the remaining slots, so every move still produces a
      # normally ordered list and the published fixed slots never move. When no
      # fixed records participate, the historical acts_as_list behaviour is
      # used unchanged.
      module FixedPositionSupport #:nodoc:
        TEMP_POSITION_GAP = 100_000

        def fixed?
          setting = acts_as_list_class.acts_as_list_fixed_setting
          FixedPositionSupport.fixed_record?(self, setting, acts_as_list_class)
        end
        alias fixed_record? fixed?
        alias fixed_item? fixed?
        alias acts_as_list_fixed? fixed?

        def fixed_position
          fixed? ? current_position : nil
        end
        alias fixed_slot fixed_position

        def fixed_column
          column = acts_as_list_class.acts_as_list_fixed_column
          return column if column

          setting = acts_as_list_class.acts_as_list_fixed_setting
          return setting.to_sym if setting.is_a?(Symbol) || setting.is_a?(String)
          if setting.is_a?(Hash)
            value = setting[:column] || setting["column"] ||
                    setting[:attribute] || setting["attribute"] ||
                    setting[:flag] || setting["flag"]
            return value.to_sym if value
          end
          return nil unless setting == true

          (self.class.column_names rescue []).find do |candidate|
            %w[fixed locked pinned fixed_flag fixed_item is_fixed].include?(candidate)
          end&.to_sym
        end
        alias fixed_attribute fixed_column

        def fixed_items
          fixed_list_records.select(&:fixed?)
        end

        def fixed_positions
          fixed_items.map(&:current_position)
        end

        def editable_positions
          fixed_free_slots(fixed_list_records.length - fixed_items.length, fixed_positions)
        end
        alias editable_slots editable_positions
        alias free_positions editable_positions

        def editable_items
          fixed_list_records.reject(&:fixed?)
        end
        alias normal_items editable_items
        alias movable_items editable_items

        def fix!
          column = fixed_column
          raise FixedPositionError, "No fixed attribute is configured" unless column

          write_attribute(column, true)
          save!
          self
        end

        def unfix!
          column = fixed_column
          raise FixedPositionError, "No fixed attribute is configured" unless column

          write_attribute(column, false)
          save!
          self
        end

        def unfix
          unfix!
        rescue FixedPositionError
          false
        end

        def last_fixed_move_result
          @acts_as_list_last_fixed_move_result
        end
        alias last_move_result last_fixed_move_result
        alias move_receipt last_fixed_move_result

        # Move to +position+ using the fixed-slot convention. Returns a
        # MoveResult so a no-op and an unavailable fixed target can be told
        # apart even though neither changes the database.
        def fixed_move_to(position, raise_exception: false)
          normalized = position.nil? ? acts_as_list_top : position.to_i
          if normalized < acts_as_list_top
            raise ArgumentError.new("position cannot be lower than top")
          end

          plan = fixed_build_move_plan(normalized)
          result = fixed_apply_plan(plan, raise_on_save: raise_exception)
          @acts_as_list_last_fixed_move_result = result

          if result.failure? && raise_exception
            raise fixed_error_for(result)
          end

          result
        end

        def fixed_error_for(result)
          case result.reason
          when :item_is_fixed
            FixedItemMoveError.new(result)
          when :target_position_fixed
            TargetPositionUnavailable.new(result)
          when :write_failed
            MoveFailed.new(result)
          else
            FixedPositionUnavailable.new(result)
          end
        end

        # The callback hook used for direct +position=+ writes. It aborts fixed
        # targets and reflows the normal items when the target is editable.
        def check_fixed_position_change
          return unless fixed_convention_configured?
          return if fixed_write_suppressed?
          return unless position_before_save_changed?

          target = current_position
          return if target.nil?

          if fixed?
            errors.add(position_column, "is fixed and cannot be moved")
            throw :abort
          end

          return unless fixed_convention_active?

          fixed_anchors = fixed_list_records.reject { |item| fixed_same_record?(item, self) }
                                        .select(&:fixed?)
                                        .map(&:current_position)
          if fixed_anchors.include?(target.to_i)
            errors.add(position_column, "target position is fixed")
            throw :abort
          end

          fixed_reflow_for_direct_update(target.to_i)
        end

        def clear_fixed_write_suppression
          @acts_as_list_fixed_write_suppressed = false
        end

        def fixed_write_suppressed?
          !!@acts_as_list_fixed_write_suppressed
        end

        def fixed_with_suppression
          previous = @acts_as_list_fixed_write_suppressed
          @acts_as_list_fixed_write_suppressed = true
          yield
        ensure
          @acts_as_list_fixed_write_suppressed = previous
        end

        def fixed_convention_configured?
          setting = acts_as_list_class.acts_as_list_fixed_setting
          !setting.nil? && setting != false
        end

        def fixed_convention_active?
          fixed_convention_configured?
        end

        def fixed_slot_setting?
          setting = acts_as_list_class.acts_as_list_fixed_setting
          setting.is_a?(Integer) || setting.is_a?(Array) ||
            (setting.is_a?(Hash) && (setting.key?(:positions) || setting.key?("positions") ||
                                     setting.key?(:ids) || setting.key?("ids")))
        end

        def fixed_list_records
          relation = acts_as_list_list.where.not(position_column => nil)
          relation.order(position_column => :asc).to_a
        end

        # The database truth for this record's slot. Callers often keep a
        # record object while another item's move shuffles its position.
        def fixed_self_position
          return current_position unless persisted?

          value = acts_as_list_class.where(primary_key_condition(self.id))
                                    .pick(position_column)
          value.nil? ? nil : value.to_i
        end

        def fixed_free_slots(required, anchors)
          return [] if required <= 0

          slots = []
          candidate = acts_as_list_top
          while slots.length < required
            slots << candidate unless anchors.include?(candidate)
            candidate += 1
          end
          slots
        end

        def fixed_insertion_index(target, free_slots)
          return free_slots.length if free_slots.empty?
          return 0 if target < free_slots.first
          return free_slots.length if target > free_slots.last

          index = free_slots.index(target)
          return index if index

          # A gap that is not a fixed slot is filled by the next editable slot.
          free_slots.index { |slot| slot >= target } || free_slots.length
        end

        def fixed_adjacent_move(direction)
          return fixed_move_to(current_position) if fixed?
          return nil unless persisted? && in_list?

          records = fixed_list_records
          normal_records = records.reject(&:fixed?).sort_by(&:current_position)
          index = normal_records.index { |item| fixed_same_record?(item, self) }
          return nil unless index

          free_slots = fixed_free_slots(normal_records.length, records.select(&:fixed?).map(&:current_position))
          if direction == :higher
            return nil unless index > 0
            target = free_slots[index - 1]
          else
            return nil unless index < free_slots.length - 1
            target = free_slots[index + 1]
          end
          return nil if target.nil?

          fixed_move_to(target)
        end

        def fixed_edge_move(edge)
          return fixed_move_to(current_position) if fixed?
          return nil unless in_list?

          records = fixed_list_records
          normal_records = records.reject(&:fixed?).sort_by(&:current_position)
          free_slots = fixed_free_slots(normal_records.length, records.select(&:fixed?).map(&:current_position))
          target = edge == :top ? free_slots.first : free_slots.last
          return nil if target.nil?

          fixed_move_to(target)
        end

        def fixed_same_record?(left, right)
          return false unless left.respond_to?(:id) && right.respond_to?(:id)

          left_id = left.id
          right_id = right.id
          return left.object_id == right.object_id if left_id.nil? && right_id.nil?

          left_id == right_id && left.class.base_class == right.class.base_class
        end

        def fixed_build_move_plan(target)
          existing = fixed_list_records
          existing_others = existing.reject { |item| fixed_same_record?(item, self) }
          self_included = existing.length != existing_others.length
          self_fixed = fixed?
          fixed_existing = existing_others.select(&:fixed?)

          if self_fixed && self_included
            return fixed_plan(existing_others, true, true, target, :unavailable,
                              :item_is_fixed, fixed_existing + [self])
          end

          anchors = fixed_existing.map { |item| item.current_position.to_i }
          if self_fixed
            if anchors.include?(target)
              return fixed_plan(existing_others, self_included, true, target, :unavailable,
                                :target_position_fixed, fixed_existing + [self])
            end
            anchors << target
          elsif anchors.include?(target)
            return fixed_plan(existing_others, self_included, false, target, :unavailable,
                              :target_position_fixed, fixed_existing)
          end

          if self_included && !self_fixed && target == fixed_self_position
            return fixed_plan(existing_others, true, false, target, :unchanged,
                              :same_position, fixed_existing)
          end

          total_after = existing_others.length + 1
          normal_others = existing_others.reject(&:fixed?)
          normal_count = total_after - anchors.length
          free_slots = fixed_free_slots(normal_count, anchors)

          normal_order = normal_others.sort_by(&:current_position)
          unless self_fixed
            index = fixed_insertion_index(target, free_slots)
            normal_order.insert([index, normal_order.length].min, self)
          end

          new_positions = {}
          existing_others.each { |item| new_positions[item] = item.current_position }
          normal_order.each_with_index { |item, index| new_positions[item] = free_slots[index] }
          new_positions[self] = target if self_fixed

          old_positions = {}
          existing_others.each { |item| old_positions[item] = item.current_position }
          old_positions[self] = self_included ? fixed_self_position : nil

          fixed_items = fixed_existing
          fixed_items += [self] if self_fixed

          {
            status: :moved,
            reason: nil,
            target: target,
            existing_others: existing_others,
            self_included: self_included,
            self_fixed: self_fixed,
            fixed_items: fixed_items,
            old_positions: old_positions,
            new_positions: new_positions,
            free_slots: free_slots,
            error: nil
          }
        end

        def fixed_plan(existing_others, self_included, self_fixed, target, status, reason, fixed_items, error = nil)
          old_positions = {}
          existing_others.each { |item| old_positions[item] = item.current_position }
          old_positions[self] = self_included ? fixed_self_position : nil

          {
            status: status,
            reason: reason,
            target: target,
            existing_others: existing_others,
            self_included: self_included,
            self_fixed: self_fixed,
            fixed_items: fixed_items,
            old_positions: old_positions,
            new_positions: old_positions.dup,
            free_slots: [],
            error: error
          }
        end

        def fixed_apply_plan(plan, raise_on_save: false)
          return fixed_build_result(plan) unless plan[:status] == :moved

          begin
            acts_as_list_class.transaction do
              fixed_with_suppression do
                changed_others = plan[:existing_others].select do |item|
                  !item.fixed? && plan[:old_positions][item] != plan[:new_positions][item]
                end

                all_positions = plan[:existing_others].map(&:current_position) +
                                plan[:new_positions].values
                temp_base = (all_positions.compact.map(&:to_i).max || 0) + TEMP_POSITION_GAP

                changed_others.each_with_index do |item, index|
                  item.update_columns(position_column => temp_base + index + 1)
                end

                if plan[:self_included] && !plan[:self_fixed] &&
                   plan[:old_positions][self] != plan[:new_positions][self]
                  update_columns(position_column => temp_base + changed_others.length + 1)
                end

                changed_others.each do |item|
                  item.update_columns(position_column => plan[:new_positions][item])
                end

                self[position_column] = plan[:new_positions][self]
                save!
              end
            end

            fixed_build_result(plan)
          rescue StandardError => error
            failed = plan.merge(status: :failed, reason: :write_failed, error: error)
            result = fixed_build_result(failed)
            @acts_as_list_last_fixed_move_result = result
            raise MoveFailed.new(result) if raise_on_save

            result
          end
        end

        def fixed_build_result(plan)
          final_records = plan[:existing_others] + [self]
          final_order = final_records.sort_by do |item|
            [plan[:new_positions][item] || acts_as_list_top, item.id.to_i]
          end

          original_records = plan[:existing_others] +
                             (plan[:self_included] ? [self] : [])
          original_order = original_records.sort_by do |item|
            [plan[:old_positions][item] || acts_as_list_top, item.id.to_i]
          end

          moved_items =
            if plan[:status] == :moved
              final_order.select do |item|
                plan[:old_positions][item] != plan[:new_positions][item]
              end
            else
              []
            end

          original_positions = {}
          original_records.each { |item| original_positions[fixed_position_key(item)] = plan[:old_positions][item] }

          final_positions = {}
          final_records.each { |item| final_positions[fixed_position_key(item)] = plan[:new_positions][item] }

          actions = moved_items.map do |item|
            MoveAction.new(
              target: item,
              action: :final,
              from: plan[:old_positions][item],
              to: plan[:new_positions][item]
            )
          end

          MoveResult.new(
            record: self,
            target_position: plan[:target],
            old_position: plan[:old_positions][self],
            final_position: plan[:new_positions][self],
            status: plan[:status],
            reason: plan[:reason],
            error: plan[:error],
            failed_action: plan[:error] ? actions.last : nil,
            actions: actions,
            moved_items: moved_items,
            fixed_items: plan[:fixed_items],
            original_positions: original_positions,
            final_positions: final_positions,
            original_order: original_order,
            final_order: final_order,
            fixed_positions: plan[:fixed_items].map(&:current_position)
          )
        end

        def fixed_position_key(item)
          id = item.id
          id.nil? ? item : id
        end

        # Reflows the remaining normal records after a fixed-aware removal or
        # destroy. Fixed records are never written.
        def fixed_reflow_remaining_list(exclude_self:)
          existing = fixed_list_records
          records = exclude_self ? existing.reject { |item| fixed_same_record?(item, self) } : existing
          fixed_records = records.select(&:fixed?)
          normal_records = records.reject(&:fixed?).sort_by(&:current_position)
          anchors = fixed_records.map(&:current_position)
          free_slots = fixed_free_slots(normal_records.length, anchors)

          fixed_with_suppression do
            changed = normal_records.select do |item|
              item.current_position != free_slots[normal_records.index(item)]
            end
            temp_base = (records.map { |item| item.current_position.to_i }.max || 0) + TEMP_POSITION_GAP
            if exclude_self && persisted? && !destroyed?
              update_columns(position_column => temp_base + changed.length + 1)
            end
            changed.each_with_index do |item, index|
              item.update_columns(position_column => temp_base + index + 1)
            end
            normal_records.each_with_index do |item, index|
              item.update_columns(position_column => free_slots[index]) if item.current_position != free_slots[index]
            end
          end
        end

        def fixed_remove_from_list
          existing = fixed_list_records
          existing_others = existing.reject { |item| fixed_same_record?(item, self) }
          fixed_records = existing_others.select(&:fixed?)
          normal_records = existing_others.reject(&:fixed?).sort_by(&:current_position)
          free_slots = fixed_free_slots(normal_records.length, fixed_records.map(&:current_position))

          acts_as_list_class.transaction do
            fixed_with_suppression do
              changed = normal_records.select do |item|
                item.current_position != free_slots[normal_records.index(item)]
              end
              temp_base = (existing.map { |item| item.current_position.to_i }.max || 0) + TEMP_POSITION_GAP
              update_columns(position_column => temp_base + changed.length + 1)
              changed.each_with_index do |item, index|
                item.update_columns(position_column => temp_base + index + 1)
              end
              normal_records.each_with_index do |item, index|
                item.update_columns(position_column => free_slots[index]) if item.current_position != free_slots[index]
              end
              self[position_column] = nil
              save!
            end
          end

          true
        end

        # Used by the before_update callback for direct +position=+ writes.
        def fixed_reflow_for_direct_update(target)
          existing = fixed_list_records
          existing_others = existing.reject { |item| fixed_same_record?(item, self) }
          fixed_records = existing_others.select(&:fixed?)
          normal_others = existing_others.reject(&:fixed?).sort_by(&:current_position)
          anchors = fixed_records.map(&:current_position)

          total_after = existing_others.length + 1
          free_slots = fixed_free_slots(total_after - anchors.length, anchors)
          index = fixed_insertion_index(target, free_slots)
          normal_order = normal_others.dup
          normal_order.insert([index, normal_order.length].min, self)

          new_positions = {}
          normal_order.each_with_index { |item, position_index| new_positions[item] = free_slots[position_index] }

          changed = normal_others.select do |item|
            item.current_position != new_positions[item]
          end

          @acts_as_list_fixed_write_suppressed = true
          temp_base = (existing.map { |item| item.current_position.to_i }.max || 0) + TEMP_POSITION_GAP
          update_columns(position_column => temp_base + changed.length + 1)
          changed.each_with_index do |item, position_index|
            item.update_columns(position_column => temp_base + position_index + 1)
          end
          changed.each do |item|
            item.update_columns(position_column => new_positions[item])
          end
          self[position_column] = new_positions[self]
        end

        # Places a new record around existing fixed slots. Called from
        # before_create, so the new row is not yet in the database.
        def fixed_place_new_record!
          existing = fixed_list_records
          self_fixed = fixed?
          fixed_existing = existing.select(&:fixed?)
          anchors = fixed_existing.map(&:current_position)
          explicit = position_changed && current_position && !default_position?
          target = explicit ? current_position.to_i : nil

          if !explicit && add_new_at.nil?
            return true
          end

          total_after = existing.length + 1
          if target.nil?
            normal_count = total_after - anchors.length - (self_fixed ? 1 : 0)
            slots = fixed_free_slots(normal_count, anchors)
            target = add_new_at == :top ? slots.first : slots.last
            target ||= acts_as_list_top + total_after - 1
          end

          if self_fixed
            if anchors.include?(target)
              raise TargetPositionUnavailable.new(
                MoveResult.new(
                  record: self,
                  target_position: target,
                  old_position: nil,
                  final_position: nil,
                  status: :unavailable,
                  reason: :target_position_fixed,
                  moved_items: [],
                  fixed_items: fixed_existing + [self],
                  original_order: existing,
                  final_order: existing + [self]
                )
              )
            end
            anchors << target
          elsif anchors.include?(target)
            raise TargetPositionUnavailable.new(
              MoveResult.new(
                record: self,
                target_position: target,
                old_position: nil,
                final_position: nil,
                status: :unavailable,
                reason: :target_position_fixed,
                moved_items: [],
                fixed_items: fixed_existing,
                original_order: existing,
                final_order: existing + [self]
              )
            )
          end

          normal_count = total_after - anchors.length
          free_slots = fixed_free_slots(normal_count, anchors)
          normal_others = existing.reject(&:fixed?).sort_by(&:current_position)
          normal_order = normal_others.dup
          unless self_fixed
            index = fixed_insertion_index(target, free_slots)
            normal_order.insert([index, normal_order.length].min, self)
          end

          new_positions = {}
          normal_order.each_with_index { |item, index| new_positions[item] = free_slots[index] }
          new_positions[self] = target if self_fixed

          changed = normal_others.select do |item|
            item.current_position != new_positions[item]
          end

          @acts_as_list_fixed_write_suppressed = true
          temp_base = (existing.map { |item| item.current_position.to_i }.max || 0) + TEMP_POSITION_GAP
          changed.each_with_index do |item, index|
            item.update_columns(position_column => temp_base + index + 1)
          end
          changed.each do |item|
            item.update_columns(position_column => new_positions[item])
          end

          self[position_column] = new_positions[self]
          true
        end

        def self.resolve_column(klass, setting)
          column =
            case setting
            when Symbol, String
              setting.to_sym
            when true
              columns = (klass.column_names rescue [])
              %w[fixed locked pinned fixed_flag fixed_item is_fixed].find do |candidate|
                columns.include?(candidate)
              end&.to_sym
            when Hash
              value = setting[:column] || setting["column"] ||
                      setting[:attribute] || setting["attribute"] ||
                      setting[:flag] || setting["flag"]
              value && value.to_sym
            end

          return column if column.is_a?(Symbol) && setting.is_a?(Symbol)
          return column if column.is_a?(Symbol) && setting.is_a?(String)
          return column unless column

          columns = (klass.column_names rescue [])
          return column if columns.include?(column.to_s)

          (klass.attribute_method?(column) rescue false) ? column : nil
        end

        def self.fixed_record?(record, setting, klass)
          return false if setting.nil? || setting == false

          case setting
          when Symbol, String
            column = setting.to_sym
            return FixedPositionSupport.fixed_value?(record.read_attribute(column)) if klass.column_names.include?(column.to_s)

            false
          when true
            column = klass.acts_as_list_fixed_column
            unless column
              columns = (klass.column_names rescue [])
              column = %w[fixed locked pinned fixed_flag fixed_item is_fixed].find { |candidate| columns.include?(candidate) }&.to_sym
            end
            return FixedPositionSupport.fixed_value?(record.read_attribute(column)) if column

            if (klass.column_names rescue []).include?("fixed_position")
              !record.read_attribute(:fixed_position).nil?
            else
              false
            end
          when Hash
            positions = setting[:positions] || setting["positions"]
            ids = setting[:ids] || setting["ids"]
            column_value = setting[:column] || setting["column"] ||
                           setting[:attribute] || setting["attribute"] ||
                           setting[:flag] || setting["flag"]
            callable = setting[:callable] || setting["callable"] ||
                       setting[:predicate] || setting["predicate"]

            return FixedPositionSupport.fixed_value?(record.read_attribute(column_value.to_sym)) if column_value
            return FixedPositionSupport.call_fixed(callable, record) if callable
            return Array(positions).map(&:to_i).include?(record.current_position) if positions
            return Array(ids).include?(record.id) if ids

            false
          when Array
            setting.any? do |value|
              if value.respond_to?(:id)
                value.id == record.id
              else
                value == record.current_position || value == record.id
              end
            end
          when Integer
            setting == record.current_position || setting == record.id
          else
            if setting.respond_to?(:call)
              FixedPositionSupport.call_fixed(setting, record)
            else
              false
            end
          end
        end

        def self.call_fixed(callable, record)
          arity = callable.respond_to?(:arity) ? callable.arity : 0
          if arity.zero?
            record.instance_exec(&callable)
          elsif arity == 1
            callable.call(record)
          else
            callable.call(record, record.acts_as_list_class)
          end
        end

        def self.fixed_value?(value)
          return false if value.nil? || value == false
          return false if value == 0 || value == "0" || value == "false"

          true
        end
      end
    end
  end
end
