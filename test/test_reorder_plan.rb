# frozen_string_literal: true

require 'helper'

class ReorderPlanSample < ActiveRecord::Base
  self.table_name = 'reorder_plan_samples'
  acts_as_list column: 'pos', scope: :queue_id
end

class ReorderPlanTest < Minitest::Test
  def setup
    ActiveRecord::Base.connection.create_table :reorder_plan_samples do |t|
      t.integer :pos
      t.integer :queue_id
      t.datetime :created_at
      t.datetime :updated_at
    end
    ActiveRecord::Base.connection.add_index :reorder_plan_samples, [:queue_id, :pos], unique: true
    ReorderPlanSample.reset_column_information

    @a, @b, @c, @d = 4.times.map do |index|
      ReorderPlanSample.create!(queue_id: 1, pos: index + 1)
    end
    @other1 = ReorderPlanSample.create!(queue_id: 2, pos: 50)
    @other2 = ReorderPlanSample.create!(queue_id: 2, pos: 51)
  end

  def teardown
    teardown_db
  end

  def test_batch_plan_uses_original_references_in_command_order
    receipt = ReorderPlanSample.apply_reorder_plan([
      { item: @d, before_position: 1 },
      { item: @c, before_position: 2 }
    ])

    assert receipt.success?, receipt.conflicts.map(&:message).join('; ')
    assert_equal [@d.id, @a.id, @c.id, @b.id], ordered_ids
    assert_equal [@a.id, @b.id], receipt.commands.map(&:reference_id)
    assert_equal [1, 2], receipt.commands.map(&:original_position)
    assert_equal({ @d.id => 1, @a.id => 2, @c.id => 3, @b.id => 4 }, receipt.positions)
    assert_equal [@a.id, @b.id], receipt.original_order.first(2).map(&:id)
  end

  def test_commands_are_applied_in_supplied_order
    receipt = ReorderPlanSample.apply_reorder_plan([
      { item: @b, before_position: 1 },
      { item: @c, before_position: 1 }
    ])

    assert receipt.success?
    assert_equal [@b.id, @c.id, @a.id, @d.id], ordered_ids
    assert_equal [1, 1], receipt.commands.map(&:original_position)
  end

  def test_literal_positions_are_reported_even_when_the_list_has_gaps
    [@a, @b, @c, @d].each_with_index do |record, index|
      record.update_columns(pos: (index + 1) * 10)
    end

    receipt = ReorderPlanSample.apply_reorder_plan([
      { item: @d, before_position: 10 },
      { item: @c, before_position: 20 }
    ])

    assert receipt.success?
    assert_equal [@d.id, @a.id, @c.id, @b.id], ordered_ids
    assert_equal [10, 20], receipt.commands.map(&:original_position)
    assert_equal [1, 2, 3, 4], ReorderPlanSample.where(queue_id: 1).order(:pos).pluck(:pos)
  end

  def test_moving_a_reference_after_the_snapshot_is_a_dependency_conflict
    plan = ReorderPlanSample.reorder_plan([
      { item: @d, before_position: 1 },
      { item: @c, before_position: 2 }
    ])
    @b.update_columns(pos: 99)

    receipt = plan.apply

    refute receipt.success?
    assert_equal [:reference_moved], receipt.conflicts.map(&:reason)
    assert receipt.conflicts.first.dependency_conflict?
    assert receipt.conflicts.first.requires_reselection?
    assert_match(/reselect/i, receipt.conflicts.first.message)
    assert_equal [@a.id, @c.id, @d.id, @b.id], ordered_ids
    assert_equal [50, 51], ReorderPlanSample.where(queue_id: 2).order(:pos).pluck(:pos)
  end

  def test_deleting_a_reference_after_the_snapshot_is_a_dependency_conflict
    plan = ReorderPlanSample.reorder_plan([
      { item: @d, before_position: 1 },
      { item: @c, before_position: 2 }
    ])
    @b.destroy

    receipt = plan.apply

    refute receipt.success?
    assert_equal [:reference_deleted], receipt.conflicts.map(&:reason)
    assert_match(/reselect/i, receipt.conflicts.first.message)
    assert_equal [@a.id, @c.id, @d.id], ordered_ids
    assert_equal [50, 51], ReorderPlanSample.where(queue_id: 2).order(:pos).pluck(:pos)
  end

  def test_a_reference_moved_by_the_same_plan_is_a_dependency_conflict
    receipt = ReorderPlanSample.apply_reorder_plan([
      { item: @b, before: @a },
      { item: @c, before: @b }
    ])

    refute receipt.success?
    assert_includes receipt.conflicts.map(&:reason), :reference_moved_in_plan
    assert_equal [@a.id, @b.id, @c.id, @d.id], ordered_ids
  end

  def test_two_plans_built_from_the_same_snapshot_require_the_second_to_reselect
    first = ReorderPlanSample.reorder_plan([{ item: @d, before_position: 1 }])
    second = ReorderPlanSample.reorder_plan([{ item: @c, before_position: 2 }])

    assert first.apply.success?
    receipt = second.apply

    refute receipt.success?
    assert receipt.conflicts.any?(&:requires_reselection?)
    assert_match(/reselect/i, receipt.conflicts.map(&:message).join(' '))
    assert_equal [@d.id, @a.id, @b.id, @c.id], ordered_ids
  end

  def test_bang_variant_raises_a_dependency_conflict
    plan = ReorderPlanSample.reorder_plan([
      { item: @d, before_position: 1 },
      { item: @c, before_position: 2 }
    ])
    @b.update_columns(pos: 99)

    assert_raises(ActiveRecord::Acts::List::ReorderConflictError) do
      plan.apply!
    end
    assert_raises(ActiveRecord::Acts::List::DependencyConflict) do
      plan.apply!
    end
  end

  def test_failed_write_rolls_back_the_whole_submission
    skip 'SQLite trigger is used to simulate a write failure' unless ENV['DB'] == 'sqlite'

    original_ids = ordered_ids
    original_positions = ReorderPlanSample.where(queue_id: 1).order(:pos).pluck(:pos)
    ActiveRecord::Base.connection.execute(<<~SQL)
      CREATE TRIGGER reorder_plan_fail_position_two
      BEFORE UPDATE OF pos ON reorder_plan_samples
      WHEN NEW.pos = 2
      BEGIN
        SELECT RAISE(ABORT, 'simulated reorder failure');
      END;
    SQL

    receipt = ReorderPlanSample.apply_reorder_plan([
      { item: @d, before_position: 1 },
      { item: @c, before_position: 2 }
    ])

    refute receipt.success?
    refute_nil receipt.error
    assert_equal original_ids, ordered_ids
    assert_equal original_positions, ReorderPlanSample.where(queue_id: 1).order(:pos).pluck(:pos)
  ensure
    if ENV['DB'] == 'sqlite'
      ActiveRecord::Base.connection.execute('DROP TRIGGER IF EXISTS reorder_plan_fail_position_two')
    end
  end

  def test_reorder_without_a_plan_still_behaves_like_the_query_method
    assert_equal [@a.id, @b.id, @c.id, @d.id],
                 ReorderPlanSample.reorder(:pos).where(queue_id: 1).map(&:id)
  end

  def test_class_level_reorder_with_a_plan_returns_a_receipt
    receipt = ReorderPlanSample.reorder([{ item: @d, before_position: 1 }])

    assert receipt.success?
    assert_equal [@d.id, @a.id, @b.id, @c.id], ordered_ids
  end

  private

  def ordered_ids(queue_id = 1)
    ReorderPlanSample.where(queue_id: queue_id).order(:pos).pluck(:id)
  end
end
