"""Acceptance tests for the question-74923 thermal reuse workflow.

These tests encode the task's quantitative gates directly:

* every round matches a brand-new double-precision reference with key heat
  transfer error below 1e-6;
* the two adjacent micro rounds reuse the constructed hierarchy and are
  confirmed healthy;
* the connectivity-crossing round shows degraded stale reuse and recovers
  normal convergence after a fresh construction;
* an illegal coefficient round is rejected without touching the previous
  good round, and later legal rounds proceed;
* the same parameters with a second initial guess hit the identical matrix
  fingerprint and the same solution;
* archived round data re-checks the original solution;
* the micro interval saves at least 30% construction time versus building
  fresh every step;
* 120 rounds keep at most one coarse stack live in the Python registry;
* the native ASan lifecycle probe is clean, bounded and its canary proves
  ASan detection.
"""

from __future__ import annotations

import shutil
import uuid
from pathlib import Path

import sys

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT))

from thermal_reuse.model import (  # noqa: E402
    InvalidCoefficientError,
    RoundParams,
    ThermalGridModel,
    gate_conductivity,
)
from thermal_reuse.native_probe import find_clangxx, run_asan_evidence  # noqa: E402
from thermal_reuse.workflow import (  # noqa: E402
    ThermalReuseWorkflow,
    canonical_sequence,
    run_memory_stress,
    run_timing_benchmark,
)


@pytest.fixture()
def tmp_dir() -> Path:
    """Workspace-local per-test directory (avoids system TMP ACL issues)."""
    root = REPO_ROOT / ".test_tmp"
    root.mkdir(parents=True, exist_ok=True)
    path = root / f"case-{uuid.uuid4().hex[:12]}"
    path.mkdir(parents=True, exist_ok=True)
    try:
        yield path
    finally:
        shutil.rmtree(path, ignore_errors=True)


def test_threshold_law_crosses_connectivity():
    assert gate_conductivity(0.50010) > 0.999
    assert gate_conductivity(0.49990) < 1.0e-7
    model = ThermalGridModel(nx=64, ny=48)
    open_system = model.assemble(RoundParams("open", gate_q=0.50010, seg_k=0.98))
    closed_system = model.assemble(RoundParams("closed", gate_q=0.49990, seg_k=0.98))
    assert open_system.connectivity["gate_active"] is True
    assert open_system.connectivity["n_components"] == 1
    assert closed_system.connectivity["gate_active"] is False
    assert closed_system.connectivity["n_components"] > 1
    assert open_system.connectivity["signature"] != closed_system.connectivity["signature"]


def test_illegal_coefficient_raises_at_validation():
    params = RoundParams("bad", gate_q=0.5, seg_k=0.9, gate_k_override=-2.0)
    with pytest.raises(InvalidCoefficientError) as excinfo:
        params.validate()
    assert "R03" not in str(excinfo.value) or excinfo.value.round_id == "bad"
    bad_seg = RoundParams("bad-seg", gate_q=0.5, seg_k=float("nan"))
    with pytest.raises(InvalidCoefficientError):
        bad_seg.validate()


def test_canonical_sequence_decisions_and_accuracy(tmp_dir):
    results = tmp_dir / "results"
    workflow = ThermalReuseWorkflow(results_dir=results, nx=72, ny=54)
    outcome = workflow.run_canonical_sequence()
    registry = workflow.registry

    expected_ids = [params.round_id for params in canonical_sequence()]
    assert registry.order == expected_ids

    r00 = registry.query("R00")
    r01 = registry.query("R01")
    r02 = registry.query("R02")
    r03 = registry.query("R03")
    r04 = registry.query("R04")
    r05 = registry.query("R05")
    r06 = registry.query("R06-DUAL")

    assert r00.decision == "initial_fresh"
    assert r01.decision == "reuse_confirmed"
    assert r02.decision == "reuse_confirmed"
    assert r01.confirmation["probe_healthy"] is True
    assert r02.confirmation["probe_healthy"] is True

    assert r03.status == "rejected"
    assert r03.decision == "rejected"
    assert "illegal" in r03.reason or "must be finite" in r03.reason
    # The previous good round remains fully queryable after the rejection.
    assert registry.query("R02").status == "accepted"
    assert registry.last_accepted_id == "R06-DUAL"

    assert r04.decision == "rebuild_after_connectivity_confirmation"
    assert r04.confirmation["connectivity_signature_changed"] is True
    stale_diag = r04.confirmation["blind_reuse_diagnostic"]
    fresh_diag = r04.confirmation["fresh_vcycle_diagnostic"]
    assert stale_diag["iterations"] > fresh_diag["iterations"]
    assert r04.confirmation["iteration_speedup"] > 1.1
    # The rebuilt round converges with the tight CG production path.
    assert r04.solve["iterations"] <= 40

    assert r05.decision == "reuse_confirmed"
    assert r05.status == "accepted"

    # Every accepted round matches a brand-new double-precision reference
    # with key heat-transfer relative error below one part per million.
    for record in (r00, r01, r02, r04, r05, r06):
        verification = record.verification
        assert verification["passed_1e6"] is True, (
            record.round_id, verification.get("q_rel_error")
        )
        assert verification["q_rel_error"] < 1.0e-6
        assert verification["fingerprint_match"] is True
    max_error = max(
        record.verification["q_rel_error"]
        for record in (r00, r01, r02, r04, r05, r06)
    )
    assert max_error < 1.0e-6

    # Same material parameters + second initial guess: identical system and
    # identical solution, not an accidental convergence curve.
    assert r06.confirmation["same_discrete_system_fingerprint"] is True
    assert r06.confirmation["solution_rel_diff_vs_R04"] < 1.0e-7

    # Archival artifacts exist for every accepted round.
    for round_id in ("R00", "R01", "R02", "R04", "R05", "R06-DUAL"):
        assert (results / "rounds" / f"{round_id}.npz").is_file()
        assert (results / "rounds" / f"{round_id}.json").is_file()
    assert (results / "round_ledger.json").is_file()
    assert (results / "round_ledger.csv").is_file()
    assert (results / "scenario_table.txt").is_file()

    # Re-checking from the stored round data reproduces the solution/Q.
    recheck = workflow.recheck_all()
    assert recheck["all_passed"] is True
    for round_id, item in recheck["rounds"].items():
        assert item["passed"] is True, (round_id, item)
        assert item["q_rel_error"] < 1.0e-6
        assert item["fingerprint_match"] is True


def test_recheck_single_round_from_archive(tmp_dir):
    workflow = ThermalReuseWorkflow(results_dir=tmp_dir, nx=64, ny=48)
    workflow.run_canonical_sequence()
    result = workflow.recheck_round("R04")
    assert result["passed"] is True
    assert result["q_rel_error"] < 1.0e-6
    assert result["residual_relative"] < 1.0e-8


def test_timing_saving_at_least_thirty_percent(tmp_dir):
    timing = run_timing_benchmark(
        results_dir=tmp_dir, nx=140, ny=100, micro_steps=4, repeats=3
    )
    assert timing["saves_at_least_30pct"] is True
    assert timing["construction_saving_fraction"] >= 0.30
    # The hierarchy construction itself is reused far more cheaply.
    assert timing["setup_only_saving_fraction"] >= 0.50


def test_120_round_stress_keeps_one_coarse_stack(tmp_dir):
    stress = run_memory_stress(
        results_dir=tmp_dir, n_rounds=120, nx=64, ny=48
    )
    assert stress["ok"] is True
    assert stress["records"] == 120
    assert stress["accepted"] == 115
    assert stress["rejected"] == 5
    assert stress["registry_retained_hierarchy_count"] == 0
    assert stress["max_simultaneous_active_generations"] == 1
    assert stress["active_stack_bytes_constant"] is True
    assert stress["active_stack_bytes_series_max"] == stress["active_stack_bytes_series_min"]
    # No linear memory accumulation across the hundred rounds.
    assert stress["rss_drift_mb"] < 128.0
    assert stress["previous_good_queryable"] is True


@pytest.mark.skipif(find_clangxx() is None, reason="clang++/ASan toolchain unavailable")
def test_native_asan_lifecycle_evidence(tmp_dir):
    evidence = run_asan_evidence(tmp_dir, rounds=120)
    assert evidence.available is True
    assert evidence.ok is True
    summary = evidence.summary
    assert summary["rounds"] == 120
    assert summary["invariant"] == "OK"
    assert summary["peak_live_blocks"] == 4
    assert summary["peak_live_bytes"] == summary["one_generation_bytes"]
    assert summary["peak_live_bytes"] < summary["naive_retained_bytes_per_round_policy"] / 50
    assert evidence.clean_asan_errors == []
    assert evidence.canary_detected_overflow is True
    assert Path(evidence.clean_log).is_file()
    assert Path(evidence.canary_log).is_file()
    clean_log = Path(evidence.clean_log).read_text(encoding="utf-8", errors="replace")
    assert "NATIVE_LIFECYCLE_EVIDENCE_OK" in clean_log
    assert "EVENT reuse round=119" in clean_log
