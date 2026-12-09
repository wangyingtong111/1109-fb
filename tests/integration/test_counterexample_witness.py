"""Real Lean kernel replay tests for the bounded witness package."""

from __future__ import annotations

import shutil
from pathlib import Path

import pytest

from leanclient.counterexample import (
    IntInterval,
    IntervalSet,
    LeanCertificateRunner,
    PredicateQuery,
    SearchBudget,
    SearchStatus,
    replay_ledger,
    search_earliest,
)


pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(shutil.which("lean") is None, reason="Lean executable is not on PATH"),
]


EXERCISE_DECLARATIONS = """
def counterFault (n : Nat) : Bool := n % 19 == 18 && (n <= 21 || n >= 253)
def okToCheckpoint (n : Nat) : Bool := !counterFault n
""".lstrip()


def test_real_lean_confirms_18_and_replays_ledger() -> None:
    repo_root = Path(__file__).resolve().parents[2]
    ledger_path = repo_root / ".test-counterexample-integration-ledger.json"
    replay_dir = repo_root / ".test-counterexample-replay"
    temporary_paths = [ledger_path, ledger_path.with_name(ledger_path.name + ".tmp")]
    for path in temporary_paths:
        if path.exists():
            path.unlink()
    shutil.rmtree(replay_dir, ignore_errors=True)

    query = PredicateQuery(
        target_name="okToCheckpoint",
        predicate="okToCheckpoint",
        scope=IntervalSet((IntInterval(0, 21),)),
        context_declarations=EXERCISE_DECLARATIONS,
        premise_text="short exercise without added restrictions",
        chunk_width=8,
    )

    try:
        with LeanCertificateRunner(timeout_seconds=60) as runner:
            candidates = runner.scan_candidates(query, direction="ascending")
            assert candidates and candidates[0].value == 18

            result = search_earliest(
                query,
                runner,
                budget=SearchBudget(max_interactions=24, timeout_seconds=60),
                candidates=candidates,
                ledger_path=str(ledger_path),
            )

        assert result.status is SearchStatus.EARLIEST_CONFIRMED
        assert result.earliest_counterexample == 18
        assert result.witness_certificate is not None
        assert result.witness_certificate.runner == "lean-kernel"
        assert IntervalSet(result.certified_intervals).covers_set(
            query.scope.below(18)
        )

        reports = replay_ledger(
            ledger_path,
            output_dir=replay_dir,
            timeout_seconds=60,
        )
        assert len(reports) == 1
        assert reports[0]["replayed"] is True
        assert reports[0]["returncode"] == 0
    finally:
        for path in temporary_paths:
            try:
                path.unlink()
            except FileNotFoundError:
                pass
        shutil.rmtree(replay_dir, ignore_errors=True)
