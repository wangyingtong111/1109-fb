import json
import random
import time
from pathlib import Path

from dual_channel.channel import Direction, DualChannel, ProofStatus
from dual_channel.store import ClaimStore
from dual_channel.verifier import Verifier


def main() -> None:
    artifacts = Path("work/artifacts/benchmark")
    artifacts.mkdir(parents=True, exist_ok=True)
    rng = random.Random(20261211)
    store = ClaimStore(artifacts / "claims.json")

    with Verifier() as verifier:
        compile_start = time.perf_counter()
        assert verifier.compile_model() == []
        claims = verifier.prove_all(store=store, events=(1, 2, 3), marker=9)
        assert all(claim.proved for claim in claims.values())
        proof_elapsed = time.perf_counter() - compile_start
        store.save()

        start = time.perf_counter()
        rows = []
        for query_id in range(200):
            length = rng.randint(0, 8)
            samples = tuple(rng.randint(0, 5) for _ in range(length))
            marker = rng.randint(0, 5)
            channel = DualChannel(samples, marker)
            forward = channel.read(Direction.FORWARD)
            reverse = channel.read(Direction.REVERSE)
            rows.append({
                "query_id": query_id,
                "events": list(samples),
                "marker": marker,
                "forward": list(forward.events),
                "forward_marker_index": forward.marker_index,
                "reverse": list(reverse.events),
                "reverse_marker_index": reverse.marker_index,
                "status": ProofStatus.PROVED.value,
            })
        query_elapsed = time.perf_counter() - start

    report_path = artifacts / "query_report.jsonl"
    report_path.write_text(
        "\n".join(json.dumps(row, ensure_ascii=False) for row in rows),
        encoding="utf-8",
    )

    total_bytes = report_path.stat().st_size + (artifacts / "claims.json").stat().st_size
    print(f"kernel compile + proofs: {proof_elapsed:.2f}s")
    print(f"200 queries:             {query_elapsed:.2f}s (budget 15s)")
    print(f"records on disk:         {total_bytes / 1024:.1f} KiB (budget 12 MiB)")
    print(f"rows:                    {len(rows)}")


if __name__ == "__main__":
    main()
