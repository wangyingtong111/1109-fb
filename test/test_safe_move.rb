# frozen_string_literal: true

require 'helper'

# Models used to simulate a local validation rejection on a specific write.
class SafeMoveMixin < Mixin
  acts_as_list column: "pos", scope: :parent

  def self.rejected_positions
    @rejected_positions ||= {}
  end

  validate do
    rejected_at = self.class.rejected_positions[id]
    if rejected_at && rejected_at == :any
      errors.add(:pos, "is rejected")
    end
  end

  validate on: :update do
    rejected_at = self.class.rejected_positions[id]
    if rejected_at && rejected_at != :any && pos == rejected_at
      errors.add(:pos, "is rejected at position #{rejected_at}")
    end
  end

  def reject_position(position)
    self.class.rejected_positions[id] = position
  end

  def allow_move
    self.class.rejected_positions.delete(id)
  end

  def reject_all_updates
    self.class.rejected_positions[id] = :any
  end
end

class SafeMoveTest < ActsAsListTestCase
  def setup
    setup_db
    SafeMoveMixin.rejected_positions.clear
    @items = (1..4).map do |counter|
      SafeMoveMixin.create!(parent_id: 5, pos: counter)
    end
  end

  def teardown
    SafeMoveMixin.rejected_positions.clear
    super
  end

  def test_move_to_returns_a_success_receipt_and_reorders_the_list
    result = @items.first.move_to(3)

    assert result.success?
    refute result.failure?
    assert_equal 1, result.old_position
    assert_equal 3, result.target_position
    assert_equal [3, 1, 2, 4], positions
    assert_equal 3, @items.first.reload.pos
  end

  def test_move_to_rolls_back_all_writes_when_the_moved_record_is_rejected
    item = @items.first
    item.reject_position(bottom_position + 2)

    result = item.move_to(2)

    assert result.failure?
    assert_kind_of ActiveRecord::RecordInvalid, result.error
    assert_equal :temporary, result.failed_action.action
    assert_equal item, result.failed_action.target
    assert_equal [1, 2, 3, 4], positions
  end

  def test_failure_restores_in_memory_position_without_touching_other_attributes
    item = @items.first
    item.reject_position(bottom_position + 2)
    item.active = false

    item.move_to(2)

    assert_equal 1, item.pos
    assert_equal false, item.active
    assert item.changed.include?("active")
    assert item.errors.empty?
  end

  def test_move_never_persists_unrelated_draft_attributes
    item = @items.first
    item.reject_position(bottom_position + 2)
    item.active = false

    item.move_to(2)
    item.allow_move
    item.move_to(2)

    assert_equal true, item.reload.active
    assert_equal [2, 1, 3, 4], positions
  end

  def test_retry_after_failure_uses_the_original_database_position
    item = @items.first
    item.reject_position(bottom_position + 2)

    item.move_to(2)
    assert_equal [1, 2, 3, 4], positions

    item.allow_move
    result = item.move_to(2)

    assert result.success?
    assert_equal [2, 1, 3, 4], positions
  end

  def test_failure_receipt_reports_the_affected_scope
    item = @items.first
    item.reject_position(bottom_position + 2)

    result = item.move_to(2)

    assert_equal [item.id], result.affected_records.map(&:id)
  end

  def test_neighbor_rejection_is_reported_and_leaves_no_partial_changes
    moving = @items.first
    neighbor = @items.second
    neighbor.reject_position(1)

    result = moving.move_to(3)

    assert result.failure?
    assert_equal :shuffle, result.failed_action.action
    assert_equal neighbor.id, result.failed_action.target.id
    assert_equal 2, result.failed_action.from
    assert_equal 1, result.failed_action.to
    assert_equal [1, 2, 3, 4], positions
    assert_equal 1, moving.pos
  end

  def test_other_scopes_are_unchanged_when_a_move_fails
    other_scope = (1..3).map { |i| SafeMoveMixin.create!(parent_id: 9, pos: i) }
    moving = @items.first
    @items.second.reject_position(1)

    moving.move_to(3)

    assert_equal [1, 2, 3, 4], positions
    assert_equal [1, 2, 3], other_scope.map { |record| record.reload.pos }
  end

  def test_failed_move_can_be_retried_after_the_neighbor_rejection_is_lifted
    moving = @items.first
    neighbor = @items.second
    neighbor.reject_position(1)

    moving.move_to(3)
    neighbor.allow_move
    result = moving.move_to(3)

    assert result.success?
    assert_equal [3, 1, 2, 4], positions
  end

  def test_move_to_bang_raises_and_carries_the_failure_receipt
    item = @items.first
    item.reject_position(bottom_position + 2)

    error = assert_raises(ActiveRecord::Acts::List::MoveFailed) do
      item.move_to!(2)
    end

    assert_kind_of ActiveRecord::RecordInvalid, error.cause
    assert_same item, error.result.record
    assert error.result.failure?
    assert_equal [1, 2, 3, 4], positions
  end

  def test_insert_at_still_returns_boolean_when_a_callback_rejects
    item = @items.first
    item.reject_all_updates

    assert_equal false, item.insert_at(2)
  end

  def test_move_to_the_same_position_is_a_noop_without_writes
    item = @items.first

    result = item.move_to(1)

    assert result.success?
    assert_empty result.actions
    assert_equal [1, 2, 3, 4], positions
  end

  def test_move_to_rejects_positions_below_the_top_of_the_list
    assert_raises(ArgumentError) do
      @items.first.move_to(0)
    end
  end

  def test_move_to_inserts_a_new_record_and_returns_a_receipt
    record = SafeMoveMixin.new(parent_id: 5)

    result = record.move_to(2)

    assert result.success?
    assert record.persisted?
    assert_equal :create, result.actions.first.action
  end

  def test_move_to_reports_a_failed_create_without_persisting
    record = SafeMoveMixin.new(parent_id: 5)
    record.reject_all_updates

    result = record.move_to(2)

    assert result.failure?
    assert_kind_of ActiveRecord::RecordInvalid, result.error
    assert_equal :create, result.failed_action.action
    refute record.persisted?
  end

  def test_move_to_bang_raises_when_a_new_record_is_invalid
    record = SafeMoveMixin.new(parent_id: 5)
    record.reject_all_updates

    error = assert_raises(ActiveRecord::Acts::List::MoveFailed) do
      record.move_to!(2)
    end

    assert_kind_of ActiveRecord::RecordInvalid, error.cause
    refute record.persisted?
  end

  def test_move_to_can_place_a_record_that_was_outside_the_list
    outsider = SafeMoveMixin.create!(parent_id: 5, pos: nil)

    result = outsider.move_to(2)

    assert result.success?
    assert_equal 2, outsider.reload.pos
    assert_equal [1, 3, 4], (1..3).map { |i| @items[i - 1].reload.pos }
  end

  private

  def positions
    SafeMoveMixin.where(parent_id: 5).order(:id).pluck(:pos)
  end

  def bottom_position
    SafeMoveMixin.where(parent_id: 5).maximum(:pos)
  end
end

class SafeMoveUniqueConstraintTest < ActsAsListTestCase
  def setup
    setup_db(null: false, unique: true, positive: true)
    @items = (1..5).map { |counter| SequentialUpdatesDefault.create!(pos: counter) }
  end

  def test_move_to_respects_the_unique_position_index_in_both_directions
    @items.first.move_to(4)
    assert_equal [4, 1, 2, 3, 5], positions

    SequentialUpdatesDefault.order(:pos).last.move_to(2)
    assert_equal [5, 1, 3, 4, 2], positions
    assert_equal [1, 2, 3, 4, 5], positions.sort
  end

  private

  def positions
    SequentialUpdatesDefault.order(:id).pluck(:pos)
  end
end
