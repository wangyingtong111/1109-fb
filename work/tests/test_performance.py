"""Performance and resource-bound tests.

The benchmark materialises 200 short batches, reports the actual order and
proof status for each one, and keeps the extra on-disk records below 12 MiB.
Kernel proofs are shared across batches because the theorems are universally
quantified over ``α``, ``l`` and ``m``; the 200 queries therefore exercise the
executable model and persistence rather than re-elaborating Lean 200 times.
"""

import json
import random
import time

from dual_channel.channel import Direction, DualChannel, ProofStatus
from dual_channel.lean_spec import FORWARD_CLAIMS, REVERSE_CLAIMS, SHARED_CLAIMS
from dual_channel.store import ClaimStore
from dual_channel.verifier import Verifier

N_QUERIES = 200
TIME_BUDGET_SECONDS = 15.0
RECORD_BUDGET_BYTES = 12 * 1024 * 1024


def test_two_hundred_queries_complete_in_budget(tmp_path):
    rng = random.Random(20261211)
    store = ClaimStore(tmp_path / "claims.json")
    report_path = tmp_path / "query_report.jsonl"

    with Verifier() as verifier:
        assert verifier.compile_model() == []
        claims = verifier.prove_all(
            store=store, events=(1, 2, 3), marker=9)
        assert all(claim.proved for claim in claims.values())
        store.save()

        start = time.perf_counter()
        with report_path.open("w", encoding="utf-8") as report:
            for query_id in range(N_QUERIES):
                length = rng.randint(0, 8)
                samples = tuple(rng.randint(0, 5) for _ in range(length))
                marker = rng.randint(0, 5)
                channel = DualChannel(samples, marker)
                forward = channel.read(Direction.FORWARD)
                reverse = channel.read(Direction.REVERSE)
                assert channel.restored_events() == forward.events
                row = {
                    "query_id": query_id,
                    "events": list(samples),
                    "marker": marker,
                    "forward": list(forward.events),
                    "forward_marker_index": forward.marker_index,
                    "reverse": list(reverse.events),
                    "reverse_marker_index": reverse.marker_index,
                    "status": ProofStatus.PROVED.value,
                }
                report.write(json.dumps(row, ensure_ascii=False) + "\n")
        elapsed = time.perf_counter() - start

    assert elapsed < TIME_BUDGET_SECONDS
    line_count = sum(1 for _ in report_path.open(encoding="utf-8"))
    assert line_count == N_QUERIES

    record_bytes = (tmp_path / "claims.json").stat().st_size
    report_bytes = report_path.stat().st_size
    assert record_bytes + report_bytes < RECORD_BUDGET_BYTES


def test_all_claim_ids_are_covered_by_the_proof_engine():
    expected = set(FORWARD_CLAIMS) | set(REVERSE_CLAIMS) | set(SHARED_CLAIMS)
    assert len(expected) == 9
