"""Unit tests for context-bound earliest-counterexample state machine."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from leanclient.counterexample import (
    CandidateObservation,
    CertificateLedger,
    FakeKernelRunner,
    IntInterval,
    IntervalSet,
    PredicateQuery,
    SearchBudget,
    SearchStatus,
    search_earliest,
)
from leanclient.counterexample.testing import scan_python_candidates


pytestmark = pytest.mark.unit


FAULT_VALUES = {18, 265, 284, 303, 322, 341, 360, 379, 398, 417, 436, 455, 474, 493, 512}


def make_query(
    *,
    start: int = 0,
    end: int = 519,
    segments: list[tuple[int, int]] | None = None,
    declarations: str = "def okToCheckpoint (n : Nat) : Bool := true",
    premise_text: str = "same exercise premises",
    chunk_width: int = 16,
    target_name: str = "okToCheckpoint",
) -> PredicateQuery:
    scope = (
        IntervalSet.from_segments(segments)
        if segments is not None
        else IntervalSet((IntInterval(start, end),))
    )
    return PredicateQuery(
        target_name=target_name,
        predicate="okToCheckpoint",
        scope=scope,
        context_declarations=declarations,
        premise_text=premise_text,
        chunk_width=chunk_width,
    )


def test_interval_set_normalizes_overlaps_and_preserves_gaps() -> None:
    scope = IntervalSet.from_segments([(0, 10), (5, 20), (30, 40)])

    assert [interval.to_dict() for interval in scope.intervals] == [
        {"start": 0, "end": 20},
        {"start": 30, "end": 40},
    ]
    assert scope.covers(IntInterval(0, 20))
    assert not scope.covers(IntInterval(21, 29))
    assert scope.contains(20) and scope.contains(30) and not scope.contains(25)
    assert IntInterval(8, 3).is_empty
    assert list(scope.chunks(10))[0] == IntInterval(0, 9)


def test_earliest_confirmed_ignores_descending_later_failure() -> None:
    query = make_query()
    runner = FakeKernelRunner(FAULT_VALUES)
    result = search_earliest(
        query,
        runner,
        budget=SearchBudget(max_interactions=40),
        candidates=[
            CandidateObservation(512, source="lean_eval", direction="descending"),
            CandidateObservation(18, source="lean_eval", direction="ascending"),
        ],
    )

    assert result.status is SearchStatus.EARLIEST_CONFIRMED
    assert result.earliest_counterexample == 18
    assert result.possible_counterexample is None
    assert result.witness_certificate is not None
    assert result.witness_certificate.kind == "point_fails"
    assert result.witness_certificate.value == 18
    assert result.witness_certificate.context_key == query.context_key

    certified = IntervalSet(result.certified_intervals)
    assert certified.covers_set(query.scope.below(18))
    assert not any(
        request.kind == "point_failure" and request.value == 512
        for request in runner.calls
    )
    assert json.loads(result.to_json())["earliest_counterexample"] == 18


def test_overlapping_and_disjoint_segments_use_current_scope() -> None:
    query = make_query(segments=[(0, 21), (10, 30), (253, 519)])
    runner = FakeKernelRunner(FAULT_VALUES)

    result = search_earliest(
        query, runner, budget=SearchBudget(max_interactions=40), candidates=[512]
    )

    assert result.status is SearchStatus.EARLIEST_CONFIRMED
    assert result.earliest_counterexample == 18
    assert IntervalSet(result.certified_intervals).covers_set(
        query.scope.below(18)
    )


def test_empty_range_and_all_holds_have_distinct_no_exception_result() -> None:
    empty_query = make_query(start=8, end=3)
    empty_result = search_earliest(
        empty_query, FakeKernelRunner({18}), budget=SearchBudget()
    )
    assert empty_result.status is SearchStatus.NO_COUNTEREXAMPLE
    assert empty_result.interactions_used == 0
    assert empty_result.certificates[0].kind == "empty_scope"

    query = make_query(start=0, end=7, chunk_width=2)
    runner = FakeKernelRunner(set())
    result = search_earliest(query, runner, budget=SearchBudget(max_interactions=10))

    assert result.status is SearchStatus.NO_COUNTEREXAMPLE
    assert result.earliest_counterexample is None
    assert result.interactions_used == 4
    assert IntervalSet(result.certified_intervals).covers(query.scope.intervals[0])


def test_singleton_boundary_equality_is_earliest_and_only_value() -> None:
    query = make_query(start=18, end=18, chunk_width=1)
    runner = FakeKernelRunner({18})

    result = search_earliest(
        query, runner, budget=SearchBudget(max_interactions=8), candidates=[18]
    )

    assert result.status is SearchStatus.EARLIEST_CONFIRMED
    assert result.earliest_counterexample == 18
    assert result.witness_certificate is not None
    assert result.witness_certificate.value == 18
    assert not result.query.scope.below(18).intervals
    assert any(
        request.kind == "point_failure" and request.value == 18
        for request in runner.calls
    )


def test_execution_only_candidate_with_complete_left_coverage_is_possible() -> None:
    query = make_query(start=0, end=31, chunk_width=18)
    runner = FakeKernelRunner(set(), unknown_intervals=[IntInterval(18, 31)])

    result = search_earliest(
        query,
        runner,
        budget=SearchBudget(max_interactions=10),
        candidates=[CandidateObservation(18, source="lean_eval", direction="ascending")],
    )

    assert result.status is SearchStatus.POSSIBLE_COUNTEREXAMPLE
    assert result.possible_counterexample == 18
    assert result.earliest_counterexample is None
    assert result.witness_certificate is None
    assert result.candidates[0].source == "lean_eval"


def test_unconfirmed_small_earlier_gap_is_not_promoted() -> None:
    query = make_query(start=0, end=21, chunk_width=8)
    runner = FakeKernelRunner(
        faults={18}, unknown_intervals=[IntInterval(16, 17)]
    )

    result = search_earliest(
        query, runner, budget=SearchBudget(max_interactions=20), candidates=[18]
    )

    assert result.status is SearchStatus.EARLIER_INTERVAL_UNCERTAIN
    assert result.earliest_counterexample is None
    assert result.witness_certificate is None
    assert result.blocked_interval is not None
    assert result.blocked_interval.start <= 17
    assert "kernel" in result.message.lower() or "coverage" in result.message.lower()


def test_budget_exhaustion_keeps_confirmed_subinterval() -> None:
    query = make_query(start=0, end=519, chunk_width=32)
    runner = FakeKernelRunner(FAULT_VALUES)

    result = search_earliest(
        query, runner, budget=SearchBudget(max_interactions=2)
    )

    assert result.status is SearchStatus.PARTIAL
    assert result.interactions_used == 2
    assert result.certified_intervals
    assert all(certificate.kind != "point_fails" for certificate in result.certificates)
    serialized = json.loads(result.to_json())
    assert serialized["status"] == "partial_certified"


def test_ledger_reuses_same_context_range_but_not_changed_premises() -> None:
    repo_root = Path(__file__).resolve().parents[2]
    ledger_path = repo_root / ".test-counterexample-ledger.json"
    temporary_path = repo_root / ".test-counterexample-ledger.json.tmp"
    for path in (ledger_path, temporary_path):
        if path.exists():
            path.unlink()
    try:
        _run_ledger_reuse_scenario(ledger_path)
    finally:
        for path in (ledger_path, temporary_path):
            try:
                path.unlink()
            except FileNotFoundError:
                pass


def _run_ledger_reuse_scenario(ledger_path: Path) -> None:
    context_a = "def okToCheckpoint (n : Nat) : Bool := n != 18"
    query_a = make_query(start=0, end=21, chunk_width=8, declarations=context_a)
    first = search_earliest(
        query_a,
        FakeKernelRunner({18}),
        budget=SearchBudget(max_interactions=20),
        ledger_path=str(ledger_path),
    )
    assert first.status is SearchStatus.EARLIEST_CONFIRMED
    assert first.earliest_counterexample == 18

    persisted = CertificateLedger(ledger_path)
    assert len(persisted.certificates) >= 4

    changed_query = make_query(
        start=0,
        end=21,
        chunk_width=8,
        declarations=context_a + "\ndef extraRestriction (n : Nat) : Bool := n < 100",
        premise_text="added restriction extraRestriction",
    )
    changed = search_earliest(
        changed_query,
        FakeKernelRunner({18}),
        budget=SearchBudget(max_interactions=20),
        ledger_path=str(ledger_path),
    )
    assert changed.status is SearchStatus.EARLIEST_CONFIRMED
    assert changed.query.context_key != query_a.context_key
    assert all(
        certificate.context_key == changed_query.context_key
        for certificate in changed.certificates
    )

    adjusted_query = make_query(
        start=10,
        end=21,
        chunk_width=8,
        declarations=context_a,
        premise_text="same exercise premises",
    )
    reuse_runner = FakeKernelRunner({18})
    adjusted = search_earliest(
        adjusted_query,
        reuse_runner,
        budget=SearchBudget(max_interactions=20),
        ledger_path=str(ledger_path),
    )
    assert adjusted.status is SearchStatus.EARLIEST_CONFIRMED
    assert adjusted.earliest_counterexample == 18
    assert adjusted.witness_certificate is not None
    assert adjusted.witness_certificate.context_key == query_a.context_key
    assert not any(
        request.kind == "point_failure" and request.value == 18
        for request in reuse_runner.calls
    )
    assert CertificateLedger(ledger_path).export_replay_source(query_a.context_key)


def test_python_scan_is_only_candidate_observation() -> None:
    def predicate(value: int) -> bool:
        return not (value % 19 == 18 and (value <= 21 or value >= 253))

    ascending = scan_python_candidates(predicate, 0, 519, direction="ascending")
    descending = scan_python_candidates(predicate, 0, 519, direction="descending")

    assert ascending[0].value == 18
    assert descending[0].value == 512
    assert ascending[0].source == "python_execution"
