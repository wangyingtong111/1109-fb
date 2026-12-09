"""Acceptance tests for the ring-index exercise.

Run with the project virtual environment (or any Python 3.11+ with pytest)
from the checkout root::

    python -m pytest tests/test_ring_index.py -v

The full Lean-backed check is executed once per module via a session-scoped
fixture; the remaining tests also exercise the pure-Python branch logic
directly so they stay fast and independent.
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from ring_index import (  # noqa: E402
    CASE_COUNT,
    generate_cases,
    run_checks,
)
from ring_index.cases import REQUIRED_TAGS  # noqa: E402
from ring_index.model import evaluate_case, exhaustive_sweep  # noqa: E402


@pytest.fixture(scope="module")
def report():
    return run_checks(write_report=False)


def test_case_matrix_has_exactly_160_independent_records():
    cases = generate_cases()
    assert len(cases) == CASE_COUNT == 160
    assert len({case.cid for case in cases}) == 160
    assert len({case.n for case in cases}) == 40
    for tag in REQUIRED_TAGS:
        assert any(tag in case.tags for case in cases), tag
    assert any(case.n == 1 for case in cases)
    assert any(case.family == "seam_forward_exact" and case.i + case.d == case.n
               for case in cases)
    assert any(case.family == "full_turn_same" and case.i == 0 and case.d == case.n
               for case in cases)


def test_python_model_roundtrip_for_every_case():
    for case in generate_cases():
        result = evaluate_case(case)
        assert result.roundtrip_ok, case.cid
        assert result.back == case.i


def test_naive_decomposition_sticks_at_zero_on_headline_seam():
    headline = next(c for c in generate_cases() if c.cid == "n005-seam_forward_exact")
    result = evaluate_case(headline)
    assert result.fwd == 0
    assert result.back == 4
    assert result.naive == 0
    assert result.naive_returns_start is False


def test_exhaustive_small_ring_sweep():
    assert exhaustive_sweep(max_n=8) == 444


def test_branches_do_not_inherit_other_size_status():
    cases = generate_cases()
    first_pass = {case.cid: evaluate_case(case).status for case in cases}
    reversed_pass = {case.cid: evaluate_case(case).status for case in reversed(cases)}
    shuffled = list(cases)
    import random

    random.Random(7).shuffle(shuffled)
    shuffled_pass = {case.cid: evaluate_case(case).status for case in shuffled}
    assert first_pass == reversed_pass == shuffled_pass
    assert all(status == "PASS" for status in first_pass.values())

    n5 = next(c for c in cases if c.cid == "n005-seam_forward_exact")
    n6 = next(c for c in cases if c.cid == "n006-seam_forward_exact")
    assert evaluate_case(n5).back == 4
    assert evaluate_case(n6).back == 5


def test_full_lean_check_passes_budgets(report):
    assert report.errors == [], report.errors
    assert report.ok is True, report.summary_lines()
    assert report.case_count == 160
    assert report.passed == 160
    assert report.failed_cids == []
    assert report.budgets["time_ok"] is True
    assert report.timings_s["total_s"] < 12.0
    assert report.budgets["memory_ok"] is True
    assert report.memory["peak_traced_bytes"] < 16 * 1024 * 1024
    assert report.independence_audit["verdict"] == "INDEPENDENT"


def test_main_theorems_certified_without_sorry(report):
    certified = report.proof_gate["certified_theorems"]
    assert certified is not None
    assert all(certified.values())
    for name, axioms in report.proof_gate["axioms"].items():
        if name.startswith("ring") or name in {
            "readAt_after_roundtrip",
            "roundtrip_index_with_range",
            "naive_nat_roundtrip_of_in_bounds",
            "naive_nat_candidate_seam_counterexample",
            "ring_correct_on_same_seam_witness",
        }:
            assert "sorryAx" not in axioms, name


def test_missing_premise_candidate_is_explicitly_unproven(report):
    candidate = report.candidate
    assert candidate["id"] == "candidate_naive_nat_roundtrip"
    assert candidate["status"] == "UNPROVEN"
    assert "sorryAx" in candidate["axioms"]
    assert "p.val + d < n" in candidate["missing_premise"]


if __name__ == "__main__":
    failures = 0
    for name, fn in list(globals().items()):
        if name.startswith("test_") and callable(fn):
            try:
                if name == "test_full_lean_check_passes_budgets":
                    module_report = run_checks(write_report=False)
                    fn(module_report)
                elif name == "test_main_theorems_certified_without_sorry":
                    module_report = run_checks(write_report=False)
                    fn(module_report)
                elif name == "test_missing_premise_candidate_is_explicitly_unproven":
                    module_report = run_checks(write_report=False)
                    fn(module_report)
                else:
                    fn()
                print(f"PASS {name}")
            except Exception as exc:  # noqa: BLE001
                failures += 1
                print(f"FAIL {name}: {exc}")
    raise SystemExit(1 if failures else 0)
