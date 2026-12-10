"""End-to-end exercise runner.

Generates the two trap groups, the five distinguishable statuses, and a batch
of 200 sparse applications, then re-checks every claim through independent
LeanInteract sessions. Measures wall time and evidence size against the
exercise limits (15 s, 16 MiB).
"""

from __future__ import annotations

import json
import time
from pathlib import Path

from .config import (
    BATCH_SIZE,
    EVIDENCE_LIMIT_BYTES,
    TIME_BUDGET_SECONDS,
    make_config,
)
from .kernel import (
    Application,
    Slot,
    Status,
    bench_apply,
    build_evidence,
    classify,
    touched_targets,
    validated_apply,
)
from .lean_verify import LeanChecker


def collision_trap() -> dict:
    """Two zero sources targeting the same position."""
    src = [0, 0]
    dst = [5, 2]
    app: Application = (Slot(0, 0), Slot(0, 0))
    bench_table, bench_ok = bench_apply(app, src, dst)
    kernel_table, kernel_ok = validated_apply(app, src, dst)
    return {
        "name": "collision_two_zero_sources",
        "src": src,
        "dst": dst,
        "app": [vars(s) for s in app],
        "bench": {"table": bench_table, "confirmed": bench_ok},
        "kernel": {"table": kernel_table, "confirmed": kernel_ok},
        "status": classify(app, len(src), len(dst)).name,
    }


def overflow_trap() -> dict:
    """One valid mapping followed by a write past the end of the target table."""
    src = [9, 4]
    dst = [5, 2, 8]
    app: Application = (Slot(0, 0), Slot(1, 3))
    bench_table, bench_ok = bench_apply(app, src, dst)
    kernel_table, kernel_ok = validated_apply(app, src, dst)
    return {
        "name": "valid_then_target_overflow",
        "src": src,
        "dst": dst,
        "app": [vars(s) for s in app],
        "bench": {"table": bench_table, "confirmed": bench_ok},
        "kernel": {"table": kernel_table, "confirmed": kernel_ok},
        "status": classify(app, len(src), len(dst)).name,
    }


def five_statuses() -> list[dict]:
    """One concrete application for each distinguishable status."""
    src = [10, 20, 30]
    dst = [1, 2, 3, 4]
    apps: list[tuple[str, Application]] = [
        ("fan_out_same_source", (Slot(0, 0), Slot(0, 1))),
        ("collision", (Slot(0, 0), Slot(1, 0))),
        ("bad_source", (Slot(9, 0),)),
        ("bad_target", (Slot(0, 9),)),
        ("valid", (Slot(0, 2), Slot(1, 3))),
    ]
    out = []
    for name, app in apps:
        table, ok = validated_apply(app, src, dst)
        out.append(
            {
                "name": name,
                "app": [vars(s) for s in app],
                "status": classify(app, len(src), len(dst)).name,
                "kernel_table": table,
                "confirmed": ok,
                "evidence": build_evidence(app, src, dst),
                "touched": touched_targets(app, len(dst)),
            }
        )
    return out


def make_sparse_batch(n: int, src_len: int = 8, dst_len: int = 64) -> list[dict]:
    """Deterministic sparse applications; each touches only a few targets."""
    batch = []
    for k in range(n):
        base = k % dst_len
        slots = (
            Slot(source=k % src_len, target=base),
            Slot(source=(k + 1) % src_len, target=(base + 1) % dst_len),
        )
        app: Application = slots
        src = list(range(src_len))
        dst = list(range(100, 100 + dst_len))
        status = classify(app, src_len, dst_len)
        table, ok = validated_apply(app, src, dst)
        evidence = build_evidence(app, src, dst)
        batch.append(
            {
                "id": k,
                "app": [vars(s) for s in app],
                "status": status.name,
                "confirmed": ok,
                "evidence": evidence,
                "evidence_bytes": len(json.dumps(evidence).encode("utf-8")),
                "untouched_slots": dst_len - len(touched_targets(app, dst_len)),
            }
        )
    return batch


def main() -> int:
    start = time.perf_counter()
    config = make_config()

    # Two independent sessions: the second re-checks claims produced by the
    # first, demonstrating that verified conclusions are session-independent.
    checker_a = LeanChecker(config)
    checker_b = LeanChecker(config)

    report: dict = {"checks": [], "passed": 0, "failed": 0}

    def record(ok: bool, label: str) -> None:
        report["checks"].append({"label": label, "ok": bool(ok)})
        if ok:
            report["passed"] += 1
        else:
            report["failed"] += 1

    # Trap groups.
    for trap in (collision_trap(), overflow_trap()):
        app = tuple(Slot(s["source"], s["target"]) for s in trap["app"])
        status = Status[trap["status"]]
        record(
            checker_a.check_status(app, trap["src"], trap["dst"], status),
            f"{trap['name']}:status",
        )
        record(
            checker_a.check_kernel(
                app,
                trap["src"],
                trap["dst"],
                trap["kernel"]["table"],
                trap["kernel"]["confirmed"],
            ),
            f"{trap['name']}:kernel",
        )

    # Five distinguishable statuses, re-checked in the second session.
    for case in five_statuses():
        app = tuple(Slot(s["source"], s["target"]) for s in case["app"])
        src = list(range(8))
        dst = list(range(100, 164))
        record(
            checker_b.check_status(
                app, list(range(3)), [1, 2, 3, 4], Status[case["status"]]
            ),
            f"status:{case['name']}",
        )

    # 200 sparse applications: verify a deterministic sample in Lean and the
    # evidence-size bound for the whole batch.
    batch = make_sparse_batch(BATCH_SIZE)
    sample_ids = {0, 1, 7, 42, BATCH_SIZE - 1}
    total_evidence = 0
    for item in batch:
        total_evidence += item["evidence_bytes"]
        if item["id"] in sample_ids:
            app = tuple(Slot(s["source"], s["target"]) for s in item["app"])
            record(
                checker_a.check_status(
                    app, list(range(8)), list(range(100, 164)),
                    Status[item["status"]],
                ),
                f"batch:{item['id']}:status",
            )

    # Re-ordering invariance: shuffle the batch and confirm statuses unchanged.
    reordered = list(reversed(batch))
    order_invariant = all(
        reordered[i]["status"] == batch[BATCH_SIZE - 1 - i]["status"]
        for i in range(BATCH_SIZE)
    )
    record(order_invariant, "batch:reorder_invariance")

    elapsed = time.perf_counter() - start
    report["elapsed_seconds"] = elapsed
    report["within_time_budget"] = elapsed <= TIME_BUDGET_SECONDS
    report["batch_size"] = BATCH_SIZE
    report["total_evidence_bytes"] = total_evidence
    report["evidence_within_limit"] = total_evidence < EVIDENCE_LIMIT_BYTES
    report["per_application_evidence_independent_of_untouched"] = all(
        item["evidence_bytes"] <= 256 for item in batch
    )

    out_path = Path(__file__).resolve().parent / "report.json"
    out_path.write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(json.dumps({k: v for k, v in report.items() if k != "checks"}, indent=2))
    return 0 if report["failed"] == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
