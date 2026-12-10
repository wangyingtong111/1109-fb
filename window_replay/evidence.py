"""Deterministic compact evidence for thousands of short-window replays."""

from __future__ import annotations

import hashlib
import json
import random
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from .lean_bridge import KernelReceipt
from .model import StopReason
from .reader import WindowReader, read_window
from .verify import verify_trace

SCHEMA_VERSION = "window-replay-evidence/1"
DEFAULT_SEED = 20261210
DEFAULT_REPLAY_COUNT = 10_000

_FORBIDDEN_PAYLOAD_KEYS = {
    "items",
    "values",
    "samples",
    "source_items",
    "read_items",
}


@dataclass(frozen=True)
class EvidenceSummary:
    schema_version: str
    seed: int
    replay_count: int
    window_event_count: int
    sequential_window_count: int
    boundary_query_count: int
    reason_counts: dict[str, int]
    all_verifications_ok: bool
    failed_replay_ids: list[int] = field(default_factory=list)
    check_pass_counts: dict[str, int] = field(default_factory=dict)
    adjacent_duplicate_replays: int = 0
    evidence_file: str = ""
    summary_file: str | None = None
    sha256: str = ""
    byte_count: int = 0
    kernel: dict[str, Any] | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "schema_version": self.schema_version,
            "seed": self.seed,
            "replay_count": self.replay_count,
            "window_event_count": self.window_event_count,
            "sequential_window_count": self.sequential_window_count,
            "boundary_query_count": self.boundary_query_count,
            "reason_counts": self.reason_counts,
            "all_verifications_ok": self.all_verifications_ok,
            "failed_replay_ids": self.failed_replay_ids,
            "check_pass_counts": self.check_pass_counts,
            "adjacent_duplicate_replays": self.adjacent_duplicate_replays,
            "evidence_file": self.evidence_file,
            "summary_file": self.summary_file,
            "sha256": self.sha256,
            "byte_count": self.byte_count,
            "kernel": self.kernel,
        }


def _make_source(replay_id: int, rng: random.Random) -> tuple[list[int], int]:
    if replay_id == 0:
        return [1, 2, 2, 3], 1

    length = rng.randint(1, 7)
    source = [rng.randrange(1, 4)]
    for _ in range(length - 1):
        if rng.random() < 0.4:
            source.append(source[-1])
        else:
            alternatives = [value for value in (1, 2, 3) if value != source[-1]]
            source.append(rng.choice(alternatives))
    adjacent_pairs = sum(
        left == right for left, right in zip(source, source[1:])
    )
    return source, adjacent_pairs


def _make_widths(rng: random.Random) -> list[int]:
    widths = [rng.choice((1, 2, 2, 3, 3, 4))]
    for _ in range(rng.randint(2, 4)):
        widths.append(rng.choice((0, 0, 1, 1, 2, 2, 3, 4, 5)))
    widths.append(rng.choice((1, 2, 3)))
    return widths


def build_record(
    replay_id: int,
    rng: random.Random,
    *,
    kernel_confirmed: bool | None,
    seed: int,
) -> dict[str, Any]:
    source, adjacent_pairs = _make_source(replay_id, rng)
    widths = _make_widths(rng)
    list_length = len(source)

    reader = WindowReader(source, kernel_confirmed=kernel_confirmed)
    sequential_reports = reader.read_many(widths)
    sequential_verification = reader.verify_history()

    edge_specs = (
        ("zero_application", 0, 0),
        ("exact_first_segment", 0, list_length),
        ("at_tail", list_length, 2),
        ("beyond_tail", list_length + 1, 2),
    )
    edge_reports = {
        name: read_window(
            source,
            start,
            width,
            request_id=name,
            kernel_confirmed=kernel_confirmed,
        )
        for name, start, width in edge_specs
    }
    edge_verifications = {
        name: verify_trace(source, [report]).to_evidence()
        for name, report in edge_reports.items()
    }

    reason_counts: Counter[str] = Counter()
    for report in sequential_reports:
        reason_counts[report.reason.value] += 1
    for report in edge_reports.values():
        reason_counts[report.reason.value] += 1

    edge_ok = all(item["ok"] for item in edge_verifications.values())
    all_ok = bool(sequential_verification.ok and edge_ok)

    return {
        "schema_version": SCHEMA_VERSION,
        "replay_id": replay_id,
        "generator_seed": seed,
        "list_length": list_length,
        "adjacent_duplicate_pairs": adjacent_pairs,
        "sequential_widths": widths,
        "windows": [report.evidence() for report in sequential_reports],
        "verification": sequential_verification.to_evidence(),
        "boundary_queries": [report.evidence() for report in edge_reports.values()],
        "boundary_verification": edge_verifications,
        "reason_counts": dict(sorted(reason_counts.items())),
        "all_ok": all_ok,
    }


def build_records(
    count: int = DEFAULT_REPLAY_COUNT,
    *,
    seed: int = DEFAULT_SEED,
    kernel_confirmed: bool | None = None,
) -> list[dict[str, Any]]:
    if count < 0:
        raise ValueError("count must be non-negative")
    rng = random.Random(seed)
    return [
        build_record(
            replay_id,
            rng,
            kernel_confirmed=kernel_confirmed,
            seed=seed,
        )
        for replay_id in range(count)
    ]


def serialize_jsonl(records: Sequence[dict[str, Any]]) -> str:
    return "".join(
        json.dumps(record, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
        + "\n"
        for record in records
    )


def read_evidence(path: str | Path) -> list[dict[str, Any]]:
    evidence_path = Path(path)
    records: list[dict[str, Any]] = []
    with evidence_path.open("r", encoding="utf-8") as handle:
        for line_number, line in enumerate(handle, start=1):
            if not line.strip():
                continue
            try:
                record = json.loads(line)
            except json.JSONDecodeError as exc:
                raise ValueError(
                    f"Invalid JSONL on line {line_number} of {evidence_path}"
                ) from exc
            if not isinstance(record, dict):
                raise ValueError(f"Evidence line {line_number} is not an object")
            records.append(record)
    return records


def _contains_forbidden_payload(value: Any, path: str = "") -> str | None:
    if isinstance(value, dict):
        for key, child in value.items():
            if key in _FORBIDDEN_PAYLOAD_KEYS:
                return f"{path}.{key}" if path else key
            found = _contains_forbidden_payload(child, f"{path}.{key}")
            if found:
                return found
    elif isinstance(value, list):
        for index, child in enumerate(value):
            found = _contains_forbidden_payload(child, f"{path}[{index}]")
            if found:
                return found
    return None


def validate_evidence_records(records: Sequence[dict[str, Any]]) -> dict[str, Any]:
    reason_values = {reason.value for reason in StopReason}
    check_names = (
        "positional_continuity",
        "slices_match_source",
        "concatenation_matches_continuous_range",
        "order_preserved",
        "duplicate_counts_preserved",
        "no_confirmed_position_reread",
    )
    check_pass_counts = {name: 0 for name in check_names}
    reason_counts: Counter[str] = Counter()
    failed_ids: list[int] = []
    window_event_count = 0
    sequential_count = 0
    boundary_count = 0
    adjacent_duplicate_replays = 0

    for record in records:
        replay_id = record["replay_id"]
        forbidden = _contains_forbidden_payload(record)
        if forbidden is not None:
            raise ValueError(f"Replay {replay_id} contains sample payload key {forbidden}")

        windows = record.get("windows", [])
        boundary_queries = record.get("boundary_queries", [])
        if not windows or len(boundary_queries) != 4:
            raise ValueError(f"Replay {replay_id} has incomplete window metadata")

        previous: dict[str, Any] | None = None
        for window in windows:
            window_event_count += 1
            sequential_count += 1
            _validate_window_metadata(window, reason_values, replay_id)
            reason_counts[window["reason"]] += 1
            if previous is not None and window["actual_start"] != previous["actual_stop"]:
                raise ValueError(
                    f"Replay {replay_id} has a non-continuous continuation"
                )
            previous = window

        for query in boundary_queries:
            window_event_count += 1
            boundary_count += 1
            _validate_window_metadata(query, reason_values, replay_id)
            reason_counts[query["reason"]] += 1

        verification = record["verification"]
        if not verification.get("ok"):
            failed_ids.append(replay_id)
        for name in check_names:
            if verification.get("checks", {}).get(name):
                check_pass_counts[name] += 1

        for edge in record.get("boundary_verification", {}).values():
            if not edge.get("ok"):
                failed_ids.append(replay_id)

        if record.get("adjacent_duplicate_pairs", 0) > 0:
            adjacent_duplicate_replays += 1
        if not record.get("all_ok"):
            failed_ids.append(replay_id)

    return {
        "replay_count": len(records),
        "window_event_count": window_event_count,
        "sequential_window_count": sequential_count,
        "boundary_query_count": boundary_count,
        "reason_counts": dict(sorted(reason_counts.items())),
        "all_ok": not failed_ids,
        "failed_replay_ids": sorted(set(failed_ids)),
        "check_pass_counts": check_pass_counts,
        "adjacent_duplicate_replays": adjacent_duplicate_replays,
    }


def _validate_window_metadata(
    window: dict[str, Any],
    reason_values: set[str],
    replay_id: int,
) -> None:
    for key in (
        "requested_start",
        "requested_width",
        "requested_stop",
        "actual_start",
        "actual_stop",
        "actual_count",
        "reason",
    ):
        if key not in window:
            raise ValueError(f"Replay {replay_id} window missing {key}")
    if window["requested_stop"] != window["requested_start"] + window["requested_width"]:
        raise ValueError(f"Replay {replay_id} has inconsistent requested range")
    if window["actual_stop"] != window["actual_start"] + window["actual_count"]:
        raise ValueError(f"Replay {replay_id} has inconsistent actual range")
    if window["reason"] not in reason_values:
        raise ValueError(f"Replay {replay_id} has unknown reason {window['reason']}")


def generate_evidence_files(
    *,
    count: int = DEFAULT_REPLAY_COUNT,
    output_path: str | Path,
    summary_path: str | Path | None = None,
    seed: int = DEFAULT_SEED,
    kernel_confirmed: bool | None = None,
    kernel_receipt: KernelReceipt | dict[str, Any] | None = None,
) -> EvidenceSummary:
    output = Path(output_path)
    output.parent.mkdir(parents=True, exist_ok=True)
    if summary_path is None:
        summary = output.parent / "window_replay_evidence_summary.json"
    else:
        summary = Path(summary_path)
    summary.parent.mkdir(parents=True, exist_ok=True)

    if kernel_receipt is not None and kernel_confirmed is None:
        if isinstance(kernel_receipt, KernelReceipt):
            kernel_confirmed = kernel_receipt.confirmed
        elif "confirmed" in kernel_receipt:
            kernel_confirmed = bool(kernel_receipt["confirmed"])

    records = build_records(count, seed=seed, kernel_confirmed=kernel_confirmed)
    payload = serialize_jsonl(records)
    data = payload.encode("utf-8")
    with output.open("wb") as handle:
        handle.write(data)

    validation = validate_evidence_records(records)
    if kernel_receipt is None:
        kernel_dict: dict[str, Any] | None = (
            {"confirmed": kernel_confirmed, "source": "caller"}
            if kernel_confirmed is not None
            else None
        )
    elif isinstance(kernel_receipt, KernelReceipt):
        kernel_dict = kernel_receipt.to_dict()
    else:
        kernel_dict = dict(kernel_receipt)

    evidence_summary = EvidenceSummary(
        schema_version=SCHEMA_VERSION,
        seed=seed,
        replay_count=validation["replay_count"],
        window_event_count=validation["window_event_count"],
        sequential_window_count=validation["sequential_window_count"],
        boundary_query_count=validation["boundary_query_count"],
        reason_counts=validation["reason_counts"],
        all_verifications_ok=validation["all_ok"],
        failed_replay_ids=validation["failed_replay_ids"],
        check_pass_counts=validation["check_pass_counts"],
        adjacent_duplicate_replays=validation["adjacent_duplicate_replays"],
        evidence_file=output.name,
        summary_file=summary.name,
        sha256=hashlib.sha256(data).hexdigest(),
        byte_count=len(data),
        kernel=kernel_dict,
    )
    summary.write_text(
        json.dumps(evidence_summary.to_dict(), ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
        newline="\n",
    )
    return evidence_summary


def check_evidence_file(path: str | Path) -> dict[str, Any]:
    records = read_evidence(path)
    result = validate_evidence_records(records)
    result["path"] = str(Path(path))
    result["sha256"] = hashlib.sha256(Path(path).read_bytes()).hexdigest()
    return result
