#!/usr/bin/env python3
"""Generate and read compact bound window records.

The schema mirrors ``WindowCertificates.lean``.  The benchmark writes 200
short inputs plus bound closed-interval conclusions, conflict records, empty
boundaries, and missing-range records.  The streaming reader recomputes every
total and checks the certificate invariants and order/partition comparisons.
"""

from __future__ import annotations

import argparse
import json
import time
from collections import Counter
from pathlib import Path
from typing import Any

INPUT_COUNT = 200
TIME_LIMIT_SECONDS = 15.0
SIZE_LIMIT_BYTES = 12 * 1024 * 1024


def entry(index: int, value: int) -> dict[str, int]:
    return {"index": index, "value": value}


def total(entries: list[dict[str, int]]) -> int:
    return sum(item["value"] for item in entries)


def all_nonnegative(entries: list[dict[str, int]]) -> bool:
    return all(item["value"] >= 0 for item in entries)


def earliest_nonzero(
    entries: list[dict[str, int]],
) -> tuple[int, dict[str, int]] | None:
    for position, item in enumerate(entries):
        if item["value"] != 0:
            return position, item
    return None


def first_negative(
    entries: list[dict[str, int]],
) -> tuple[int, dict[str, int]] | None:
    for position, item in enumerate(entries):
        if item["value"] < 0:
            return position, item
    return None


def classify(entries: list[dict[str, int]]) -> tuple[str, str]:
    if not entries:
        return "emptyBoundary", "emptyBoundary"
    if total(entries) == 0 and all_nonnegative(entries):
        return "certifiedNonnegativeZero", "globallyNonnegativeZero"
    if total(entries) == 0:
        return "signedZeroConflict", "signedCorrection"
    if all_nonnegative(entries):
        return "nonzeroTotal", "nonnegativeSummary"
    return "nonzeroTotal", "signedCorrection"


def make_window(index: int) -> dict[str, Any]:
    kind = index % 6
    window_id = f"W{index:03d}"
    base = index * 1000

    if kind == 0:
        count = 2 + index % 4
        entries = [entry(base + (j % 3), 0) for j in range(count)]
        return {
            "id": window_id,
            "kind": "nonnegative_zero",
            "scope": [base, base + 10],
            "entries": entries,
        }

    if kind == 1:
        return {
            "id": window_id,
            "kind": "nonnegative_positive_total",
            "scope": [base, base + 3],
            "entries": [entry(base, 1 + index % 5), entry(base + 1, 2)],
        }

    if kind == 2:
        magnitude = 1 + index % 9
        return {
            "id": window_id,
            "kind": "signed_cancellation_zero",
            "scope": [base + 10, base + 12],
            "entries": [entry(base + 10, magnitude), entry(base + 11, -magnitude)],
        }

    if kind == 3:
        return {
            "id": window_id,
            "kind": "negative_correction_nonzero",
            "scope": [base + 20, base + 23],
            "entries": [
                entry(base + 20, 10 + index),
                entry(base + 21, -(2 + index % 4)),
                entry(base + 22, 0),
            ],
        }

    if kind == 4:
        return {
            "id": window_id,
            "kind": "empty",
            "scope": [base, base],
            "entries": [],
        }

    segments = [
        {
            "id": f"{window_id}-empty-head",
            "range": [base, base],
            "entries": [],
            "status": "emptyBoundary",
        },
        {
            "id": f"{window_id}-nonnegative-a",
            "range": [base + 1, base + 3],
            "entries": [
                entry(base + 1, 0),
                entry(base + 2, 0),
                entry(base + 2, 0),
            ],
            "status": "closed",
        },
        {
            "id": f"{window_id}-gap-b",
            "range": [base + 3, base + 5],
            "gap": [base + 4, base + 5],
            "entries": [entry(base + 3, 0)],
            "status": "missing",
        },
        {
            "id": f"{window_id}-nonnegative-c",
            "range": [base + 5, base + 6],
            "entries": [entry(base + 5, 0)],
            "status": "closed",
        },
    ]
    flattened = [item for segment in segments for item in segment["entries"]]
    return {
        "id": window_id,
        "kind": "composite_partition",
        "scope": [base, base + 6],
        "entries": flattened,
        "segments": segments,
    }


def closed_interval_record(window: dict[str, Any]) -> dict[str, Any]:
    verdict, premise = classify(window["entries"])
    certified_zero = verdict in {
        "certifiedNonnegativeZero",
        "emptyBoundary",
    }
    return {
        "record_type": "closed_interval",
        "window_id": window["id"],
        "scope": window["scope"],
        "premise": premise,
        "verdict": verdict,
        "total": total(window["entries"]),
        "members": [[item["index"], item["value"]] for item in window["entries"]],
        "certified_zero": certified_zero,
        "member_zeros": (
            [[item["index"], 0] for item in window["entries"]]
            if verdict == "certifiedNonnegativeZero"
            else []
        ),
    }


def child_zero_record(
    window_id: str, segment: dict[str, Any], premise: str
) -> dict[str, Any]:
    return {
        "record_type": "interval_zero_conclusion",
        "window_id": window_id,
        "segment_id": segment["id"],
        "scope": segment["range"],
        "premise": premise,
        "total": total(segment["entries"]),
        "member_zeros": [[item["index"], 0] for item in segment["entries"]],
        "entry_count": len(segment["entries"]),
        "index_multiplicity": dict(
            Counter(item["index"] for item in segment["entries"])
        ),
    }


def conflict_record(window: dict[str, Any]) -> dict[str, Any]:
    earliest = earliest_nonzero(window["entries"])
    negative = first_negative(window["entries"])
    assert earliest is not None and negative is not None
    position, conflict = earliest
    negative_position, negative_item = negative
    return {
        "record_type": "conflict",
        "window_id": window["id"],
        "scope": window["scope"],
        "actual_total": total(window["entries"]),
        "earliest_position": position,
        "earliest_index": conflict["index"],
        "earliest_value": conflict["value"],
        "prefix_indices": [item["index"] for item in window["entries"][:position]],
        "first_negative_position": negative_position,
        "first_negative_index": negative_item["index"],
        "all_zero_claim": False,
    }


def build_records() -> list[dict[str, Any]]:
    records: list[dict[str, Any]] = []
    for index in range(INPUT_COUNT):
        window = make_window(index)
        records.append({"record_type": "input", "input_index": index, "window": window})
        records.append(closed_interval_record(window))

        if window["kind"] in {"signed_cancellation_zero", "negative_correction_nonzero"}:
            records.append(conflict_record(window))

        if window["kind"] == "composite_partition":
            for segment in window["segments"]:
                status = segment["status"]
                if status == "closed":
                    records.append(child_zero_record(window["id"], segment, "sharedChildZero"))
                elif status == "emptyBoundary":
                    records.append(child_zero_record(window["id"], segment, "emptyBoundary"))
                elif status == "missing":
                    records.append(
                        {
                            "record_type": "missing_interval",
                            "window_id": window["id"],
                            "segment_id": segment["id"],
                            "segment_range": segment["range"],
                            "gap": segment["gap"],
                            "known_total": total(segment["entries"]),
                            "known_indices": [
                                item["index"] for item in segment["entries"]
                            ],
                            "scope_limited_to_known_entries": True,
                        }
                    )

    return records


def write_records(records: list[dict[str, Any]], output: Path) -> int:
    output.parent.mkdir(parents=True, exist_ok=True)
    with output.open("w", encoding="utf-8", newline="\n") as handle:
        for record in records:
            handle.write(json.dumps(record, ensure_ascii=False, separators=(",", ":")))
            handle.write("\n")
    return output.stat().st_size


def validate_records(path: Path) -> dict[str, int]:
    counts: Counter[str] = Counter()
    inputs_by_id: dict[str, dict[str, Any]] = {}
    inputs: list[dict[str, Any]] = []

    with path.open("r", encoding="utf-8") as handle:
        for line in handle:
            if not line.strip():
                continue
            record = json.loads(line)
            record_type = record["record_type"]
            counts[record_type] += 1

            if record_type == "input":
                window = record["window"]
                inputs_by_id[window["id"]] = window
                inputs.append(window)
                assert record["input_index"] == len(inputs) - 1
                continue

            window = inputs_by_id[record["window_id"]]

            if record_type == "closed_interval":
                entries = window["entries"]
                assert record["members"] == [
                    [item["index"], item["value"]] for item in entries
                ]
                assert record["total"] == total(entries)
                verdict, premise = classify(entries)
                assert record["verdict"] == verdict
                assert record["premise"] == premise
                if verdict == "certifiedNonnegativeZero":
                    assert record["certified_zero"] is True
                    assert record["total"] == 0
                    assert all_nonnegative(entries)
                    assert record["member_zeros"] == [
                        [item["index"], 0] for item in entries
                    ]
                elif verdict == "emptyBoundary":
                    assert entries == []
                    assert record["certified_zero"] is True
                    assert record["member_zeros"] == []
                else:
                    assert record["certified_zero"] is False
                    assert record["member_zeros"] == []

            elif record_type == "interval_zero_conclusion":
                segment = next(
                    segment
                    for segment in window["segments"]
                    if segment["id"] == record["segment_id"]
                )
                assert record["scope"] == segment["range"]
                assert record["total"] == total(segment["entries"]) == 0
                assert all_nonnegative(segment["entries"])
                assert record["member_zeros"] == [
                    [item["index"], 0] for item in segment["entries"]
                ]
                assert record["entry_count"] == len(segment["entries"])

            elif record_type == "conflict":
                expected = conflict_record(window)
                for key in (
                    "actual_total",
                    "earliest_position",
                    "earliest_index",
                    "earliest_value",
                    "prefix_indices",
                    "first_negative_position",
                    "first_negative_index",
                ):
                    assert record[key] == expected[key], (record["window_id"], key)

            elif record_type == "missing_interval":
                segment = next(
                    segment
                    for segment in window["segments"]
                    if segment["id"] == record["segment_id"]
                )
                assert record["gap"] == segment["gap"]
                assert record["known_total"] == total(segment["entries"])
                assert record["known_indices"] == [
                    item["index"] for item in segment["entries"]
                ]
                assert record["scope_limited_to_known_entries"] is True

    assert counts["input"] == INPUT_COUNT
    assert counts["closed_interval"] == INPUT_COUNT
    assert counts["interval_zero_conclusion"] == 99
    assert counts["conflict"] == 66
    assert counts["missing_interval"] == 33
    compare_order_and_partitions(inputs)
    return dict(counts)


def compare_order_and_partitions(inputs: list[dict[str, Any]]) -> None:
    nonnegative = next(
        window for window in inputs if window["kind"] == "nonnegative_zero"
    )
    reordered = list(reversed(nonnegative["entries"]))
    assert Counter(
        (item["index"], item["value"]) for item in reordered
    ) == Counter((item["index"], item["value"]) for item in nonnegative["entries"])

    signed = next(
        window
        for window in inputs
        if window["kind"] == "signed_cancellation_zero"
    )
    assert total(nonnegative["entries"]) == total(signed["entries"]) == 0
    assert all_nonnegative(nonnegative["entries"])
    assert not all_nonnegative(signed["entries"])
    assert earliest_nonzero(nonnegative["entries"]) is None
    assert earliest_nonzero(signed["entries"]) is not None

    composite = next(
        window for window in inputs if window["kind"] == "composite_partition"
    )
    regrouped = [
        item
        for segment in composite["segments"]
        for item in segment["entries"]
    ]
    assert Counter(
        (item["index"], item["value"]) for item in regrouped
    ) == Counter((item["index"], item["value"]) for item in composite["entries"])


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    default_output = (
        Path(__file__).resolve().parent / ".bench" / "window-ledger.jsonl"
    )
    parser.add_argument("--output", type=Path, default=default_output)
    args = parser.parse_args()

    generation_started = time.perf_counter()
    records = build_records()
    generation_seconds = time.perf_counter() - generation_started

    write_started = time.perf_counter()
    size_bytes = write_records(records, args.output)
    write_seconds = time.perf_counter() - write_started

    read_started = time.perf_counter()
    counts = validate_records(args.output)
    read_seconds = time.perf_counter() - read_started

    assert size_bytes < SIZE_LIMIT_BYTES, size_bytes
    assert read_seconds < TIME_LIMIT_SECONDS, read_seconds

    print(f"records={len(records)} counts={counts}")
    print(f"output={args.output}")
    print(f"size_bytes={size_bytes} ({size_bytes / 1024:.1f} KiB; limit 12 MiB)")
    print(f"generate_seconds={generation_seconds:.6f}")
    print(f"write_seconds={write_seconds:.6f}")
    print(
        f"read_validate_seconds={read_seconds:.6f} "
        f"(limit {TIME_LIMIT_SECONDS:.0f}s)"
    )
    print("benchmark OK")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
