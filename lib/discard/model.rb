# frozen_string_literal: true

module Discard
  # Handles soft deletes of records.
  #
  # Options:
  #
  # - :discard_column - The columns used to track soft delete, defaults to `:discarded_at`.
  # - :discard_operation_column - The column used to record which discard
  #   operation (if any) discarded the record, defaults to `:discarded_operation`.
  #   The column is optional: models whose table doesn't define it keep the
  #   original behaviour and simply don't track operation markers.
  module Model
    extend ActiveSupport::Concern

    included do
      class_attribute :discard_column
      class_attribute :discard_operation_column
      self.discard_column = :discarded_at
      self.discard_operation_column = :discarded_operation

      scope :kept, ->{ undiscarded }
      scope :undiscarded, ->{ where(discard_column => nil) }
      scope :discarded, ->{ where.not(discard_column => nil) }
      scope :discarded_by_operation, ->(operation){
        if discard_operation_tracked?
          where(discard_operation_column => operation)
        else
          none
        end
      }
      scope :with_discarded, ->{ unscope(where: discard_column) }

      define_model_callbacks :discard
      define_model_callbacks :undiscard
    end

    # :nodoc:
    module ClassMethods
      # @return [Boolean] whether this model's table has the operation column
      def discard_operation_tracked?
        column_names.include?(discard_operation_column.to_s)
      end

      # Discards the records by instantiating each
      # record and calling its {#discard} method.
      # Each object's callbacks are executed.
      # Returns the collection of objects that were discarded.
      #
      # Every record discarded by the same invocation shares one operation
      # marker, available inside callbacks as {#discard_operation}. A marker can
      # also be supplied explicitly with +:operation+ so a parent record can pass
      # its own marker down to its children.
      #
      # Note: Instantiation, callback execution, and update of each
      # record can be time consuming when you're discarding many records at
      # once. It generates at least one SQL +UPDATE+ query per record (or
      # possibly more, to enforce your callbacks). If you want to discard many
      # rows quickly, without concern for their associations or callbacks, use
      # #update_all(discarded_at: Time.current) instead.
      #
      # ==== Examples
      #
      #   Person.where(age: 0..18).discard_all
      def discard_all(operation: new_discard_operation)
        kept.each_with_object([]) do |record, discarded|
          discarded << record if record.discard(operation: operation)
        end
      end

      # Discards the records by instantiating each
      # record and calling its {#discard!} method.
      # Each object's callbacks are executed.
      # Returns the collection of objects that were discarded.
      #
      # Note: Instantiation, callback execution, and update of each
      # record can be time consuming when you're discarding many records at
      # once. It generates at least one SQL +UPDATE+ query per record (or
      # possibly more, to enforce your callbacks). If you want to discard many
      # rows quickly, without concern for their associations or callbacks, use
      # #update_all!(discarded_at: Time.current) instead.
      #
      # ==== Examples
      #
      #   Person.where(age: 0..18).discard_all!
      def discard_all!(operation: new_discard_operation)
        kept.each_with_object([]) do |record, discarded|
          discarded << record if record.discard!(operation: operation)
        end
      end

      # Undiscards the records by instantiating each
      # record and calling its {#undiscard} method.
      # Each object's callbacks are executed.
      # Returns the collection of objects that were undiscarded.
      #
      # When +:operation+ is given only records whose stored operation marker
      # matches it are undiscarded, so reopening a parent restores precisely the
      # records it took down without touching records discarded independently
      # (before, during or after the parent was closed). Without +:operation+
      # every discarded record in the relation is undiscarded, as before.
      #
      # Note: Instantiation, callback execution, and update of each
      # record can be time consuming when you're undiscarding many records at
      # once. It generates at least one SQL +UPDATE+ query per record (or
      # possibly more, to enforce your callbacks). If you want to undiscard many
      # rows quickly, without concern for their associations or callbacks, use
      # #update_all(discarded_at: nil) instead.
      #
      # ==== Examples
      #
      #   Person.where(age: 0..18).undiscard_all
      def undiscard_all(operation: nil)
        relation = operation ? discarded_by_operation(operation) : discarded
        relation.each_with_object([]) do |record, undiscarded|
          undiscarded << record if record.undiscard
        end
      end

      # Undiscards the records by instantiating each
      # record and calling its {#undiscard!} method.
      # Each object's callbacks are executed.
      # Returns the collection of objects that were undiscarded.
      #
      # Note: Instantiation, callback execution, and update of each
      # record can be time consuming when you're undiscarding many records at
      # once. It generates at least one SQL +UPDATE+ query per record (or
      # possibly more, to enforce your callbacks). If you want to undiscard many
      # rows quickly, without concern for their associations or callbacks, use
      # #update_all!(discarded_at: nil) instead.
      #
      # ==== Examples
      #
      #   Person.where(age: 0..18).undiscard_all!
      def undiscard_all!(operation: nil)
        relation = operation ? discarded_by_operation(operation) : discarded
        relation.each_with_object([]) do |record, undiscarded|
          undiscarded << record if record.undiscard!
        end
      end

      # Generates a fresh marker identifying one round of discard operations.
      # Override this to plug in a custom generator (for example an application
      # request id). A new value is produced for every round, which keeps
      # retries from reusing a marker left over from a previous round.
      def new_discard_operation
        SecureRandom.uuid
      end
    end

    # @return [Boolean] true if this record has been discarded, otherwise false
    def discarded?
      self[self.class.discard_column].present?
    end

    # @return [Boolean] false if this record has been discarded, otherwise true
    def undiscarded?
      !discarded?
    end
    alias kept? undiscarded?

    # The operation marker in effect for the discard/undiscard currently
    # running.
    #
    # While a +discard+ callback is running this is the marker of the discard
    # round (the same marker is shared with every child of that round). While an
    # +undiscard+ callback is running it is the marker recorded on this record,
    # i.e. the discard round being reverted. Outside of a callback it is the
    # marker persisted on the record, or +nil+ when the record is kept or was
    # discarded without a tracked operation.
    def discard_operation
      return @_discard_operation if defined?(@_discard_operation) && !@_discard_operation.nil?

      if self.class.discard_operation_tracked?
        self[self.class.discard_operation_column]
      end
    end

    # Discard the record in the database
    #
    # Pass +:operation+ to attribute this discard to a specific round. When
    # omitted a fresh marker is generated. The marker is shared with every
    # callback (including association callbacks) via {#discard_operation} and
    # persisted on the record when the operation column exists.
    #
    # Discarding an already-discarded record is normally a no-op, but passing
    # an explicit +:operation+ re-marks the record as belonging to that round
    # (for example an operator taking a post down while its board is closed),
    # without changing its discard timestamp or rerunning discard callbacks.
    #
    # @return [Boolean] true if successful, otherwise false
    def discard(operation: nil)
      return false if discarded? && operation.nil?

      result = with_discard_operation(operation || self.class.new_discard_operation) do
        if discarded?
          retag_discard_operation
        else
          with_transaction_returning_status do
            run_callbacks(:discard) do
              update_discard_attributes(Time.current, @_discard_operation)
            end
          end
        end
      end
      result ? true : false
    end

    # Discard the record in the database
    #
    # There's a series of callbacks associated with #discard!. If the
    # <tt>before_discard</tt> callback throws +:abort+ the action is cancelled
    # and #discard! raises {Discard::RecordNotDiscarded}.
    #
    # @return [Boolean] true if successful
    # @raise {Discard::RecordNotDiscarded}
    def discard!(operation: nil)
      discard(operation: operation) || _raise_record_not_discarded
    end

    # Undiscard the record in the database
    #
    # {#discard_operation} inside the callbacks returns the marker of the
    # discard round being reverted.
    #
    # @return [Boolean] true if successful, otherwise false
    def undiscard
      return false unless discarded?

      result = with_discard_operation(stored_discard_operation) do
        with_transaction_returning_status do
          run_callbacks(:undiscard) do
            update_discard_attributes(nil, nil)
          end
        end
      end
      result ? true : false
    end

    # Undiscard the record in the database
    #
    # There's a series of callbacks associated with #undiscard!. If the
    # <tt>before_undiscard</tt> callback throws +:abort+ the action is cancelled
    # and #undiscard! raises {Discard::RecordNotUndiscarded}.
    #
    # @return [Boolean] true if successful
    # @raise {Discard::RecordNotUndiscarded}
    def undiscard!
      undiscard || _raise_record_not_undiscarded
    end

    private

    def stored_discard_operation
      return unless self.class.discard_operation_tracked?

      self[self.class.discard_operation_column]
    end

    def update_discard_attributes(timestamp, operation)
      if self.class.discard_operation_tracked?
        write_attribute(self.class.discard_column, timestamp)
        write_attribute(self.class.discard_operation_column, operation)
        save(validate: false)
      else
        update_attribute(self.class.discard_column, timestamp)
      end
    end

    def retag_discard_operation
      return true unless self.class.discard_operation_tracked?

      update_attribute(self.class.discard_operation_column, @_discard_operation)
    end

    def with_discard_operation(operation)
      had_previous_operation = defined?(@_discard_operation)
      previous_operation = @_discard_operation
      @_discard_operation = operation
      yield
    ensure
      if had_previous_operation
        @_discard_operation = previous_operation
      else
        remove_instance_variable(:@_discard_operation)
      end
    end

    def _raise_record_not_discarded
      raise ::Discard::RecordNotDiscarded.new(discarded_fail_message, self)
    end

    def _raise_record_not_undiscarded
      raise ::Discard::RecordNotUndiscarded.new(undiscarded_fail_message, self)
    end

    def discarded_fail_message
      return "A discarded record cannot be discarded" if discarded?

      "Failed to discard the record"
    end

    def undiscarded_fail_message
      return "An undiscarded record cannot be undiscarded" if undiscarded?

      "Failed to undiscard the record"
    end
  end
end
