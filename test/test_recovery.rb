# frozen_string_literal: true

# Self-contained acceptance suite for neighbour-identity recovery.
# Run with: ruby -Ilib test/test_recovery.rb

$LOAD_PATH.unshift(File.expand_path("../lib", __dir__))

require "minitest/autorun"
require "active_record"
require_relative "../lib/acts_as_list"

ActiveRecord::Base.establish_connection(adapter: "sqlite3", database: ":memory:")
ActiveRecord::Schema.verbose = false
ActiveRecord::Schema.define do
  create_table :recovery_test_entries do |table|
    table.string :label
    table.string :team
    table.integer :position
    table.datetime :created_at
    table.datetime :updated_at
  end

  create_table :recovery_test_db_entries do |table|
    table.string :label
    table.string :team
    table.integer :position
    table.datetime :created_at
    table.datetime :updated_at
  end

  create_table :recovery_test_events do |table|
    table.string :label
    table.integer :position
  end
end

class RecoveryTestEvent < ActiveRecord::Base; end

class RecoveryEntry < ActiveRecord::Base
  self.table_name = "recovery_test_entries"
  acts_as_list scope: [:team]
end

class RecoveryFlakyEntry < ActiveRecord::Base
  self.table_name = "recovery_test_entries"
  acts_as_list scope: [:team]

  before_update :fail_on_injected_c_recovery
  after_update :record_position_event

  def fail_on_injected_c_recovery
    raise StandardError, "injected C recovery failure" if $recovery_test_fail_c && label == "C"
  end

  def record_position_event
    RecoveryTestEvent.create!(label: label, position: position) if saved_change_to_position?
  end
end

class RecoveryDbEntry < ActiveRecord::Base
  self.table_name = "recovery_test_db_entries"
  acts_as_list scope: [:team], recovery: { store: :database }
end

class RecoveryAcceptanceTest < Minitest::Test
  def setup
    ensure_recovery_schema!
    ActiveRecord::Acts::List::Recovery::MemoryStore.instance.reset!
    $recovery_test_fail_c = false
    RecoveryEntry.delete_all
    RecoveryFlakyEntry.delete_all
    RecoveryDbEntry.delete_all
    RecoveryTestEvent.delete_all

    if ActiveRecord::Base.connection.data_source_exists?("acts_as_list_recovery_credentials")
      ActiveRecord::Base.connection.delete("DELETE FROM acts_as_list_recovery_credentials")
    end
    if ActiveRecord::Base.connection.data_source_exists?("acts_as_list_recovery_plans")
      ActiveRecord::Base.connection.delete("DELETE FROM acts_as_list_recovery_plans")
    end
  end

  def teardown
    ActiveRecord::Acts::List::Recovery::MemoryStore.instance.reset!
  end

  def ensure_recovery_schema!
    connection = ActiveRecord::Base.connection
    return if connection.data_source_exists?("recovery_test_entries") &&
              connection.data_source_exists?("recovery_test_db_entries") &&
              connection.data_source_exists?("recovery_test_events")

    ActiveRecord::Schema.define do
      create_table :recovery_test_entries do |table|
        table.string :label
        table.string :team
        table.integer :position
        table.datetime :created_at
        table.datetime :updated_at
      end

      create_table :recovery_test_db_entries do |table|
        table.string :label
        table.string :team
        table.integer :position
        table.datetime :created_at
        table.datetime :updated_at
      end

      create_table :recovery_test_events do |table|
        table.string :label
        table.integer :position
      end
    end
  end

  def view(model, team)
    model.where(team: team).where.not(position: nil).order(:position, :id).pluck(:label)
  end

  def entry(model, label, team)
    model.find_by!(label: label, team: team)
  end

  def create_labels(model, team, labels)
    labels.each { |label| model.create!(label: label, team: team) }
  end

  # The decisive quote: A B C, pause B, insert X before A, restore B by the
  # credential. The drifted integer is ignored; the surviving identities A/C
  # place B back between them.
  def test_critical_quote_restores_between_surviving_neighbors
    team = "critical"
    create_labels(RecoveryEntry, team, %w[A B C])

    receipt = entry(RecoveryEntry, "B", team).pause_from_list!
    token = receipt["credential_token"]

    assert_equal %w[A C], view(RecoveryEntry, team)
    assert_equal %w[A C], [
      receipt["original_neighbors"]["left"]["label"],
      receipt["original_neighbors"]["right"]["label"]
    ]
    assert_equal "held", RecoveryEntry.recovery_credential(token)["status"]

    RecoveryEntry.create!(label: "X", team: team).insert_at(1)
    assert_equal %w[X A C], view(RecoveryEntry, team)

    restored = entry(RecoveryEntry, "B", team).restore_from_recovery!(token)
    assert_equal %w[X A B C], view(RecoveryEntry, team)
    assert_equal "between_original_neighbors", restored.dig("resolution", "strategy")
    assert_equal "A", restored.dig("actual_adjacency", "higher", "label")
    assert_equal "C", restored.dig("actual_adjacency", "lower", "label")
    assert_equal "between", restored.dig("applied_relation", "kind")
    assert_equal "A", restored.dig("applied_relation", "after", "label")
    assert_equal "C", restored.dig("applied_relation", "before", "label")
    assert_equal "restored", RecoveryEntry.recovery_credential(token)["status"]
  end

  # The same decisive sequence driven through the historical public entry
  # points (remove_from_list + insert_at with the current view length).
  def test_legacy_remove_and_insert_uses_current_neighbor_identities
    team = "legacy"
    create_labels(RecoveryEntry, team, %w[A B C])
    b = entry(RecoveryEntry, "B", team)
    b.remove_from_list

    RecoveryEntry.create!(label: "X", team: team).insert_at(1)

    b = entry(RecoveryEntry, "B", team)
    b.insert_at(view(RecoveryEntry, team).length + 1)

    assert_equal %w[X A B C], view(RecoveryEntry, team)
    receipt = b.recovery_receipt
    assert_equal "restored", receipt["status"]
    assert_equal "A", receipt.dig("actual_adjacency", "higher", "label")
    assert_equal "C", receipt.dig("actual_adjacency", "lower", "label")
  end

  def test_plain_remove_from_list_still_compacts_without_credential_dependency
    team = "plain"
    create_labels(RecoveryEntry, team, %w[A B C D])
    entry(RecoveryEntry, "B", team).remove_from_list(record_recovery: false)

    assert_equal %w[A C D], view(RecoveryEntry, team)
    assert_equal [1, 2, 3], RecoveryEntry.where(team: team).where.not(position: nil).order(:position).pluck(:position)
    assert_nil entry(RecoveryEntry, "B", team).position
  end

  def test_only_left_neighbor_survives_auto_places_after_it
    team = "one-left"
    create_labels(RecoveryEntry, team, %w[A B C])
    token = entry(RecoveryEntry, "B", team).pause_from_list!["credential_token"]
    entry(RecoveryEntry, "C", team).remove_from_list(record_recovery: false)

    restored = entry(RecoveryEntry, "B", team).restore_from_recovery!(token)
    assert_equal %w[A B], view(RecoveryEntry, team)
    assert_equal "after_left", restored.dig("resolution", "strategy")
    assert_equal "A", restored.dig("actual_adjacency", "higher", "label")
  end

  def test_only_right_neighbor_survives_auto_places_before_it
    team = "one-right"
    create_labels(RecoveryEntry, team, %w[A B C])
    token = entry(RecoveryEntry, "B", team).pause_from_list!["credential_token"]
    entry(RecoveryEntry, "A", team).remove_from_list(record_recovery: false)

    restored = entry(RecoveryEntry, "B", team).restore_from_recovery!(token)
    assert_equal %w[B C], view(RecoveryEntry, team)
    assert_equal "before_right", restored.dig("resolution", "strategy")
    assert_equal "C", restored.dig("actual_adjacency", "lower", "label")
  end

  def test_explicit_direction_when_only_one_side_remains
    team = "direction"
    create_labels(RecoveryEntry, team, %w[A B C])
    token = entry(RecoveryEntry, "B", team).pause_from_list!["credential_token"]
    entry(RecoveryEntry, "A", team).remove_from_list(record_recovery: false)

    restored = entry(RecoveryEntry, "B", team).restore_from_recovery!(token, direction: :before_right)
    assert_equal %w[B C], view(RecoveryEntry, team)
    assert_equal true, restored.dig("resolution", "reviewed")
    assert_equal "before_right", restored.dig("resolution", "strategy")
    assert_equal "reviewed_before_right", restored.dig("resolution", "decision", "strategy")
  end

  def test_explicit_direction_on_missing_side_returns_review_without_mutation
    team = "direction-missing"
    create_labels(RecoveryEntry, team, %w[A B C])
    token = entry(RecoveryEntry, "B", team).pause_from_list!["credential_token"]
    entry(RecoveryEntry, "A", team).remove_from_list(record_recovery: false)
    entry(RecoveryEntry, "C", team).remove_from_list(record_recovery: false)

    receipt = entry(RecoveryEntry, "B", team).restore_from_recovery(token, direction: :before_right)
    assert_equal "reference_unavailable", receipt["status"]
    assert_equal %w[], view(RecoveryEntry, team)
    assert_equal "held", RecoveryEntry.recovery_credential(token)["status"]
  end

  def test_flipped_neighbors_require_explicit_review_and_then_honor_direction
    team = "reverse"
    create_labels(RecoveryEntry, team, %w[A B C])
    token = entry(RecoveryEntry, "B", team).pause_from_list!["credential_token"]
    entry(RecoveryEntry, "C", team).move_to_top
    assert_equal %w[C A], view(RecoveryEntry, team)

    review = entry(RecoveryEntry, "B", team).restore_from_recovery(token)
    assert_equal "review_required", review["status"]
    assert_equal "neighbor_order_changed", review["reason"]
    assert_equal %w[C A], view(RecoveryEntry, team)
    assert_equal "held", RecoveryEntry.recovery_credential(token)["status"]

    error = assert_raises(ActiveRecord::Acts::List::Recovery::ReviewRequiredError) do
      entry(RecoveryEntry, "B", team).restore_from_recovery!(token)
    end
    assert_equal "neighbor_order_changed", error.receipt["reason"]

    restored = entry(RecoveryEntry, "B", team).restore_from_recovery!(token, direction: :after_right)
    assert_equal %w[C B A], view(RecoveryEntry, team)
    assert_equal true, restored.dig("resolution", "reviewed")
    assert_equal %w[C A], [
      restored.dig("actual_adjacency", "higher", "label"),
      restored.dig("actual_adjacency", "lower", "label")
    ]
  end

  def test_credential_from_another_queue_does_not_touch_new_queue_members
    origin = "origin-q"
    other = "other-q"
    create_labels(RecoveryEntry, origin, %w[A B C])
    create_labels(RecoveryEntry, other, %w[D E])
    token = entry(RecoveryEntry, "B", origin).pause_from_list!["credential_token"]

    cross = entry(RecoveryEntry, "D", other).restore_from_recovery(token)
    assert_equal "scope_mismatch", cross["status"]
    assert_equal ActiveRecord::Acts::List::Recovery.canonical_json("team" => origin), cross["credential_scope"]
    assert_equal ActiveRecord::Acts::List::Recovery.canonical_json("team" => other), cross["attempted_scope"]
    assert_equal %w[A C], view(RecoveryEntry, origin)
    assert_equal %w[D E], view(RecoveryEntry, other)

    restored = entry(RecoveryEntry, "B", origin).restore_from_recovery!(token)
    assert_equal %w[A B C], view(RecoveryEntry, origin)
    assert_equal %w[D E], view(RecoveryEntry, other)
  end

  def test_two_consecutive_pauses_keep_each_real_position_and_are_queryable
    team = "twice"
    create_labels(RecoveryEntry, team, %w[A B C])
    first = entry(RecoveryEntry, "B", team).pause_from_list!
    first_token = first["credential_token"]
    assert_equal 2, first["position_before"]
    assert_equal %w[A C], [
      first["original_neighbors"]["left"]["label"],
      first["original_neighbors"]["right"]["label"]
    ]
    entry(RecoveryEntry, "B", team).restore_from_recovery!(first_token)
    assert_equal %w[A B C], view(RecoveryEntry, team)

    # Rearrange the queue so B's true position and left neighbour change.
    RecoveryEntry.create!(label: "X", team: team).insert_at(1)          # X A B C
    RecoveryEntry.create!(label: "Y", team: team).insert_at(3)          # X A Y B C
    assert_equal %w[X A Y B C], view(RecoveryEntry, team)

    b = entry(RecoveryEntry, "B", team)
    assert_equal 4, b.current_position
    second = b.pause_from_list!
    second_token = second["credential_token"]

    assert_equal 4, second["position_before"]
    assert_equal "Y", second["original_neighbors"]["left"]["label"]
    assert_equal "C", second["original_neighbors"]["right"]["label"]

    history = entry(RecoveryEntry, "B", team).recovery_pause_history
    assert_equal [first_token, second_token], history.map { |credential| credential["token"] }
    assert_equal ["restored", "held"], history.map { |credential| credential["status"] }
    assert_equal "held", entry(RecoveryEntry, "B", team).recovery_pause_status

    # Earlier pause holding state is independently queryable for the notice review.
    assert_equal "restored", RecoveryEntry.recovery_credential(first_token)["status"]
    assert_equal 2, RecoveryEntry.recovery_credential(first_token)["position_before"]
    assert_equal "A", RecoveryEntry.recovery_credential(first_token)["left"]["label"]
    assert_equal "held", RecoveryEntry.recovery_credential(second_token)["status"]
    assert_equal 4, RecoveryEntry.recovery_credential(second_token)["position_before"]
  end

  def test_group_pause_then_individual_restore_uses_relations_on_later_group_restore
    team = "group"
    create_labels(RecoveryEntry, team, %w[A B C])
    group = RecoveryEntry.pause_recovery_group!(
      [entry(RecoveryEntry, "B", team), entry(RecoveryEntry, "C", team)]
    )
    plan_token = group["plan_token"]
    b_token = group["credentials"][0]["credential_token"]
    c_token = group["credentials"][1]["credential_token"]

    assert_equal %w[A], view(RecoveryEntry, team)
    assert_equal [["B", "C"]], group["relations"].map { |edge| [edge["from_label"], edge["to_label"]] }
    assert_equal "paused_group_order", group["relations"].first["kind"]

    # A is moved away while B and C remain staged.
    entry(RecoveryEntry, "A", team).remove_from_list(record_recovery: false)

    single_b = entry(RecoveryEntry, "B", team).restore_from_recovery!(b_token)
    assert_equal "fallback_bottom", single_b.dig("resolution", "strategy")
    assert_includes single_b["unusable_references"].map { |ref| ref["label"] }, "C"
    assert_equal %w[B], view(RecoveryEntry, team)
    refute entry(RecoveryEntry, "C", team).in_list?

    receipt = RecoveryEntry.restore_recovery_plan(plan_token)
    assert_equal "completed", receipt["status"]
    assert_equal %w[B C], view(RecoveryEntry, team)
    assert_equal true, receipt["results"][0]["idempotent"]
    assert_equal "after_left", receipt["results"][1].dig("resolution", "strategy")
    assert_equal "B", receipt["results"][1].dig("resolution", "decision", "insert_after", "label")
    assert_equal "B", receipt["results"][1].dig("actual_adjacency", "higher", "label")
    assert_equal [b_token, c_token], receipt["credential_tokens"]
  end

  def test_group_restore_all_at_once_keeps_b_before_c_from_identity_relations
    team = "group-all"
    create_labels(RecoveryEntry, team, %w[A B C])
    group = RecoveryEntry.pause_recovery_group!(
      [entry(RecoveryEntry, "B", team), entry(RecoveryEntry, "C", team)]
    )

    receipt = RecoveryEntry.restore_recovery_plan(group["plan_token"])
    assert_equal "completed", receipt["status"]
    assert_equal %w[A B C], view(RecoveryEntry, team)
    assert_equal "A", receipt["results"][0].dig("actual_adjacency", "higher", "label")
    assert_equal "B", receipt["results"][1].dig("actual_adjacency", "higher", "label")
  end

  def test_group_member_accepted_by_another_queue_flags_unusable_old_reference
    origin = "group-queue"
    other = "accepted-queue"
    create_labels(RecoveryEntry, origin, %w[A B C])
    group = RecoveryEntry.pause_recovery_group!(
      [entry(RecoveryEntry, "B", origin), entry(RecoveryEntry, "C", origin)]
    )

    # C is accepted into another queue before the plan is resumed. B's old
    # right reference (C) and C's own anchor are no longer usable here.
    c = entry(RecoveryEntry, "C", origin)
    c.update_columns(team: other, position: 1)

    receipt = RecoveryEntry.restore_recovery_plan(group["plan_token"])
    assert_equal "partial", receipt["status"]

    assert_equal %w[A B], view(RecoveryEntry, origin)
    assert_equal %w[C], view(RecoveryEntry, other)

    unusable = receipt["unusable_references"]
    assert_includes unusable.map { |ref| ref["label"] }, "C"
    c_reference = unusable.find { |ref| ref["label"] == "C" }
    assert_equal "in_other_queue", c_reference["reason"]
    assert_equal ActiveRecord::Acts::List::Recovery.canonical_json("team" => other), c_reference["current_scope"]

    c_result = receipt["results"].find { |result| result["credential_token"] == group["credentials"][1]["credential_token"] }
    assert_equal "accepted_in_other_queue", c_result["status"]
    assert_equal "blocked", RecoveryEntry.recovery_credential(group["credentials"][1]["credential_token"])["status"]
  end

  def test_failed_plan_can_retry_and_does_not_resubmit_restored_event
    team = "retry"
    create_labels(RecoveryFlakyEntry, team, %w[A B C])
    group = RecoveryFlakyEntry.pause_recovery_group!(
      [entry(RecoveryFlakyEntry, "B", team), entry(RecoveryFlakyEntry, "C", team)]
    )
    RecoveryTestEvent.delete_all

    $recovery_test_fail_c = true
    failed = RecoveryFlakyEntry.restore_recovery_plan(group["plan_token"])
    assert_equal "failed", failed["status"]
    assert_equal %w[B], RecoveryTestEvent.order(:id).pluck(:label)
    assert_equal %w[A B], view(RecoveryFlakyEntry, team)

    $recovery_test_fail_c = false
    retried = RecoveryFlakyEntry.restore_recovery_plan(group["plan_token"])
    assert_equal "completed", retried["status"]
    assert_equal true, retried["results"][0]["idempotent"]
    assert_equal "restored", retried["results"][1]["status"]
    assert_equal %w[A B C], view(RecoveryFlakyEntry, team)
    assert_equal %w[B C], RecoveryTestEvent.order(:id).pluck(:label)
  end

  def test_database_backed_credential_round_trip_and_receipt
    team = "db"
    create_labels(RecoveryDbEntry, team, %w[A B C])
    token = entry(RecoveryDbEntry, "B", team).pause_from_list!["credential_token"]

    assert ActiveRecord::Base.connection.data_source_exists?("acts_as_list_recovery_credentials")
    loaded = RecoveryDbEntry.recovery_credential(token)
    assert_equal "held", loaded["status"]
    assert_equal "A", loaded["left"]["label"]
    assert_equal "C", loaded["right"]["label"]

    restored = entry(RecoveryDbEntry, "B", team).restore_from_recovery!(token)
    assert_equal %w[A B C], view(RecoveryDbEntry, team)
    assert_equal "restored", RecoveryDbEntry.recovery_credential(token)["status"]
    assert_equal %w[A C], [
      restored.dig("actual_adjacency", "higher", "label"),
      restored.dig("actual_adjacency", "lower", "label")
    ]

    group_team = "db-group"
    create_labels(RecoveryDbEntry, group_team, %w[A B C])
    db_group = RecoveryDbEntry.pause_recovery_group!(
      [entry(RecoveryDbEntry, "B", group_team), entry(RecoveryDbEntry, "C", group_team)]
    )
    assert_equal "held", RecoveryDbEntry.recovery_plan(db_group["plan_token"])["status"]
    completed = RecoveryDbEntry.restore_recovery_plan(db_group["plan_token"])
    assert_equal "completed", completed["status"]
    assert_equal %w[A B C], view(RecoveryDbEntry, group_team)
  end

  def test_classic_list_operations_remain_available_after_integration
    team = "classic"
    create_labels(RecoveryEntry, team, %w[A B C D])
    b = entry(RecoveryEntry, "B", team)

    b.move_lower
    assert_equal %w[A C B D], view(RecoveryEntry, team)

    entry(RecoveryEntry, "B", team).move_higher
    assert_equal %w[A B C D], view(RecoveryEntry, team)

    entry(RecoveryEntry, "D", team).move_to_top
    assert_equal %w[D A B C], view(RecoveryEntry, team)

    entry(RecoveryEntry, "D", team).move_to_bottom
    assert_equal %w[A B C D], view(RecoveryEntry, team)

    entry(RecoveryEntry, "A", team).insert_at(3)
    assert_equal %w[B C A D], view(RecoveryEntry, team)
  end
end
