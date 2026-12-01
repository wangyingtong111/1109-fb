# frozen_string_literal: true

require "digest"

module ActiveRecord
  module Acts
    module List
      # Raised by the bang variants of the reorder API when a plan cannot be
      # applied.  The non-bang variants return a failed receipt instead.
      class ReorderConflictError < StandardError
        attr_reader :conflicts

        def initialize(conflicts, message = nil)
          @conflicts = Array(conflicts)
          super(message || (@conflicts.map(&:to_s).join("; ")))
        end
      end

      # Friendly aliases.  They all refer to the same exception class so callers
      # can rescue whichever name matches their vocabulary.
      ConflictError = ReorderConflictError
      DependencyConflict = ReorderConflictError
      DependencyConflictError = ReorderConflictError
      StaleReferenceError = ReorderConflictError
      ReorderConflictException = ReorderConflictError
      ReorderPlanConflict = ReorderConflictError

      class ReorderConflict
        attr_reader :reason, :category, :detail, :command_index,
                    :item_id, :item, :reference_id, :reference,
                    :original_position, :current_position, :expected_position,
                    :message, :cause

        def initialize(reason:, category: :dependency_conflict, detail: nil,
                       command_index: nil, item_id: nil, item: nil,
                       reference_id: nil, reference: nil,
                       original_position: nil, current_position: nil,
                       expected_position: nil, message: nil,
                       requires_reselection: nil, cause: nil)
          @reason = reason
          @category = category
          @detail = detail || reason
          @command_index = command_index
          @item_id = item_id
          @item = item
          @reference_id = reference_id
          @reference = reference
          @original_position = original_position
          @current_position = current_position
          @expected_position = expected_position
          @requires_reselection = requires_reselection
          @cause = cause
          @message = message || default_message
        end

        def code
          @reason
        end

        def kind
          @reason
        end

        def type
          @reason
        end

        def reasons
          [@category, @reason, @detail].compact.uniq
        end

        def dependency_conflict?
          @category == :dependency_conflict
        end

        def requires_reselection?
          return @requires_reselection unless @requires_reselection.nil?

          [:reference_moved, :reference_deleted, :reference_position_mismatch,
           :stale_reference, :stale_snapshot, :version_mismatch,
           :reference_moved_in_plan, :unknown_reference].include?(@reason)
        end

        def to_s
          @message
        end

        def to_h
          {
            reason: @reason,
            code: @reason,
            kind: @reason,
            category: @category,
            detail: @detail,
            reasons: reasons,
            command_index: @command_index,
            item_id: @item_id,
            item: @item,
            reference_id: @reference_id,
            reference: @reference,
            original_position: @original_position,
            current_position: @current_position,
            expected_position: @expected_position,
            requires_reselection: requires_reselection?,
            dependency_conflict: dependency_conflict?,
            message: @message
          }
        end

        def [](key)
          value = to_h[key.to_sym]
          value.nil? && respond_to?(key) ? public_send(key) : value
        end

        private

        def default_message
          if @reference_id
            "Reference #{@reference_id} no longer matches the original position " \
              "(#{@original_position.inspect} was submitted, #{@current_position.inspect} is current); " \
              "reselect the reference and submit the reorder plan again."
          else
            "The queue changed after its positions were read; reselect the references and submit the reorder plan again."
          end
        end
      end

      # One command in a reorder proposal.  Commands are kept in the order they
      # were supplied: that order is the documented execution order.
      class ReorderCommand
        attr_reader :index, :raw, :item, :item_id, :reference, :reference_id,
                    :reference_position, :placement, :expected_item_position,
                    :expected_reference_position, :original_item_entry,
                    :original_reference_entry, :from_index, :to_index,
                    :to_position, :status, :conflict

        ITEM_KEYS = [
          :item, :record, :mover, :moved, :move, :source, :item_id,
          :record_id, :moved_id, :mover_id, :id
        ].freeze
        ITEM_POSITION_KEYS = [
          :from_position, :old_position, :original_item_position, :item_position,
          :expected_item_position, :current_position, :observed_position,
          :moved_from, :from
        ].freeze
        REFERENCE_KEYS = [
          :reference, :anchor, :relative_to, :target, :relative, :ref
        ].freeze
        REFERENCE_POSITION_KEYS = [
          :reference_position, :anchor_position, :original_reference_position,
          :expected_reference_position, :reference_original_position,
          :observed_reference_position
        ].freeze
        PLACEMENT_KEYS = [:placement, :side, :relation, :where, :direction].freeze

        def initialize(index, raw)
          @index = index
          @raw = raw
          @status = :pending
        end

        def before?
          placement == :before
        end

        def after?
          placement == :after
        end

        def applied?
          status == :applied
        end

        def rejected?
          status == :rejected
        end

        def original_position
          original_reference_entry && original_reference_entry.position
        end

        def reference_original_position
          original_position
        end

        def applied_index=(value)
          @to_index = value
        end

        def applied_position=(value)
          @to_position = value
        end

        def applied!
          @status = :applied
        end

        def rejected_with!(conflict)
          @status = :rejected
          @conflict = conflict
        end

        def reset!
          @status = :pending
          @conflict = nil
          @to_index = nil
          @to_position = nil
          self
        end

        def to_h
          {
            index: @index,
            status: @status,
            item: @item,
            item_id: @item_id,
            reference: @reference,
            reference_id: @reference_id,
            reference_position: @reference_position,
            anchor_id: @reference_id,
            anchor_position: @reference_position,
            position: @reference_position,
            before_position: before? ? @reference_position : nil,
            after_position: after? ? @reference_position : nil,
            original_position: original_position,
            original_index: original_reference_entry && original_reference_entry.index,
            placement: @placement,
            before: before?,
            after: after?,
            from_position: @original_item_entry && @original_item_entry.position,
            item_position: @original_item_entry && @original_item_entry.position,
            from_index: @from_index,
            to_position: @to_position,
            to_index: @to_index,
            expected_item_position: @expected_item_position,
            expected_reference_position: @expected_reference_position,
            conflict: @conflict && @conflict.to_h
          }
        end

        def [](key)
          value = to_h[key.to_sym]
          value.nil? && respond_to?(key) ? public_send(key) : value
        end

        protected

        attr_writer :item, :item_id, :reference, :reference_id,
                    :reference_position, :placement, :expected_item_position,
                    :expected_reference_position, :original_item_entry,
                    :original_reference_entry, :from_index

        public

        # Used by ReorderPlan to fill in the command after the queue snapshot is
        # known.  Keeping this at the bottom makes the read-only API above easy
        # to scan.
        def resolve!(attributes)
          attributes.each { |key, value| send("#{key}=", value) }
          self
        end
      end

      # Pairs a record with the position it had in the snapshot submitted by the
      # caller.  Position and index are deliberately kept separate: position is
      # the literal database value, index is its offset in the original order.
      class ReorderEntry
        attr_reader :record, :id, :position, :index

        def initialize(record, id, position, index)
          @record = record
          @id = id
          @position = position
          @index = index
        end

        def to_h
          { id: @id, position: @position, index: @index, record: @record }
        end

        def [](key)
          to_h[key.to_sym]
        end
      end

      class ReorderReceipt
        attr_reader :plan, :conflicts, :commands, :original_entries,
                    :final_entries, :positions, :original_positions,
                    :base_version, :version, :error

        def initialize(plan:, conflicts: [], commands: [], original_entries: [],
                       final_entries: nil, positions: {}, original_positions: {},
                       base_version: nil, version: nil, error: nil)
          @plan = plan
          @conflicts = Array(conflicts)
          @commands = Array(commands)
          @original_entries = Array(original_entries)
          @final_entries = final_entries
          @positions = positions || {}
          @original_positions = original_positions || {}
          @base_version = base_version
          @version = version
          @error = error
        end

        def success?
          @error.nil? && @conflicts.empty? && !@final_entries.nil?
        end

        alias applied? success?
        alias ok? success?
        alias success applied?
        alias applied applied?
        alias ok ok?

        def failure?
          !success?
        end

        alias failed? failure?
        alias failed failure?

        def conflict?
          failure?
        end

        alias conflict conflict?

        def dependency_conflict?
          @conflicts.any?(&:dependency_conflict?)
        end

        def errors
          @conflicts.empty? && @error ? [@error] : @conflicts
        end

        alias moves commands
        alias moved commands
        alias operations commands
        alias command_receipts commands

        def applied_commands
          @commands.select(&:applied?)
        end

        alias applied_moves applied_commands

        def rejected_commands
          @commands.select(&:rejected?)
        end

        alias rejected_moves rejected_commands

        def reselect?
          @conflicts.any?(&:requires_reselection?)
        end

        alias requires_reselection? reselect?

        def status
          return :applied if success?
          return :failed if @error
          :conflict
        end

        def order
          @final_entries ? @final_entries.map(&:record) : original_order
        end

        alias final_order order
        alias items order
        alias records order
        alias result order

        def original_order
          @original_entries.map(&:record)
        end

        alias initial_order original_order

        def ids
          order.map(&:id)
        end

        alias item_ids ids
        alias final_ids ids
        alias order_ids ids
        alias final_order_ids ids

        def original_ids
          original_order.map(&:id)
        end

        def position_of(item_or_id)
          key = extract_id(item_or_id)
          return @positions[key] if @positions.key?(key)

          entry = @final_entries && @final_entries.find { |candidate| entry_id(candidate) == key }
          entry && entry.position
        end

        def original_position_of(item_or_id)
          key = extract_id(item_or_id)
          return @original_positions[key] if @original_positions.key?(key)

          entry = @original_entries.find { |candidate| entry_id(candidate) == key }
          entry && entry.position
        end

        def entry_for(item_or_id)
          key = extract_id(item_or_id)
          @original_entries.find { |entry| entry_id(entry) == key }
        end

        def to_h
          {
            success: success?,
            applied: applied?,
            ok: ok?,
            failure: failure?,
            conflict: conflict?,
            status: status,
            conflicts: @conflicts.map(&:to_h),
            errors: errors.map { |error| error.respond_to?(:to_h) ? error.to_h : error },
            commands: @commands.map { |command| command.respond_to?(:to_h) ? command.to_h : command },
            order: order,
            final_order: order,
            items: order,
            ids: ids,
            order_ids: ids,
            final_ids: ids,
            positions: @positions,
            original_order: original_order,
            initial_order: original_order,
            original_ids: original_ids,
            original_positions: @original_positions,
            original_entries: @original_entries.map(&:to_h),
            final_entries: @final_entries && @final_entries.map(&:to_h),
            base_version: @base_version,
            version: @version,
            error: @error && @error.message,
            error_object: @error
          }
        end

        def [](key)
          value = to_h[key.to_sym]
          value.nil? && respond_to?(key) ? public_send(key) : value
        end

        def to_s
          if success?
            "Reorder plan applied; order: #{ids.inspect}"
          elsif @error
            "Reorder plan failed: #{@error}"
          else
            "Reorder plan rejected: #{@conflicts.map(&:to_s).join("; ")}"
          end
        end

        def ==(other)
          if other.is_a?(Array)
            order == other || ids == other
          elsif other.is_a?(Hash)
            to_h == other
          else
            super
          end
        end

        def to_a
          order
        end

        def to_ary
          order
        end

        private

        def entry_id(entry)
          entry.respond_to?(:id) ? entry.id : entry
        end

        def extract_id(item_or_id)
          return item_or_id.id if item_or_id.respond_to?(:id) && !item_or_id.is_a?(Hash)
          return item_or_id[:id] || item_or_id["id"] if item_or_id.is_a?(Hash)

          item_or_id
        end
      end

      # A proposal is evaluated against the order that existed when it was
      # created (or against an explicitly supplied snapshot).  Applying it is a
      # single transaction: either every command is applied or none is.
      class ReorderPlan
        COMMAND_CONTAINER_KEYS = [
          :commands, :moves, :operations, :instructions, :plan, :proposal,
          :reorder, :drag_commands, :changes
        ].freeze
        SNAPSHOT_KEYS = [
          :snapshot, :original_snapshot, :base_snapshot, :original_order,
          :initial_order, :original_positions, :base_positions,
          :positions_snapshot
        ].freeze
        VERSION_KEYS = [
          :version, :base_version, :expected_version, :snapshot_version
        ].freeze
        SCOPE_KEYS = [:scope, :queue, :within, :list].freeze

        attr_reader :model, :commands, :original_entries, :relation,
                    :base_version, :scope, :options

        def initialize(model, source = nil, **options)
          @model = model
          @options = symbolize_keys(options)
          @source = source
          extract_container_options
          @scope = fetch_option(SCOPE_KEYS)
          @explicit_snapshot = fetch_option(SNAPSHOT_KEYS, nil, true)
          @version_option = fetch_option(VERSION_KEYS, nil, true)
          @commands_raw = extract_commands(source)
          @resolved_records = []
          @setup_conflicts = []
          @position_column = model.acts_as_list_options[:column].to_s
          @top = model.acts_as_list_top
          resolve_records!
          @relation = build_relation
          @original_entries = build_original_entries
          @commands = @commands_raw.each_with_index.map do |raw, index|
            build_command(index, raw)
          end
          @base_version = @version_option || version_for(@original_entries)
          detect_duplicate_movers!
        end

        def position_column
          @position_column
        end

        def top
          @top
        end

        def original_order
          @original_entries.map(&:record)
        end

        def original_ids
          @original_entries.map(&:id)
        end

        def original_positions
          @original_entries.each_with_object({}) do |entry, positions|
            positions[entry.id] = entry.position
          end
        end

        def snapshot
          @original_entries.map(&:to_h)
        end

        def receipt
          @receipt ||= ReorderReceipt.new(
            plan: self,
            commands: command_receipts,
            original_entries: @original_entries,
            original_positions: original_positions,
            base_version: @base_version
          )
        end

        def validate
          build_conflicts(load_current_entries)
        end

        alias conflicts validate

        def valid?
          validate.empty?
        end

        def apply(raise_on_conflict: false)
          conflicts = nil
          result = nil

          begin
            @model.transaction do
              current_entries = load_current_entries(lock: true)
              conflicts = build_conflicts(current_entries)

              if conflicts.any?
                command_receipts.each do |command|
                  matching = conflicts.find { |conflict| conflict.command_index == command.index }
                  command.rejected_with!(matching) if matching
                end
                result = failure_receipt(conflicts)
                raise ReorderConflictError.new(conflicts) if raise_on_conflict
                next result
              end

              final_records = compute_final_order(current_entries)
              if final_records.nil?
                result = failure_receipt(@last_compute_conflicts)
                raise ReorderConflictError.new(@last_compute_conflicts) if raise_on_conflict
                next result
              end

              write_positions!(final_records, current_entries)
              result = success_receipt(final_records)
            end
          rescue ReorderConflictError => error
            result = failure_receipt(error.conflicts)
            raise if raise_on_conflict
          rescue StandardError => error
            conflict = ReorderConflict.new(
              reason: :write_failed,
              category: :submission_failure,
              detail: :write_failed,
              item: nil,
              item_id: nil,
              message: "Reorder plan could not be written atomically: #{error.message}",
              requires_reselection: false,
              cause: error
            )
            result = failure_receipt([conflict], error)
            raise if raise_on_conflict
          end

          @receipt = result
        end

        def apply!(raise_on_conflict: true)
          apply(raise_on_conflict: raise_on_conflict)
        end

        alias commit apply
        alias commit! apply!
        alias call apply
        alias save apply
        alias save! apply!

        def to_h
          {
            scope: @scope,
            position_column: @position_column,
            top: @top,
            original_order: original_order,
            original_ids: original_ids,
            original_positions: original_positions,
            base_version: @base_version,
            commands: @commands.map(&:to_h),
            snapshot: snapshot
          }
        end

        def [](key)
          to_h[key.to_sym]
        end

        private

        def extract_container_options
          return unless @source.is_a?(Hash)

          hash = symbolize_keys(@source)
          container_key = COMMAND_CONTAINER_KEYS.find { |key| hash.key?(key) }
          return unless container_key

          @source = hash[container_key]
          SNAPSHOT_KEYS.each do |key|
            @options[key] = hash[key] if hash.key?(key) && !@options.key?(key)
          end
          VERSION_KEYS.each do |key|
            @options[key] = hash[key] if hash.key?(key) && !@options.key?(key)
          end
          SCOPE_KEYS.each do |key|
            @options[key] = hash[key] if hash.key?(key) && !@options.key?(key)
          end
        end

        def fetch_option(keys, default = nil, allow_false = false)
          keys.each do |key|
            if @options.key?(key)
              value = @options[key]
              return value unless value.nil? && !allow_false
            end
          end
          default
        end

        def extract_commands(source)
          value = source

          if value.nil?
            container_key = COMMAND_CONTAINER_KEYS.find { |key| @options.key?(key) }
            value = container_key && @options[container_key]
          end

          return [] if value.nil?

          if value.is_a?(Hash)
            hash = symbolize_keys(value)
            container_key = COMMAND_CONTAINER_KEYS.find { |key| hash.key?(key) }
            return extract_commands(hash[container_key]) if container_key
            return [hash] if command_hash?(hash)

            return hash.map do |item, target|
              if target.is_a?(Hash)
                symbolize_keys(target).merge(item: item)
              elsif target.is_a?(ActiveRecord::Base)
                { item: item, before: target }
              else
                { item: item, before_position: target }
              end
            end
          end

          if value.is_a?(Array)
            return value.map { |command| normalize_command(command) }
          end

          if value.respond_to?(:to_a) && !value.is_a?(String)
            return value.to_a.map { |command| normalize_command(command) }
          end

          [normalize_command(value)]
        end

        def normalize_command(command)
          case command
          when Hash
            symbolize_keys(command)
          when Array
            if command.length >= 3
              {
                item: command[0],
                reference: command[1],
                placement: command[2]
              }
            elsif command.length == 2
              second = command[1]
              if second.is_a?(Hash)
                symbolize_keys(second).merge(item: command[0])
              elsif second.is_a?(Symbol) && [:before, :after].include?(second)
                raise ArgumentError, "reorder command is missing a reference"
              else
                { item: command[0], before: second }
              end
            else
              raise ArgumentError, "reorder command must contain at least an item and a reference"
            end
          else
            if command.respond_to?(:to_h)
              symbolize_keys(command.to_h)
            else
              raise ArgumentError, "unsupported reorder command: #{command.inspect}"
            end
          end
        end

        def command_hash?(hash)
          keys = hash.keys.map(&:to_sym)
          (ReorderCommand::ITEM_KEYS & keys).any? ||
            (ReorderCommand::REFERENCE_KEYS & keys).any? ||
            (ReorderCommand::PLACEMENT_KEYS & keys).any? ||
            [:before, :after, :before_id, :after_id, :before_position,
             :after_position, :position, :at, :to, :insert_at,
             :original_position, :top, :bottom].any? { |key| keys.include?(key) }
        end

        def resolve_records!
          @commands_raw.each do |raw|
            next unless raw.is_a?(Hash)

            item_value = fetch_any(raw, ReorderCommand::ITEM_KEYS)
            item_value = fetch_any(symbolize_keys(item_value), [:id, :item_id, :record_id]) if item_value.is_a?(Hash)
            record = resolve_record(item_value)
            @resolved_records << record if record

            reference_value, = extract_reference_values(raw)
            reference_value = fetch_any(symbolize_keys(reference_value), [:id, :item_id, :record_id]) if reference_value.is_a?(Hash)
            record = resolve_record(reference_value)
            @resolved_records << record if record
          end

          if @explicit_snapshot
            snapshot_ids(@explicit_snapshot).each do |id|
              record = resolve_record(id)
              @resolved_records << record if record
            end
          end

          @resolved_records.compact!
          @resolved_records.uniq! { |record| record_key(record) }
        end

        def build_relation
          explicit_scope = @scope

          if explicit_scope.is_a?(ActiveRecord::Relation)
            return explicit_scope
          end

          if explicit_scope.is_a?(Hash)
            return scoped_relation.where(explicit_scope)
          end

          representative = explicit_scope if explicit_scope.is_a?(ActiveRecord::Base)
          representative ||= @resolved_records.first

          if representative && representative.respond_to?(:acts_as_list_list, true)
            relation = representative.send(:acts_as_list_list)
            return relation if relation
          end

          case explicit_scope
          when String
            scoped_relation.where(explicit_scope)
          when Array
            scoped_relation.where(*explicit_scope)
          else
            scoped_relation
          end
        rescue StandardError => error
          @setup_conflicts << ReorderConflict.new(
            reason: :invalid_scope,
            category: :submission_failure,
            detail: :invalid_scope,
            message: "Could not determine the list scope: #{error.message}",
            requires_reselection: false
          )
          nil
        end

        def scoped_relation
          relation = @model.default_scoped
          relation = relation.unscope(:select, :where) if relation.respond_to?(:unscope)
          relation
        end

        def build_original_entries
          if @explicit_snapshot
            entries_from_snapshot(@explicit_snapshot)
          elsif @relation
            load_current_entries(@relation)
          else
            []
          end
        end

        def entries_from_snapshot(snapshot)
          entries = []

          if snapshot.is_a?(Hash) && !snapshot.key?(:order) && !snapshot.key?("order") &&
             !snapshot.key?(:positions) && !snapshot.key?("positions")
            pairs = snapshot.map { |id, position| [id, position] }
            pairs.sort_by! { |id, position| [position.to_i, record_key(id).to_s] }
            pairs.each_with_index do |(id, position), index|
              entries << build_entry(id, position, index)
            end
            return entries
          end

          if snapshot.is_a?(Hash)
            hash = symbolize_keys(snapshot)
            order = hash[:order] || hash[:items] || hash[:ids]
            positions = hash[:positions] || hash[:original_positions] || hash[:base_positions]
            return entries_from_snapshot(order) if positions.nil? && order
            return entries_from_snapshot(positions) if order.nil? && positions

            order = Array(order)
            order.each_with_index do |id, index|
              position = positions[id] || positions[id.to_s] || @top + index
              entries << build_entry(id, position, index)
            end
            return entries
          end

          Array(snapshot).each_with_index do |element, index|
            id = nil
            position = nil

            case element
            when Hash
              hash = symbolize_keys(element)
              id = hash[:id] || hash[:item_id] || hash[:record_id]
              position = hash[:position] || hash[:original_position]
            when Array
              id = element[0]
              position = element[1]
            else
              id = element.respond_to?(:id) ? element.id : element
              position = element.send(@position_column) if element.respond_to?(@position_column)
            end

            position = @top + index if position.nil?
            entries << build_entry(id, position, index)
          end

          entries
        end

        def build_entry(id_or_record, position, index)
          record = id_or_record.is_a?(ActiveRecord::Base) ? id_or_record : resolve_record(id_or_record)
          id = id_or_record.is_a?(ActiveRecord::Base) ? id_or_record.id : id_or_record
          ReorderEntry.new(record, id, position, index)
        end

        def load_current_entries(relation = @relation, lock: false)
          return [] unless relation

          relation = relation.lock if lock && relation.respond_to?(:lock)
          records = relation.to_a
          records = records.select do |record|
            !record.send(@position_column).nil?
          end
          records.sort_by! do |record|
            [record.send(@position_column).to_i, record_key(record).to_s]
          end
          records.each_with_index.map do |record, index|
            ReorderEntry.new(record, record.id, record.send(@position_column), index)
          end
        rescue StandardError
          raise if lock

          []
        end

        def build_command(index, raw)
          hash = normalize_command(raw)
          command = ReorderCommand.new(index, raw)

          item_value = fetch_any(hash, ReorderCommand::ITEM_KEYS)
          item_hash = item_value.is_a?(Hash) ? symbolize_keys(item_value) : nil
          item_value = fetch_any(item_hash, [:id, :item_id, :record_id]) if item_hash
          item = resolve_record(item_value)
          item_id = item ? item.id : item_value
          expected_item_position = fetch_any(hash, ReorderCommand::ITEM_POSITION_KEYS)
          expected_item_position ||= fetch_any(item_hash, ReorderCommand::ITEM_POSITION_KEYS) if item_hash

          if item_id.nil? && expected_item_position
            item_entry = entry_at_position(expected_item_position)
            if item_entry
              item_id = item_entry.id
              item = item_entry.record || resolve_record(item_entry.id)
            end
          end

          reference_value, reference_position, placement = extract_reference_values(hash)
          reference_hash = reference_value.is_a?(Hash) ? symbolize_keys(reference_value) : nil
          reference_value = fetch_any(reference_hash, [:id, :item_id, :record_id]) if reference_hash
          reference_position ||= fetch_any(reference_hash, ReorderCommand::REFERENCE_POSITION_KEYS) if reference_hash

          reference = nil
          original_reference_entry = nil

          if [:top, "top"].include?(reference_value) && @original_entries.any?
            placement = :before
            reference_value = nil
            original_reference_entry = @original_entries.first
            reference_position = original_reference_entry.position
          elsif [:bottom, "bottom"].include?(reference_value) && @original_entries.any?
            placement = :after
            reference_value = nil
            original_reference_entry = @original_entries.last
            reference_position = original_reference_entry.position
          end

          if reference_position
            original_reference_entry = entry_at_position(reference_position)
            if original_reference_entry
              reference = original_reference_entry.record
              reference = resolve_record(original_reference_entry.id) unless reference
            end
          end

          if reference.nil? && reference_value
            reference = resolve_record(reference_value)
            original_reference_entry = entry_for_id(reference_value)
            original_reference_entry ||= entry_for_record(reference)

            if original_reference_entry.nil? && reference.nil? && integerish?(reference_value)
              original_reference_entry = entry_at_position(reference_value)
              if original_reference_entry
                reference_position = reference_value
                reference = original_reference_entry.record ||
                            resolve_record(original_reference_entry.id)
              end
            end
          end

          reference_id = reference ? reference.id :
                         (original_reference_entry && original_reference_entry.id) ||
                         reference_value

          expected_reference_position = fetch_any(hash, ReorderCommand::REFERENCE_POSITION_KEYS)
          expected_reference_position ||= reference_position
          expected_reference_position ||= fetch_any(hash, [:original_position]) if reference_id

          original_item_entry = entry_for_id(item_id)
          original_item_entry ||= entry_for_record(item) if item

          command.resolve!(
            item: item,
            item_id: item_id,
            reference: reference,
            reference_id: reference_id,
            reference_position: reference_position || expected_reference_position,
            placement: placement,
            expected_item_position: expected_item_position,
            expected_reference_position: expected_reference_position,
            original_item_entry: original_item_entry,
            original_reference_entry: original_reference_entry,
            from_index: original_item_entry && original_item_entry.index
          )

          command
        end

        def extract_reference_values(hash)
          placement = nil
          reference_value = nil
          reference_position = nil

          if hash.key?(:before_position)
            placement = :before
            reference_position = hash[:before_position]
          elsif hash.key?(:after_position)
            placement = :after
            reference_position = hash[:after_position]
          elsif hash.key?(:before_id)
            placement = :before
            reference_value = hash[:before_id]
          elsif hash.key?(:after_id)
            placement = :after
            reference_value = hash[:after_id]
          elsif hash.key?(:before_item)
            placement = :before
            reference_value = hash[:before_item]
          elsif hash.key?(:after_item)
            placement = :after
            reference_value = hash[:after_item]
          elsif hash.key?(:before)
            placement = :before
            reference_value = hash[:before]
          elsif hash.key?(:after)
            placement = :after
            reference_value = hash[:after]
          elsif hash.key?(:top)
            placement = :before
            reference_value = :top
          elsif hash.key?(:bottom) || hash.key?(:to_bottom)
            placement = :after
            reference_value = :bottom
          end

          if reference_value.nil? && reference_position.nil?
            reference_value = fetch_any(hash, ReorderCommand::REFERENCE_KEYS)
            placement ||= fetch_any(hash, ReorderCommand::PLACEMENT_KEYS) || :before
            if [:before, :after].include?(hash[:position])
              placement = hash[:position]
            end

            if reference_value.is_a?(Hash)
              nested = symbolize_keys(reference_value)
              reference_position = fetch_any(nested, ReorderCommand::REFERENCE_POSITION_KEYS)
              reference_value = fetch_any(nested, [:id, :item_id, :record_id]) if reference_position.nil?
            end
          end

          if reference_value.nil? && reference_position.nil?
            position_key = [:position, :at, :to, :insert_at, :target_position,
                            :original_position].find { |key| hash.key?(key) }
            reference_position = hash[position_key] if position_key
            placement ||= :before
          end

          placement ||= :before

          [reference_value, reference_position, placement.to_sym]
        end

        def detect_duplicate_movers!
          seen = {}
          @commands.each do |command|
            key = command.item_id || (command.item && command.item.id)
            next if key.nil?

            if seen.key?(key)
              @setup_conflicts << ReorderConflict.new(
                reason: :duplicate_item,
                detail: :duplicate_item,
                command_index: command.index,
                item_id: key,
                item: command.item,
                message: "Item #{key.inspect} appears in more than one reorder command.",
                requires_reselection: false
              )
            else
              seen[key] = command.index
            end
          end
        end

        def build_conflicts(current_entries)
          conflicts = @setup_conflicts.dup
          current_by_id = current_entries.each_with_object({}) do |entry, hash|
            hash[record_key(entry.id)] = entry
          end
          original_by_id = @original_entries.each_with_object({}) do |entry, hash|
            hash[record_key(entry.id)] = entry
          end
          moving_keys = @commands.each_with_object({}) do |command, hash|
            key = command.item_id || (command.item && command.item.id)
            hash[record_key(key)] = command if key
          end
          snapshot_changed = snapshot_signature(@original_entries) !=
                             snapshot_signature(current_entries)

          if @version_option && @version_option.to_s != version_for(current_entries)
            conflicts << ReorderConflict.new(
              reason: :stale_snapshot,
              detail: :version_mismatch,
              message: "The queue version changed after it was read; reselect the references and submit the reorder plan again.",
              requires_reselection: true
            )
            snapshot_changed = true
          end

          @commands.each do |command|
            conflicts.concat(command_conflicts(
              command,
              current_by_id: current_by_id,
              original_by_id: original_by_id,
              moving_keys: moving_keys
            ))
          end

          if snapshot_changed && conflicts.none?(&:requires_reselection?)
            conflicts << ReorderConflict.new(
              reason: :stale_snapshot,
              detail: :snapshot_changed,
              message: "The queue changed after its positions were read; reselect the references and submit the reorder plan again.",
              requires_reselection: true
            )
          end

          deduplicate_conflicts(conflicts)
        end

        def command_conflicts(command, current_by_id:, original_by_id:, moving_keys:)
          conflicts = []
          item_key = record_key(command.item_id || (command.item && command.item.id))
          reference_key = record_key(command.reference_id)
          original_item = original_by_id[item_key]
          original_reference = original_by_id[reference_key]
          current_item = current_by_id[item_key]
          current_reference = current_by_id[reference_key]

          if command.item_id.nil? && command.item.nil?
            conflicts << conflict_for(
              command,
              reason: :missing_item,
              message: "Reorder command #{command.index} does not identify the item to move.",
              requires_reselection: true
            )
          elsif original_item.nil?
            current_in_other_scope = resolve_record(command.item_id)
            conflicts << conflict_for(
              command,
              reason: current_in_other_scope ? :scope_mismatch : :item_not_in_snapshot,
              current_position: current_in_other_scope && current_in_other_scope.send(@position_column),
              message: "Item #{command.item_id.inspect} was not part of the original queue snapshot; reselect the item.",
              requires_reselection: true
            )
          elsif current_item.nil?
            conflicts << conflict_for(
              command,
              reason: :item_deleted,
              original_position: original_item.position,
              message: "Item #{command.item_id.inspect} was deleted after the queue was read; reselect the item.",
              requires_reselection: true
            )
          elsif command.expected_item_position &&
                command.expected_item_position.to_i != original_item.position.to_i
            conflicts << conflict_for(
              command,
              reason: :item_moved,
              original_position: original_item.position,
              current_position: current_item.position,
              expected_position: command.expected_item_position,
              message: "Item #{command.item_id.inspect} was submitted at original position " \
                       "#{command.expected_item_position.inspect}, but the original snapshot has " \
                       "#{original_item.position.inspect}; reselect the item.",
              requires_reselection: true
            )
          end

          if command.reference_id.nil? && command.reference_position.nil?
            conflicts << conflict_for(
              command,
              reason: :missing_reference,
              message: "Reorder command #{command.index} does not identify a reference item.",
              requires_reselection: true
            )
          elsif original_reference.nil?
            current_in_other_scope = resolve_record(command.reference_id)
            conflicts << conflict_for(
              command,
              reason: current_in_other_scope ? :scope_mismatch : :unknown_reference,
              current_position: current_in_other_scope && current_in_other_scope.send(@position_column),
              message: "Reference #{command.reference_id.inspect} is not part of the original queue snapshot; reselect the reference.",
              requires_reselection: true
            )
          elsif current_reference.nil?
            conflicts << conflict_for(
              command,
              reason: :reference_deleted,
              reference: command.reference,
              original_position: original_reference.position,
              message: "Reference #{command.reference_id.inspect} was deleted after the queue was read; reselect the reference.",
              requires_reselection: true
            )
          else
            if command.expected_reference_position &&
               command.expected_reference_position.to_i != original_reference.position.to_i
              conflicts << conflict_for(
                command,
                reason: :reference_position_mismatch,
                reference: command.reference,
                original_position: original_reference.position,
                current_position: current_reference.position,
                expected_position: command.expected_reference_position,
                message: "Reference #{command.reference_id.inspect} was submitted at original position " \
                         "#{command.expected_reference_position.inspect}, but the original snapshot has " \
                         "#{original_reference.position.inspect}; reselect the reference.",
                requires_reselection: true
              )
            end

            if current_reference.position.to_i != original_reference.position.to_i
              conflicts << conflict_for(
                command,
                reason: :reference_moved,
                reference: command.reference,
                original_position: original_reference.position,
                current_position: current_reference.position,
                message: "Reference #{command.reference_id.inspect} moved from original position " \
                         "#{original_reference.position.inspect} to #{current_reference.position.inspect}; " \
                         "reselect the reference and submit the reorder plan again.",
                requires_reselection: true
              )
            end
          end

          if command.reference_id && moving_keys[reference_key] &&
             moving_keys[reference_key] != command &&
             !@options[:allow_moved_references]
            conflicts << conflict_for(
              command,
              reason: :reference_moved_in_plan,
              reference: command.reference,
              original_position: command.original_position,
              message: "Reference #{command.reference_id.inspect} is also moved by this reorder plan; " \
                       "a reference may not be moved by the same plan that depends on it.",
              requires_reselection: true
            )
          end

          if command.item_id && command.reference_id &&
             record_key(command.item_id) == record_key(command.reference_id)
            conflicts << conflict_for(
              command,
              reason: :self_reference,
              reference: command.reference,
              original_position: command.original_position,
              message: "Item #{command.item_id.inspect} cannot be moved relative to itself.",
              requires_reselection: true
            )
          end

          conflicts
        end

        def conflict_for(command, reason:, message:, reference: command.reference,
                         original_position: command.original_position,
                         current_position: nil, expected_position: nil,
                         requires_reselection: false)
          ReorderConflict.new(
            reason: reason,
            detail: reason,
            command_index: command.index,
            item_id: command.item_id,
            item: command.item,
            reference_id: command.reference_id,
            reference: reference,
            original_position: original_position,
            current_position: current_position,
            expected_position: expected_position,
            message: message,
            requires_reselection: requires_reselection
          )
        end

        def deduplicate_conflicts(conflicts)
          seen = {}
          conflicts.select do |conflict|
            key = [conflict.reason, conflict.command_index,
                   record_key(conflict.item_id), record_key(conflict.reference_id),
                   conflict.original_position, conflict.current_position,
                   conflict.expected_position]
            next false if seen.key?(key)

            seen[key] = true
          end
        end

        def compute_final_order(current_entries)
          current_by_id = current_entries.each_with_object({}) do |entry, hash|
            hash[record_key(entry.id)] = entry
          end
          working = @original_entries.map do |entry|
            current_entry = current_by_id[record_key(entry.id)]
            current_entry && current_entry.record
          end

          if working.any?(&:nil?)
            @last_compute_conflicts = [ReorderConflict.new(
              reason: :item_deleted,
              detail: :item_deleted,
              message: "The queue no longer contains every item from the original snapshot.",
              requires_reselection: true
            )]
            return nil
          end

          @last_compute_conflicts = []

          @commands.each do |command|
            item_index = working.index { |record| record_key(record.id) == record_key(command.item_id) }
            if item_index.nil?
              @last_compute_conflicts << conflict_for(
                command,
                reason: :item_not_in_snapshot,
                message: "Item #{command.item_id.inspect} is not in the queue being reordered.",
                requires_reselection: true
              )
              next
            end

            item = working.delete_at(item_index)
            reference_key = record_key(command.reference_id)
            reference_index = working.index { |record| record_key(record.id) == reference_key }

            if reference_index.nil?
              @last_compute_conflicts << conflict_for(
                command,
                reason: :unknown_reference,
                message: "Reference #{command.reference_id.inspect} is not in the queue being reordered.",
                requires_reselection: true
              )
              working.insert([item_index, working.length].min, item)
              next
            end

            insertion_index = command.before? ? reference_index : reference_index + 1
            working.insert(insertion_index, item)
          end

          return nil if @last_compute_conflicts.any?

          working
        end

        def write_positions!(final_records, current_entries)
          current_positions = current_entries.each_with_object({}) do |entry, hash|
            hash[record_key(entry.id)] = entry.position
          end
          updates = []

          final_records.each_with_index do |record, index|
            new_position = @top + index
            old_position = current_positions[record_key(record.id)]
            next if old_position.to_i == new_position.to_i

            updates << [record, old_position, new_position, index]
          end

          return if updates.empty?

          global_max = begin
            @model.unscoped.maximum(@position_column).to_i
          rescue StandardError
            current_positions.values.map(&:to_i).max.to_i
          end
          temporary_base = [global_max, @top + final_records.length,
                            current_positions.values.map(&:to_i).max.to_i].max + 1

          updates.each_with_index do |(record, _old_position, _new_position, _index), offset|
            record.update_columns(@position_column => temporary_base + offset)
          end

          updates.each do |(record, _old_position, new_position, index)|
            attributes = { @position_column => new_position }
            if touch_on_update?
              touch_attributes(record).each { |key, value| attributes[key] = value }
            end
            record.update_columns(attributes)
            command = @commands.find do |candidate|
              record_key(candidate.item_id) == record_key(record.id)
            end
            if command
              command.applied_index = index
              command.applied_position = new_position
              command.applied!
            end
          end

          @commands.each do |command|
            next if command.applied?
            next if updates.any? { |(record, _, _, _)| record_key(record.id) == record_key(command.item_id) }

            index = final_records.index { |record| record_key(record.id) == record_key(command.item_id) }
            command.applied_index = index
            command.applied_position = index && (@top + index)
            command.applied!
          end
        end

        def touch_on_update?
          option = @model.acts_as_list_options[:touch_on_update]
          option.nil? ? true : option
        end

        def touch_attributes(record)
          return {} unless record.class.column_names.include?("updated_at")

          now = if record.respond_to?(:current_time_from_proper_timezone, true)
                  record.send(:current_time_from_proper_timezone)
                else
                  Time.now
                end
          attributes = { "updated_at" => now }
          if record.respond_to?(:timestamp_attributes_for_update_in_model, true)
            record.send(:timestamp_attributes_for_update_in_model).each do |attribute|
              attributes[attribute] = now
            end
          end
          attributes
        rescue StandardError
          { "updated_at" => Time.now }
        end

        def success_receipt(final_records)
          final_entries = final_records.each_with_index.map do |record, index|
            ReorderEntry.new(record, record.id, record.send(@position_column), index)
          end
          positions = final_entries.each_with_object({}) do |entry, hash|
            hash[entry.id] = entry.position
          end
          finalize_command_receipts(final_entries)

          ReorderReceipt.new(
            plan: self,
            commands: command_receipts,
            original_entries: @original_entries,
            final_entries: final_entries,
            positions: positions,
            original_positions: original_positions,
            base_version: @base_version,
            version: version_for(final_entries)
          )
        end

        def failure_receipt(conflicts, error = nil)
          conflicts = Array(conflicts)
          @commands.each(&:reset!)
          conflicts.each do |conflict|
            next unless conflict.command_index

            command = @commands[conflict.command_index]
            command.rejected_with!(conflict) if command && !command.applied?
          end
          @commands.each do |command|
            command.rejected_with!(conflicts.first) if command.status == :pending && conflicts.any?
          end

          ReorderReceipt.new(
            plan: self,
            conflicts: conflicts,
            commands: command_receipts,
            original_entries: @original_entries,
            original_positions: original_positions,
            base_version: @base_version,
            version: version_for(load_current_entries),
            error: error
          )
        end

        def finalize_command_receipts(final_entries)
          @commands.each do |command|
            next if command.applied?

            index = final_entries.index do |entry|
              record_key(entry.id) == record_key(command.item_id)
            end
            command.applied_index = index
            command.applied_position = index && (@top + index)
            command.applied!
          end
        end

        def command_receipts
          @commands
        end

        def entry_for_id(id)
          key = record_key(id)
          @original_entries.find { |entry| record_key(entry.id) == key }
        end

        def entry_for_record(record)
          record && entry_for_id(record.id)
        end

        def entry_at_position(position)
          numeric = position.to_i
          entry = @original_entries.find { |candidate| candidate.position.to_i == numeric }
          return entry if entry

          index = numeric - @top
          return @original_entries[index] if index >= 0 && index < @original_entries.length

          nil
        end

        def resolve_record(value)
          return value if value.is_a?(ActiveRecord::Base)
          return nil if value.nil?

          if value.is_a?(Hash)
            hash = symbolize_keys(value)
            value = hash[:id] || hash[:item_id] || hash[:record_id] ||
                    hash[:item] || hash[:reference]
            return resolve_record(value)
          end

          value = value.first if value.is_a?(Array) && !@model.primary_key.is_a?(Array)

          return nil unless value.is_a?(Integer) || value.is_a?(String) ||
                            value.is_a?(Array) || value.is_a?(Symbol)

          primary_key = @model.primary_key
          if primary_key.is_a?(Array) && value.is_a?(Array)
            @model.find_by(primary_key.zip(value).each_with_object({}) do |(key, part), attributes|
              attributes[key] = part
            end)
          else
            @model.find_by(primary_key => value)
          end
        rescue StandardError
          nil
        end

        def snapshot_ids(snapshot)
          if snapshot.is_a?(Hash)
            hash = symbolize_keys(snapshot)
            return snapshot_ids(hash[:order] || hash[:items] || hash[:ids]) if hash[:order] || hash[:items] || hash[:ids]

            return hash.keys
          end

          Array(snapshot).map do |element|
            case element
            when Hash
              hash = symbolize_keys(element)
              hash[:id] || hash[:item_id] || hash[:record_id]
            when Array
              element[0]
            else
              element.respond_to?(:id) ? element.id : element
            end
          end
        end

        def snapshot_signature(entries)
          entries.map do |entry|
            "#{record_key(entry.id)}:#{entry.position}"
          end
        end

        def version_for(entries)
          Digest::SHA256.hexdigest(snapshot_signature(entries).join("|"))
        end

        def record_key(value)
          return value if value.nil?
          return value.to_a if value.is_a?(Array)

          value
        end

        def fetch_any(hash, keys)
          return nil unless hash.is_a?(Hash)

          keys.each do |key|
            return hash[key] if hash.key?(key)
            string_key = key.to_s
            return hash[string_key] if hash.key?(string_key)
          end
          nil
        end

        def symbolize_keys(hash)
          return hash unless hash.is_a?(Hash)

          hash.each_with_object({}) do |(key, value), result|
            result[key.respond_to?(:to_sym) ? key.to_sym : key] = value
          end
        end

        def integerish?(value)
          return true if value.is_a?(Integer)
          return false unless value.is_a?(String) || value.is_a?(Symbol)

          value.to_s =~ /\A-?\d+\z/
        end
      end

      # Convenience namespace for callers that prefer to reference the receipt,
      # plan, and conflict classes through Reorder::*.
      module Reorder
        Plan = ::ActiveRecord::Acts::List::ReorderPlan
        Proposal = ::ActiveRecord::Acts::List::ReorderPlan
        Receipt = ::ActiveRecord::Acts::List::ReorderReceipt
        Command = ::ActiveRecord::Acts::List::ReorderCommand
        Entry = ::ActiveRecord::Acts::List::ReorderEntry
        Conflict = ::ActiveRecord::Acts::List::ReorderConflict
        ConflictError = ::ActiveRecord::Acts::List::ReorderConflictError
        DependencyConflict = ::ActiveRecord::Acts::List::ReorderConflictError
      end
    end
  end
end
