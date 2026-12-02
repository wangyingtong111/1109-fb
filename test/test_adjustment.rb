# frozen_string_literal: true

require 'helper'

class AdjustmentTest < ActsAsListTestCase
  def setup
    setup_db
    (1..4).each do |counter|
      ListMixin.create!(id: counter, parent_id: 5, pos: counter)
    end
  end

  def test_adjustment_returns_position_changes_for_moved_item_and_shifted_neighbours
    result = ListMixin.acts_as_list_adjustment do
      ListMixin.find(4).insert_at(2)
    end

    changes = result.changes
    assert_equal [[4, 4, 2], [2, 2, 3], [3, 3, 4]],
      changes.map { |change| [change.record_id, change.original_position, change.final_position] }

    # A, the untouched item at position 1, never appears in the receipt.
    refute_includes changes.map(&:record_id), 1

    # The receipt matches the order of the freshly refreshed list.
    assert_equal [1, 4, 2, 3], ListMixin.where(parent_id: 5).order(:pos).map(&:id)
    assert_equal [4, 2, 3], changes.map(&:record_id)
  end

  def test_every_change_carries_real_external_positions_and_a_scope_identifier
    result = ListMixin.acts_as_list_adjustment do
      ListMixin.find(4).insert_at(2)
    end

    change = result.changes.first
    assert_equal ListMixin, change.klass
    assert_equal 4, change.record_id
    assert_equal({ parent_id: 5 }, change.scope_identifier)
    assert_equal 4, change.original_position
    assert_equal 2, change.final_position
    assert_predicate change.batch_id, :present?
    assert change.moved?

    refreshed = ListMixin.find(4)
    assert_equal change.final_position, refreshed.pos
  end

  def test_all_changes_of_one_batch_share_a_batch_id
    result = ListMixin.acts_as_list_adjustment do
      ListMixin.find(4).insert_at(2)
    end

    assert_equal 1, result.changes.map(&:batch_id).uniq.length
  end

  def test_moving_back_to_the_original_state_records_nothing
    notifications = []
    result = ListMixin.acts_as_list_adjustment(->(changes) { notifications << changes }) do
      ListMixin.find(4).insert_at(2)
      ListMixin.find(4).insert_at(4)
    end

    assert_empty result.changes
    assert_empty notifications
    assert_equal [1, 2, 3, 4], ListMixin.where(parent_id: 5).order(:pos).map(&:pos)
  end

  def test_notifier_is_called_only_with_final_changed_participants
    notifications = []
    ListMixin.acts_as_list_adjustment(->(changes) { notifications.concat(changes) }) do
      ListMixin.find(4).insert_at(2)
    end

    assert_equal [[4, 4, 2], [2, 2, 3], [3, 3, 4]],
      notifications.map { |change| [change.record_id, change.original_position, change.final_position] }
    refute_includes notifications.map(&:record_id), 1
  end

  def test_notifier_is_not_invoked_when_the_batch_raises
    notifications = []

    assert_raises(RuntimeError) do
      ListMixin.acts_as_list_adjustment(->(changes) { notifications.concat(changes) }) do
        ListMixin.find(4).insert_at(2)
        raise "boom"
      end
    end

    assert_empty notifications
    assert_equal [1, 2, 3, 4], ListMixin.where(parent_id: 5).order(:pos).map(&:pos)
  end

  def test_notifier_is_not_invoked_when_the_outer_transaction_rolls_back
    notifications = []

    ListMixin.transaction do
      ListMixin.acts_as_list_adjustment(->(changes) { notifications.concat(changes) }) do
        ListMixin.find(4).insert_at(2)
      end
      raise ActiveRecord::Rollback
    end

    assert_empty notifications
    assert_equal [1, 2, 3, 4], ListMixin.where(parent_id: 5).order(:pos).map(&:pos)
  end

  def test_notifier_failure_does_not_fabricate_a_committed_receipt
    # The data is committed by the time after_commit runs, but the reviewer
    # must never receive a partial/lying receipt: a raised notifier simply
    # surfaces to the caller instead of being swallowed.
    delivered = []
    assert_raises(RuntimeError) do
      ListMixin.acts_as_list_adjustment(->(_changes) { raise "reviewer down" }) do
        ListMixin.find(4).insert_at(2)
      end
    end

    assert_empty delivered
  end

  def test_changes_can_be_queried_per_list_without_merging_equal_positions
    ListMixin.create!(id: 5, parent_id: 6, pos: 1)
    ListMixin.create!(id: 6, parent_id: 6, pos: 2)

    result = ListMixin.acts_as_list_adjustment do
      ListMixin.find(4).insert_at(2)
      ListMixin.find(6).insert_at(1)
    end

    queue_five = result.changes_for(ListMixin, { parent_id: 5 })
    queue_six = result.changes_for(ListMixin, { parent_id: 6 })

    # Omitting the scope returns every list of that class in this batch.
    assert_equal queue_five.length + queue_six.length,
      result.changes_for(ListMixin).length

    assert_equal [[4, 4, 2], [2, 2, 3], [3, 3, 4]],
      queue_five.map { |change| [change.record_id, change.original_position, change.final_position] }
    assert_equal [[6, 2, 1], [5, 1, 2]],
      queue_six.map { |change| [change.record_id, change.original_position, change.final_position] }

    # Both queues contain positions 1 and 2; they must stay distinguishable.
    assert_equal(
      [{ parent_id: 5 }, { parent_id: 6 }],
      result.changes.map(&:scope_identifier).uniq
    )
  end

  def test_receipt_agrees_with_the_refreshed_list_for_each_queue
    ListMixin.create!(id: 5, parent_id: 6, pos: 1)
    ListMixin.create!(id: 6, parent_id: 6, pos: 2)

    result = ListMixin.acts_as_list_adjustment do
      ListMixin.find(4).insert_at(2)
      ListMixin.find(6).insert_at(1)
    end

    [{ parent_id: 5 }, { parent_id: 6 }].each do |scope|
      result.changes_for(ListMixin, scope).each do |change|
        record = ListMixin.where(scope).find(change.record_id)
        assert_equal record.pos, change.final_position
      end
    end
  end

  def test_instance_level_adjustment_records_the_same_receipt
    item = ListMixin.find(4)
    result = item.acts_as_list_adjustment do
      item.insert_at(2)
    end

    assert_equal [[4, 4, 2], [2, 2, 3], [3, 3, 4]],
      result.changes.map { |change| [change.record_id, change.original_position, change.final_position] }
  end

  def test_model_save_callbacks_still_run_during_adjustment
    saved = []
    klass = Class.new(Mixin) do
      self.table_name = "mixins"
      acts_as_list column: "pos", scope: :parent
      after_save { saved << id }
    end

    record = klass.create!(parent_id: 9, pos: 1)
    klass.create!(parent_id: 9, pos: 2)
    saved.clear

    klass.acts_as_list_adjustment { record.insert_at(2) }

    assert_includes saved, record.id
  end

  def test_move_higher_and_move_lower_are_captured
    higher = ListMixin.acts_as_list_adjustment do
      ListMixin.find(3).move_higher
    end
    assert_equal [[3, 3, 2], [2, 2, 3]],
      higher.changes.map { |change| [change.record_id, change.original_position, change.final_position] }

    reset_list

    lower = ListMixin.acts_as_list_adjustment do
      ListMixin.find(1).move_lower
    end
    assert_equal [[2, 2, 1], [1, 1, 2]],
      lower.changes.map { |change| [change.record_id, change.original_position, change.final_position] }
  end

  def test_move_to_top_and_bottom_are_captured
    top = ListMixin.acts_as_list_adjustment do
      ListMixin.find(4).move_to_top
    end
    assert_equal [[4, 4, 1], [1, 1, 2], [2, 2, 3], [3, 3, 4]],
      top.changes.map { |change| [change.record_id, change.original_position, change.final_position] }

    reset_list

    bottom = ListMixin.acts_as_list_adjustment do
      ListMixin.find(1).move_to_bottom
    end
    assert_equal [[1, 1, 4], [2, 2, 1], [3, 3, 2], [4, 4, 3]],
      bottom.changes.map { |change| [change.record_id, change.original_position, change.final_position] }.sort
  end

  def test_no_adjustment_session_leaves_behind_thread_state
    ListMixin.acts_as_list_adjustment { ListMixin.find(4).insert_at(2) }

    assert_nil Thread.current[ActiveRecord::Acts::List::AdjustmentSession::THREAD_KEY]
  end

  def test_nested_adjustments_join_one_batch_and_notify_once
    notifications = []
    outer = ListMixin.acts_as_list_adjustment(->(changes) { notifications.concat(changes) }) do
      ListMixin.find(4).insert_at(2)
      ListMixin.acts_as_list_adjustment do
        ListMixin.find(4).insert_at(3)
      end
    end

    assert_equal 1, outer.changes.map(&:batch_id).uniq.length
    assert_equal outer.changes.length, notifications.length
    assert_equal [1, 2, 4, 3], ListMixin.where(parent_id: 5).order(:pos).map(&:id)
  end

  def test_adjustment_requires_a_block
    error = assert_raises(ArgumentError) do
      ListMixin.acts_as_list_adjustment
    end
    assert_equal "a block is required", error.message
  end

  def test_zero_based_positions_are_reported_with_real_values
    (0..3).each { |index| ZeroBasedMixin.create!(parent_id: 7, pos: index) }
    ids = ZeroBasedMixin.where(parent_id: 7).order(:pos).pluck(:id)

    result = ZeroBasedMixin.acts_as_list_adjustment do
      ZeroBasedMixin.where(parent_id: 7).order(:pos).last.insert_at(1)
    end

    assert_equal [[ids[3], 3, 1], [ids[1], 1, 2], [ids[2], 2, 3]],
      result.changes.map { |change| [change.record_id, change.original_position, change.final_position] }
  end

  def test_string_scope_is_identified_by_the_evaluated_fragment
    ListWithStringScopeMixin.create!(id: 10, parent_id: 70, pos: 1)
    ListWithStringScopeMixin.create!(id: 11, parent_id: 70, pos: 2)

    result = ListWithStringScopeMixin.acts_as_list_adjustment do
      ListWithStringScopeMixin.find(11).move_to_top
    end

    assert_equal "parent_id = 70", result.changes.first.scope_identifier
    assert_equal [[11, 2, 1], [10, 1, 2]],
      result.changes.map { |change| [change.record_id, change.original_position, change.final_position] }
  end

  def test_array_scope_changes_are_identified_per_concrete_list
    ArrayScopeListMixin.create!(id: 20, parent_id: 8, parent_type: "queue", pos: 1)
    ArrayScopeListMixin.create!(id: 21, parent_id: 8, parent_type: "queue", pos: 2)

    result = ArrayScopeListMixin.acts_as_list_adjustment do
      ArrayScopeListMixin.find(21).move_to_top
    end

    assert_equal({ parent_id: 8, parent_type: "queue" }, result.changes.first.scope_identifier)
    assert_equal [[21, 2, 1], [20, 1, 2]],
      result.changes.map { |change| [change.record_id, change.original_position, change.final_position] }
  end

  def test_adjustment_works_with_sequential_updates_for_unique_columns
    klass = Class.new(Mixin) do
      self.table_name = "mixins"
      acts_as_list column: "pos", scope: :parent, sequential_updates: true
    end

    (1..4).each { |counter| klass.create!(id: counter + 100, parent_id: 11, pos: counter) }

    result = klass.acts_as_list_adjustment do
      klass.find(104).insert_at(2)
    end

    assert_equal [[104, 4, 2], [102, 2, 3], [103, 3, 4]],
      result.changes.map { |change| [change.record_id, change.original_position, change.final_position] }
    assert_equal [101, 104, 102, 103], klass.where(parent_id: 11).order(:pos).map(&:id)
  end

  def test_change_to_h_includes_all_reviewable_fields
    result = ListMixin.acts_as_list_adjustment do
      ListMixin.find(4).insert_at(2)
    end

    change = result.changes.first
    hash = change.to_h

    assert_equal(
      %i[klass record_id scope_identifier original_position final_position batch_id].sort,
      hash.keys.sort
    )
    assert_equal change.id, change.record_id
  end

  def test_moving_between_queues_is_reported_in_both_scopes
    ListMixin.create!(id: 30, parent_id: 6, pos: 1)
    moving = ListMixin.find(3)

    result = ListMixin.acts_as_list_adjustment do
      moving.move_within_scope(6)
    end

    removal = result.changes.find { |change| change.scope_identifier == { parent_id: 5 } && change.record_id == 3 }
    addition = result.changes.find { |change| change.scope_identifier == { parent_id: 6 } && change.record_id == 3 }

    assert_predicate removal, :removed?
    assert_nil removal.final_position
    assert_predicate addition, :added?
    assert_nil addition.original_position

    assert_equal [1, 2, 4], ListMixin.where(parent_id: 5).order(:pos).map(&:id)
    assert_equal [30, 3], ListMixin.where(parent_id: 6).order(:pos).map(&:id)
  end

  def test_added_and_removed_items_are_flagged
    ListMixin.connection.execute(
      ListMixin.sanitize_sql(["INSERT INTO mixins (parent_id, pos, active) VALUES (?, NULL, 1)", 5])
    )
    added = ListMixin.where(parent_id: 5).where(pos: nil).first!
    result_add = ListMixin.acts_as_list_adjustment { added.insert_at(1) }
    change = result_add.changes.find { |entry| entry.record_id == added.id }
    assert_predicate change, :added?
    assert_nil change.original_position

    result_remove = ListMixin.acts_as_list_adjustment { ListMixin.find(1).remove_from_list }
    removal = result_remove.changes.find { |entry| entry.record_id == 1 }
    assert_predicate removal, :removed?
    assert_nil removal.final_position
  end

  private

  def reset_list
    ListMixin.where(parent_id: 5).delete_all
    (1..4).each { |counter| ListMixin.create!(id: counter, parent_id: 5, pos: counter) }
  end
end
