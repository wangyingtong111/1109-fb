"""Canonical four-sample adjacent-duplicate demonstration."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from .model import StopReason
from .reader import WindowReader, read_window
from .verify import verify_trace

CANONICAL_LIST: list[int] = [1, 2, 2, 3]


def canonical_demo(*, kernel_confirmed: bool = True) -> dict[str, Any]:
    source = list(CANONICAL_LIST)
    reader = WindowReader(source, kernel_confirmed=kernel_confirmed)
    correct_reports = reader.read_many([3, 1, 2])
    correct_verification = reader.verify_history()

    overlapping_first = read_window(
        source, 0, 3, request_id="overlap-first", kernel_confirmed=kernel_confirmed
    )
    overlapping_next = read_window(
        source, 1, 1, request_id="overlap-next", kernel_confirmed=kernel_confirmed
    )
    overlapping_verification = verify_trace(
        source, [overlapping_first, overlapping_next]
    )
    length_only_merged = [
        item
        for report in (overlapping_first, overlapping_next)
        for item in report.items
    ]

    edge_reports = {
        "zero_application": read_window(
            source, 0, 0, kernel_confirmed=kernel_confirmed
        ),
        "exact_first_segment": read_window(
            source, 0, 4, kernel_confirmed=kernel_confirmed
        ),
        "at_tail_after_exhaustion": read_window(
            source, 4, 2, kernel_confirmed=kernel_confirmed
        ),
        "already_beyond_tail": read_window(
            source, 5, 2, kernel_confirmed=kernel_confirmed
        ),
    }

    empty_reader = WindowReader(source, kernel_confirmed=kernel_confirmed)
    empty_reader.read(4, request_id="exact-full-list")
    empty_at_tail = empty_reader.read(2, request_id="empty-at-tail")
    empty_zero = empty_reader.read(0, request_id="empty-zero-width")
    two_empty_verification = empty_reader.verify_history()

    return {
        "schema_version": "window-replay-demo/1",
        "source": source,
        "adjacent_duplicate_values": [2, 2],
        "correct_continuation": {
            "widths": [3, 1, 2],
            "reports": [report.to_dict() for report in correct_reports],
            "concatenated": [
                item for report in correct_reports for item in report.items
            ],
            "cursor": reader.cursor,
            "verification": correct_verification.to_evidence(),
        },
        "length_only_counterexample": {
            "description": (
                "The second read resumes at position 1 instead of published "
                "stop 3; merged length equals source length but misses 3 and "
                "rereads the adjacent duplicate value 2."
            ),
            "reports": [
                overlapping_first.to_dict(),
                overlapping_next.to_dict(),
            ],
            "merged": length_only_merged,
            "merged_length": len(length_only_merged),
            "source_length": len(source),
            "source_duplicate_count_of_2": source.count(2),
            "merged_duplicate_count_of_2": length_only_merged.count(2),
            "length_alone_is_insufficient": len(length_only_merged) == len(source),
            "verification": overlapping_verification.to_evidence(),
        },
        "edge_states": {
            name: report.to_dict() for name, report in edge_reports.items()
        },
        "two_consecutive_empty_windows": {
            "reports": [
                empty_at_tail.to_dict(),
                empty_zero.to_dict(),
            ],
            "stop_reasons": [
                empty_at_tail.reason.value,
                empty_zero.reason.value,
            ],
            "both_empty": not empty_at_tail.items and not empty_zero.items,
            "continuation_cursor": empty_reader.cursor,
            "verification": two_empty_verification.to_evidence(),
        },
        "stop_reason_legend": {
            reason.value: reason.name for reason in StopReason
        },
    }


def write_canonical_demo(path: str | Path) -> Path:
    output = Path(path)
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(
        json.dumps(canonical_demo(), ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
        newline="\n",
    )
    return output
