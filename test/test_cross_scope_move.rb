# frozen_string_literal: true

# Self-contained acceptance tests for atomic cross-scope moves and the linked
# two-queue exchange added to acts_as_list. These only depend on ActiveRecord
# and the sqlite3 adapter (the same lightweight stack used by the task probes),
# so they can be run directly with:
#
#   ruby -Ilib test/test_cross_scope_move.rb

require "minitest/autorun"
require "active_record"

$LOAD_PATH.unshift(File.expand_path("../lib", __dir__))
require "acts_as_list"

ActiveRecord::Base.establish_connection(adapter: "sqlite3", database: ":memory:")
ActiveRecord::Schema.verbose = false

ActiveRecord::Schema.define do
  create_table :cross_entries do |t|
    t.string :label, :team, :area, :note
    t.integer :position
  end
  create_table :cross_events do |t|
    t.string :label
    t.integer :old_pos, :new_pos
  end
  create_table :zero_entries do |t|
    t.string :label, :team, :area
    t.integer :position
  end
  create_table :legacy_cross_items do |t|
    t.string :label
    t.integer :parent_id, :position
  end
  create_table :reject_cross_entries do |t|
    t.string :label, :team, :area, :note
    t.integer :position
  end
  add_index :reject_cross_entries, %i[team area position], unique: true, name: "idx_reject_cross_scope_pos"
  create_table :swap_cross_entries do |t|
    t.string :label, :team, :area
    t.integer :position
  end
  add_index :swap_cross_entries, %i[team area position], unique: true, name: "idx_swap_cross_scope_pos"
end

class CrossEvent < ActiveRecord::Base
  self.table_name = "cross_events"
end

# Mirrors the acceptance probe model: a composite [:team, :area] scope and an
# ordinary after_update route recorder that observes queue counts.
class CrossEntry < ActiveRecord::Base
  self.table_name = "cross_entries"
  acts_as_list scope: %i[team area]

  after_update do
    next unless %w[A X].include?(label)
    CrossEvent.create!(
      label: label,
      old_pos: CrossEntry.where(team: "blue", area: "pack").count,
      new_pos: CrossEntry.where(team: "red", area: "check").count
    )
  end
end

class ZeroCrossEntry < ActiveRecord::Base
  self.table_name = "zero_entries"
  acts_as_list scope: %i[team area], top_of_list: 0
end

class LegacyCrossItem < ActiveRecord::Base
  self.table_name = "legacy_cross_items"
  acts_as_list scope: :parent_id
end

$reject_cross_second = false

class RejectCrossEntry < ActiveRecord::Base
  self.table_name = "reject_cross_entries"
  acts_as_list scope: %i[team area]
  validate :reject_second_participant

  def reject_second_participant
    return unless $reject_cross_second && label == "X" && position.to_i == 1
    errors.add(:position, "second exchange participant rejected")
  end
end

class SwapCrossEntry < ActiveRecord::Base
  self.table_name = "swap_cross_entries"
  acts_as_list scope: %i[team area]
end

class TestCrossScopeMove < Minitest::Test
  def setup
    [CrossEntry, CrossEvent, ZeroCrossEntry, LegacyCrossItem, RejectCrossEntry, SwapCrossEntry].each(&:delete_all)
    $reject_cross_second = false
  end

  def labels(klass, team, area)
    klass.where(team: team, area: area).where.not(position: nil).order(:position, :id).pluck(:label)
  end

  def label_positions(klass, team, area)
    klass.where(team: team, area: area).order(:position, :id).pluck(:label, :position)
  end

  def test_single_cross_scope_move_to_explicit_head
    a = CrossEntry.create!(label: "A", team: "blue", area: "pack")
    q = CrossEntry.create!(label: "Q", team: "red", area: "pack")
    CrossEvent.delete_all

    result = a.move_to_scope({ team: "red", area: "check" }, 1)

    assert result.success?
    assert result.changed?
    assert_equal ["red", "check", 1], [a.reload.team, a.area, a.position]
    assert_equal [], labels(CrossEntry, "blue", "pack")
    assert_equal ["A"], labels(CrossEntry, "red", "check")
    assert_equal ["Q"], labels(CrossEntry, "red", "pack")
    assert_equal 1, q.reload.position
    assert_equal 1, result[:moves].size
    assert_equal({ team: "red", area: "check" }, result[:moves].first[:to_scope])
    assert_equal [[0, 1]], CrossEvent.order(:id).pluck(:old_pos, :new_pos)
  end

  def test_repeating_request_at_target_is_a_noop
    a = CrossEntry.create!(label: "A", team: "blue", area: "pack")
    CrossEntry.create!(label: "Q", team: "red", area: "pack")
    CrossEvent.delete_all

    first = a.move_to_scope({ team: "red", area: "check" }, 1)
    assert first.success?
    events_after_first = CrossEvent.count

    repeat = a.move_to_scope({ team: "red", area: "check" }, 1)
    assert repeat.success?
    refute repeat.changed?
    assert_equal events_after_first, CrossEvent.count
    assert_equal ["red", "check", 1], [a.reload.team, a.area, a.position]

    fresh = CrossEntry.find_by!(label: "A")
    keyword_repeat = fresh.move_to_scope(team: "red", area: "check", position: 1)
    refute keyword_repeat.changed?
    assert_equal events_after_first, CrossEvent.count
  end

  def test_keyword_target_spec_forms
    a = CrossEntry.create!(label: "A", team: "blue", area: "pack")
    CrossEntry.create!(label: "Q", team: "red", area: "pack")

    via_scope_keyword = a.move_to_scope(scope: { team: "red", area: "check" }, position: 1)
    assert via_scope_keyword.success?
    assert_equal ["red", "check", 1], [a.reload.team, a.area, a.position]

    CrossEntry.delete_all
    a = CrossEntry.create!(label: "A", team: "blue", area: "pack")
    via_target_keyword = a.move_to_scope(target: { team: "red", area: "check" }, position: 1)
    assert via_target_keyword.success?
    assert_equal ["A"], labels(CrossEntry, "red", "check")
  end

  def test_linked_swap_matches_canonical_acceptance_expectation
    a = CrossEntry.create!(label: "A", team: "blue", area: "pack")
    x = CrossEntry.create!(label: "X", team: "red", area: "check")
    CrossEntry.create!(label: "Q", team: "red", area: "pack")
    CrossEvent.delete_all

    receipt = CrossEntry.exchange_queue_slots(a, x)

    assert receipt.success?
    assert_equal ["X"], labels(CrossEntry, "blue", "pack")
    assert_equal ["A"], labels(CrossEntry, "red", "check")
    assert_equal ["Q"], labels(CrossEntry, "red", "pack")
    assert_equal [[1, 1], [1, 1]], CrossEvent.order(:id).pluck(:old_pos, :new_pos)
    assert_equal %w[A X], receipt[:exchanges].map { |move| move[:label] }
    assert_equal({ team: "red", area: "check" }, receipt[:exchanges].find { |move| move[:label] == "A" }[:to_scope])
    assert_equal({ team: "blue", area: "pack" }, receipt[:exchanges].find { |move| move[:label] == "X" }[:to_scope])
    assert_equal 2, receipt[:moves].size
  end

  def test_instance_exchange_alias_and_string_key_receipt
    a = CrossEntry.create!(label: "A", team: "blue", area: "pack")
    x = CrossEntry.create!(label: "X", team: "red", area: "check")
    CrossEntry.create!(label: "Q", team: "red", area: "pack")
    CrossEvent.delete_all

    receipt = a.exchange_with(x)

    assert receipt.success?
    assert_equal ["X"], labels(CrossEntry, "blue", "pack")
    assert_equal ["A"], labels(CrossEntry, "red", "check")
    assert_equal [[1, 1], [1, 1]], CrossEvent.order(:id).pluck(:old_pos, :new_pos)
    assert_equal true, receipt["success"]
    assert_equal 2, receipt["moves"].size
  end

  def test_linked_swap_with_neighbours_respects_unique_constraint
    SwapCrossEntry.create!(label: "A", team: "blue", area: "pack")
    SwapCrossEntry.create!(label: "B", team: "blue", area: "pack")
    SwapCrossEntry.create!(label: "X", team: "red", area: "check")
    SwapCrossEntry.create!(label: "C", team: "red", area: "check")
    SwapCrossEntry.create!(label: "Q", team: "red", area: "pack")

    receipt = SwapCrossEntry.exchange_queue_slots(SwapCrossEntry.find_by!(label: "A"),
                                                  SwapCrossEntry.find_by!(label: "X"))

    assert receipt.success?
    assert_equal [["X", 1], ["B", 2]], label_positions(SwapCrossEntry, "blue", "pack")
    assert_equal [["A", 1], ["C", 2]], label_positions(SwapCrossEntry, "red", "check")
    assert_equal [["Q", 1]], label_positions(SwapCrossEntry, "red", "pack")
    duplicates = SwapCrossEntry.where.not(position: nil)
                               .group(:team, :area, :position).having("COUNT(*) > 1").count
    assert_equal({}, duplicates)
    assert_equal %w[A X], receipt[:moves].map { |move| move[:label] }
  end

  def test_partial_target_keeps_the_unspecified_dimension
    a = CrossEntry.create!(label: "A", team: "blue", area: "pack")
    CrossEntry.create!(label: "B", team: "blue", area: "pack")
    q = CrossEntry.create!(label: "Q", team: "red", area: "pack")

    result = a.move_to_scope(team: "red")

    assert result.success?
    assert_equal ["red", "pack"], [a.reload.team, a.area]
    assert_equal ["Q", "A"], labels(CrossEntry, "red", "pack")
    assert_equal ["B"], labels(CrossEntry, "blue", "pack")
    assert_equal 1, CrossEntry.find_by!(label: "B").position
    assert_equal 2, CrossEntry.find_by!(label: "A").position

    CrossEntry.delete_all
    CrossEntry.create!(label: "A", team: "blue", area: "pack")
    CrossEntry.create!(label: "Q", team: "red", area: "pack")
    a = CrossEntry.find_by!(label: "A")

    head = a.move_to_scope({ team: "red" }, 1)
    assert head.success?
    assert_equal ["A", "Q"], labels(CrossEntry, "red", "pack")
    assert_equal 1, CrossEntry.find_by!(label: "A").position
    assert_equal 2, CrossEntry.find_by!(label: "Q").position
  end

  def test_composite_scope_with_custom_zero_top
    a = ZeroCrossEntry.create!(label: "A", team: "blue", area: "pack")
    x = ZeroCrossEntry.create!(label: "X", team: "red", area: "check")
    assert_equal 0, a.position
    assert_equal 0, x.position

    result = a.move_to_scope({ team: "red", area: "check" }, 0)

    assert result.success?
    assert_equal ["red", "check", 0],
                 [ZeroCrossEntry.find_by!(label: "A").team,
                  ZeroCrossEntry.find_by!(label: "A").area,
                  ZeroCrossEntry.find_by!(label: "A").position]
    assert_equal [["A", 0], ["X", 1]],
                 ZeroCrossEntry.where(team: "red", area: "check").order(:position).pluck(:label, :position)
    assert_equal [], ZeroCrossEntry.where(team: "blue", area: "pack").pluck(:label)
  end

  def test_validation_rejection_rolls_back_everything_and_keeps_draft_note
    $reject_cross_second = true
    a = RejectCrossEntry.create!(label: "A", team: "blue", area: "pack")
    RejectCrossEntry.create!(label: "B", team: "blue", area: "pack")
    x = RejectCrossEntry.create!(label: "X", team: "red", area: "check")
    RejectCrossEntry.create!(label: "C", team: "red", area: "check")
    RejectCrossEntry.create!(label: "Q", team: "red", area: "pack")
    x.note = "pending explanation draft"
    events_before = CrossEvent.count

    receipt = RejectCrossEntry.exchange_queue_slots(a, x)

    assert receipt.failed?
    assert receipt[:validation_errors].any?
    assert_equal [["A", 1], ["B", 2]], label_positions(RejectCrossEntry, "blue", "pack")
    assert_equal [["X", 1], ["C", 2]], label_positions(RejectCrossEntry, "red", "check")
    assert_equal [["Q", 1]], label_positions(RejectCrossEntry, "red", "pack")
    assert_equal ["red", "check", 1],
                 [RejectCrossEntry.find_by!(label: "X").team,
                  RejectCrossEntry.find_by!(label: "X").area,
                  RejectCrossEntry.find_by!(label: "X").position]
    assert_equal "pending explanation draft", x.note
    assert_equal ["red", "check", 1], [x.team, x.area, x.position]
    assert_equal events_before, CrossEvent.count

    $reject_cross_second = false
    retry_receipt = RejectCrossEntry.exchange_queue_slots(a, x)
    assert retry_receipt.success?
    assert_equal [["X", 1], ["B", 2]], label_positions(RejectCrossEntry, "blue", "pack")
    assert_equal [["A", 1], ["C", 2]], label_positions(RejectCrossEntry, "red", "check")
    assert_equal [["Q", 1]], label_positions(RejectCrossEntry, "red", "pack")
  end

  def test_outer_transaction_rollback_restores_both_queues
    SwapCrossEntry.create!(label: "A", team: "blue", area: "pack")
    SwapCrossEntry.create!(label: "X", team: "red", area: "check")
    SwapCrossEntry.create!(label: "Q", team: "red", area: "pack")
    a = SwapCrossEntry.find_by!(label: "A")
    x = SwapCrossEntry.find_by!(label: "X")

    SwapCrossEntry.transaction do
      inner = SwapCrossEntry.exchange_queue_slots(a, x)
      assert inner.success?
      assert_equal ["X"], labels(SwapCrossEntry, "blue", "pack")
      raise ActiveRecord::Rollback
    end

    assert_equal ["A"], labels(SwapCrossEntry, "blue", "pack")
    assert_equal ["X"], labels(SwapCrossEntry, "red", "check")
    assert_equal ["Q"], labels(SwapCrossEntry, "red", "pack")
  end

  def test_legacy_move_within_scope_keeps_its_old_behavior
    4.times { |index| LegacyCrossItem.create!(id: index + 1, label: "L#{index + 1}", parent_id: 5) }
    LegacyCrossItem.create!(id: 5, label: "L5", parent_id: 6)

    LegacyCrossItem.where(id: 2).first.move_within_scope(6)

    assert_equal 2, LegacyCrossItem.find_by(id: 2).position
    assert_equal [1, 3, 4], LegacyCrossItem.where(parent_id: 5).order(:position).pluck(:id)
    assert_equal [1, 2, 3], LegacyCrossItem.where(parent_id: 5).order(:position).pluck(:position)
    assert_equal [5, 2], LegacyCrossItem.where(parent_id: 6).order(:position).pluck(:id)
  end

  def test_position_only_move_dispatch_and_scalar_scope_target
    %w[A B C D].each_with_index do |label, index|
      CrossEntry.create!(label: label, team: "blue", area: "pack", position: index + 1)
    end
    d = CrossEntry.find_by!(label: "D")
    result = d.move_to(1)
    assert result.success?
    assert_equal %w[D A B C], labels(CrossEntry, "blue", "pack")

    LegacyCrossItem.delete_all
    3.times { |index| LegacyCrossItem.create!(label: "P#{index}", parent_id: 7, position: index + 1) }
    item = LegacyCrossItem.create!(label: "M", parent_id: 8)
    scalar = item.move_to_scope(7)
    assert scalar.success?
    assert_equal 4, LegacyCrossItem.find_by!(label: "M").position
    assert_equal [1, 2, 3, 4], LegacyCrossItem.where(parent_id: 7).order(:position).pluck(:position)
  end

  def test_position_below_top_is_reported_as_failure
    a = ZeroCrossEntry.create!(label: "A", team: "blue", area: "pack")
    result = a.move_to_scope({ team: "red", area: "check" }, -1)
    assert result.failed?
    assert_match(/top_of_list/, result[:error_message])
  end
end
