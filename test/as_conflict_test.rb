# frozen_string_literal: true

# Standalone: only minitest and representable are required, so this file runs
# with the minimal Ruby gem set used by the offline verification environment
# (`ruby -Ilib test/as_conflict_test.rb`).
require "minitest/autorun"
require "representable"
require "representable/hash"

class AsConflictTest < Minitest::Test
  Proof = Struct.new(:id, :origin, :name, :stage, keyword_init: true)

  def new_protocol(&block)
    Class.new(Representable::Decorator) do
      include Representable::Hash
      instance_exec(&block) if block_given?
    end
  end

  def conflict_protocol
    @conflict_protocol ||= new_protocol do
      property :id,     as: :ref
      property :origin, as: :ref
      property :name
    end
  end

  def test_legacy_naming_without_collision_keeps_output_and_parse
    legacy = new_protocol do
      property :id
      property :origin
    end

    object = Proof.new(id: "R1", origin: "import")
    assert_equal({"id" => "R1", "origin" => "import"}, legacy.new(object).to_hash)

    parsed = Proof.new
    legacy.new(parsed).from_hash({"id" => "R2", "origin" => "manual"})
    assert_equal(["R2", "manual"], [parsed.id, parsed.origin])
  end

  def test_ambiguous_shared_ref_raises_diagnostic_naming_both_fields
    object = Proof.new(id: "R1", origin: "import")
    error = assert_raises(Representable::AsConflictError) do
      conflict_protocol.new(object).to_hash
    end

    assert_equal({"ref" => ["id", "origin"]}, error.conflicts)
    assert_equal({"conflict" => {"ref" => ["id", "origin"]}}, error.report)
    assert_includes error.message, "ref"
    assert_includes error.message, "id"
    assert_includes error.message, "origin"
    assert_kind_of RuntimeError, error

    # The failed output run must not touch the business object.
    assert_equal("R1", object.id)
    assert_equal("import", object.origin)
  end

  def test_absent_second_claimant_leaves_ref_to_the_only_active_field
    object = Proof.new(id: "R1", origin: nil)
    assert_equal({"ref" => "R1"}, conflict_protocol.new(object).to_hash(wrap: false).slice("ref"))

    only_id = new_protocol { property :id, as: :ref }
    assert_equal({"ref" => "R1"}, only_id.new(Proof.new(id: "R1", origin: "import")).to_hash)
  end

  def test_report_mode_returns_conflict_payload_instead_of_raising
    object = Proof.new(id: "R1", origin: "import")
    report = conflict_protocol.new(object).to_hash(conflict: :report)
    assert_equal({"conflict" => {"ref" => ["id", "origin"]}}, report)

    parse_report = conflict_protocol.new(Proof.new).from_hash(
      {"ref" => "R1"}, conflict: "report"
    )
    assert_equal({"conflict" => {"ref" => ["id", "origin"]}}, parse_report)
  end

  def test_call_level_attribution_selects_declared_source_for_render
    object = Proof.new(id: "R1", origin: "import")

    assert_equal(
      {"ref" => "R1"},
      conflict_protocol.new(object).to_hash(attribution: {ref: :id})
    )
    assert_equal(
      {"ref" => "import"},
      conflict_protocol.new(object).to_hash(attribution: {"ref" => "origin"})
    )
  end

  def test_contract_attribution_is_order_independent
    id_last = new_protocol do
      property :origin, as: :ref
      property :id,     as: :ref
      as_attribution ref: :id
    end
    assert_equal({"ref" => "R1"}, id_last.new(Proof.new(id: "R1", origin: "import")).to_hash)

    origin_first = new_protocol do
      property :id,     as: :ref
      property :origin, as: :ref
      as_attribution(ref: :origin)
    end
    assert_equal({"ref" => "import"}, origin_first.new(Proof.new(id: "R1", origin: "import")).to_hash)
  end

  def test_as_owner_declaration_wins_regardless_of_generation_order
    origin_owner_first = new_protocol do
      property :origin, as: :ref, as_owner: true
      property :id,     as: :ref
    end
    assert_equal(
      {"ref" => "import"},
      origin_owner_first.new(Proof.new(id: "R1", origin: "import")).to_hash
    )

    id_owner_last = new_protocol do
      property :origin, as: :ref
      property :id,     as: :ref, as_owner: true
    end
    assert_equal(
      {"ref" => "R1"},
      id_owner_last.new(Proof.new(id: "R1", origin: "import")).to_hash
    )
  end

  def test_parse_attribution_updates_only_the_attributed_business_attribute
    representer = conflict_protocol

    target = Proof.new(id: nil, origin: nil)
    representer.new(target).from_hash({"ref" => "R1"}, attribution: {ref: :id})
    assert_equal("R1", target.id)
    assert_nil target.origin

    target = Proof.new(id: "kept", origin: nil)
    representer.new(target).from_hash({"ref" => "import"}, attribution: {ref: "origin"})
    assert_equal("kept", target.id)
    assert_equal("import", target.origin)
  end

  def test_ambiguous_parse_reports_both_positions
    error = assert_raises(Representable::AsConflictError) do
      conflict_protocol.new(Proof.new).from_hash({"ref" => "R1"})
    end
    assert_equal({"ref" => ["id", "origin"]}, error.conflicts)
  end

  def test_participation_ledger_reports_both_actual_positions
    ledger = {}
    target = Proof.new
    conflict_protocol.new(target).from_hash(
      {"ref" => "R1"}, attribution: {ref: :id}, as_report: ledger
    )

    participants = ledger["participants"]["ref"]
    assert_equal(
      [["id", true, false], ["origin", false, true]],
      participants.map { |entry| [entry["name"], entry["selected"], entry["suppressed"]] }
    )
    assert_equal({"ref" => "id"}, ledger["resolutions"])
  end

  def test_conflict_is_repeatable_and_does_not_poison_later_mapping
    object = Proof.new(id: "R1", origin: "import", name: "proof")

    3.times do
      error = assert_raises(Representable::AsConflictError) do
        conflict_protocol.new(object).to_hash
      end
      assert_equal({"ref" => ["id", "origin"]}, error.conflicts)
    end

    resolved = conflict_protocol.new(object).to_hash(attribution: {ref: :id})
    assert_equal({"ref" => "R1", "name" => "proof"}, resolved)
    assert_equal("R1", object.id)
    assert_equal("import", object.origin)
  end

  def test_two_contracts_on_one_object_never_share_external_keys_or_verdict
    id_contract = new_protocol { property :id, as: :ref }
    shared = Proof.new(id: "R1", origin: "import")

    first  = id_contract.new(shared).to_hash
    second = conflict_protocol.new(shared).to_hash(conflict: :report)
    third  = id_contract.new(shared).to_hash

    assert_equal({"ref" => "R1"}, first)
    assert_equal({"conflict" => {"ref" => ["id", "origin"]}}, second)
    assert_equal({"ref" => "R1"}, third)
  end

  def test_a_derived_contract_attribution_does_not_leak_to_another_contract
    attributed = new_protocol do
      property :id,     as: :ref
      property :origin, as: :ref
      as_attribution ref: :origin
    end
    unattributed = conflict_protocol
    shared = Proof.new(id: "R1", origin: "import")

    assert_equal({"ref" => "import"}, attributed.new(shared).to_hash)

    error = assert_raises(Representable::AsConflictError) do
      unattributed.new(shared).to_hash
    end
    assert_equal({"ref" => ["id", "origin"]}, error.conflicts)

    assert_equal({"ref" => "import"}, attributed.new(shared).to_hash)
  end

  def test_dynamic_as_names_are_evaluated_once_per_run_without_prescan
    evaluations = Hash.new(0)
    stage_reads = Hash.new(0)
    stage_object = Struct.new(:id, :origin, :stage) do
      define_method(:read_stage) do
        stage_reads[:count] += 1
        stage
      end
    end

    dynamic = Class.new(Representable::Decorator) do
      include Representable::Hash
      property :id, as: lambda { |options|
        evaluations[:id] += 1
        options[:represented].read_stage == :filed ? "ref" : "id_dynamic"
      }
      property :origin, as: lambda { |options|
        evaluations[:origin] += 1
        options[:represented].read_stage == :filed ? "ref" : "origin_dynamic"
      }
    end

    filed = stage_object.new("R1", "import", :filed)
    error = assert_raises(Representable::AsConflictError) { dynamic.new(filed).to_hash }
    assert_equal({"ref" => ["id", "origin"]}, error.conflicts)
    assert_equal(1, evaluations[:id])
    assert_equal(1, evaluations[:origin])
    assert_equal(2, stage_reads[:count])

    evaluations.clear
    draft = stage_object.new("R1", "import", :draft)
    assert_equal(
      {"id_dynamic" => "R1", "origin_dynamic" => "import"},
      dynamic.new(draft).to_hash
    )
    assert_equal(1, evaluations[:id])
    assert_equal(1, evaluations[:origin])
    assert_equal(4, stage_reads[:count])
  end

  def test_invalid_attribution_target_raises_configuration_error
    assert_raises(ArgumentError) do
      conflict_protocol.new(Proof.new).to_hash(attribution: {ref: :missing})
    end
  end
end
