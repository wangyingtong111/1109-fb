"""Stable ordering contract for sampling records.

The contract keeps two independent claims separate:

* The output is a permutation of the input, including every record identity
  and its multiplicity.
* Records sharing a sort key retain their input insertion order, identified
  by their record numbers.

A permutation check alone cannot prove the second claim.  This module returns
structured per-group reports so that one failing group does not prevent the
other groups from being checked and reported.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import random
import sys
import time
from collections import Counter
from dataclasses import dataclass, field, fields, is_dataclass
from itertools import groupby
from pathlib import Path
from typing import Any, Callable, Mapping, Sequence, TypeVar

CONTRACT_VERSION = "1.0.0"
DEFAULT_REPORT_PATH = "evidence/sampling-order-report.json"
MAX_EVIDENCE_BYTES = 16 * 1024 * 1024

T = TypeVar("T")
SortKeyFn = Callable[[Any], Any]
IdentityFn = Callable[[Any], Any]


@dataclass(frozen=True)
class SamplingRecord:
    """A sampling record with a stable identity and an ordering key."""

    record_id: str
    sort_key: Any
    value: Any = None
    group: str | None = None


def sampling_sort_key(record: SamplingRecord) -> Any:
    return record.sort_key


def sampling_record_id(record: SamplingRecord) -> Any:
    return record.record_id


def freeze_value(value: Any) -> Any:
    """Convert JSON-like values into hashable, order-independent keys."""
    if value is None or isinstance(value, (str, bool, int, float)):
        return (type(value).__name__, value)
    if isinstance(value, Mapping):
        return (
            "mapping",
            tuple(sorted((str(key), freeze_value(item)) for key, item in value.items())),
        )
    if isinstance(value, (list, tuple)):
        return ("sequence", tuple(freeze_value(item) for item in value))
    if isinstance(value, set):
        return ("set", frozenset(freeze_value(item) for item in value))
    return ("opaque", type(value).__module__, type(value).__qualname__, repr(value))


def canonical_element(record: Any) -> Any:
    """Build a multiset key that preserves record identities and payloads."""
    if isinstance(record, SamplingRecord):
        return (
            "SamplingRecord",
            record.record_id,
            freeze_value(record.sort_key),
            freeze_value(record.value),
            record.group,
        )
    if is_dataclass(record):
        return (
            type(record).__name__,
            tuple(
                (item.name, freeze_value(getattr(record, item.name)))
                for item in fields(record)
            ),
        )
    if isinstance(record, Mapping):
        return freeze_value(record)
    if isinstance(record, (list, tuple, set)):
        return freeze_value(record)
    return record


def json_safe(value: Any) -> Any:
    """Convert report details to JSON-compatible data."""
    if value is None or isinstance(value, (str, bool, int)):
        return value
    if isinstance(value, float):
        return value if math.isfinite(value) else repr(value)
    if isinstance(value, Mapping):
        return {str(key): json_safe(item) for key, item in value.items()}
    if isinstance(value, (list, tuple, set, frozenset)):
        return [json_safe(item) for item in value]
    if isinstance(value, Counter):
        return {str(key): count for key, count in value.items()}
    return repr(value)


def counter_preview(counter: Counter[Any], limit: int = 20) -> list[dict[str, Any]]:
    return [
        {"element": json_safe(element), "count": count}
        for element, count in list(counter.items())[:limit]
    ]


def keys_equal(left: Any, right: Any) -> bool:
    try:
        return bool(left == right)
    except Exception:
        return False


def stable_sort_records(
    records: Sequence[T], *, key: SortKeyFn | None = None
) -> list[T]:
    """Sort by ``key`` while preserving input order for equal keys.

    The original enumerate index is an explicit tie-breaker.  This makes the
    stable-order guarantee independent of the implementation details of the
    underlying sorting routine.
    """
    key_fn = key or sampling_sort_key
    indexed_records = list(enumerate(records))
    return [
        record
        for _, record in sorted(
            indexed_records, key=lambda item: (key_fn(item[1]), item[0])
        )
    ]


def insert_sorted_record(
    records: list[T], record: T, *, key: SortKeyFn | None = None
) -> list[T]:
    """Insert a record into a key-sorted list after all equal-key records."""
    key_fn = key or sampling_sort_key
    new_key = key_fn(record)
    insert_at = len(records)
    for index, existing in enumerate(records):
        if key_fn(existing) > new_key:
            insert_at = index
            break
    records.insert(insert_at, record)
    return records


def buggy_reverse_equal_key_sort(
    records: Sequence[SamplingRecord], *, key: SortKeyFn | None = None
) -> list[SamplingRecord]:
    """Mutation control: preserve the permutation but reverse equal keys."""
    key_fn = key or sampling_sort_key
    ordered = stable_sort_records(records, key=key_fn)
    result: list[SamplingRecord] = []
    for _, equal_records in groupby(ordered, key=key_fn):
        result.extend(reversed(list(equal_records)))
    return result


@dataclass
class Finding:
    code: str
    message: str
    details: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "code": self.code,
            "message": self.message,
            "details": json_safe(self.details),
        }


@dataclass
class ContractReport:
    group: str
    ok: bool
    source_count: int
    output_count: int
    identifier_ok: bool
    permutation_ok: bool
    key_order_ok: bool
    tie_order_ok: bool
    findings: list[Finding] = field(default_factory=list)
    duration_ms: float = 0.0

    def to_dict(self) -> dict[str, Any]:
        return {
            "group": self.group,
            "ok": self.ok,
            "source_count": self.source_count,
            "output_count": self.output_count,
            "checks": [
                {"name": "record_identifiers", "ok": self.identifier_ok},
                {"name": "element_multiset_permutation", "ok": self.permutation_ok},
                {"name": "sort_key_non_decreasing", "ok": self.key_order_ok},
                {"name": "same_key_identity_order", "ok": self.tie_order_ok},
            ],
            "identifier_ok": self.identifier_ok,
            "permutation_ok": self.permutation_ok,
            "key_order_ok": self.key_order_ok,
            "tie_order_ok": self.tie_order_ok,
            "findings": [finding.to_dict() for finding in self.findings],
            "duration_ms": round(self.duration_ms, 3),
        }


def verify_contract(
    group: str,
    source: Sequence[Any],
    output: Sequence[Any],
    *,
    key: SortKeyFn | None = None,
    identity: IdentityFn | None = None,
) -> ContractReport:
    """Check permutation, key ordering, and stable same-key identity order."""
    started = time.perf_counter()
    key_fn = key or sampling_sort_key
    identity_fn = identity or sampling_record_id

    source_records = list(source)
    output_records = list(output)
    findings: list[Finding] = []

    source_ids: list[Any] = []
    output_ids: list[Any] = []
    identifier_ok = True
    unique_identifiers = False
    try:
        source_ids = [identity_fn(record) for record in source_records]
        output_ids = [identity_fn(record) for record in output_records]
        source_id_counts = Counter(source_ids)
        output_id_counts = Counter(output_ids)
        identifier_ok = source_id_counts == output_id_counts
        unique_source = len(source_id_counts) == len(source_ids)
        unique_output = len(output_id_counts) == len(output_ids)
        unique_identifiers = unique_source and unique_output
        if not unique_identifiers:
            identifier_ok = False
            findings.append(
                Finding(
                    "identifier_not_unique",
                    "Record identifiers must uniquely identify sampling records.",
                    {
                        "source_ids": json_safe(source_ids),
                        "output_ids": json_safe(output_ids),
                    },
                )
            )
        if not identifier_ok and unique_identifiers:
            findings.append(
                Finding(
                    "identifier_multiset_mismatch",
                    "Output record identifiers do not match the input identifiers.",
                    {
                        "missing": counter_preview(source_id_counts - output_id_counts),
                        "extra": counter_preview(output_id_counts - source_id_counts),
                    },
                )
            )
    except TypeError as exc:
        identifier_ok = False
        findings.append(
            Finding(
                "identifier_not_hashable",
                "Record identifiers must be hashable for identity accounting.",
                {"error": repr(exc)},
            )
        )
    except Exception as exc:
        identifier_ok = False
        findings.append(
            Finding(
                "identifier_extraction_error",
                "The identity function failed while reading record identifiers.",
                {"error": repr(exc)},
            )
        )

    permutation_ok = True
    try:
        source_elements = Counter(canonical_element(record) for record in source_records)
        output_elements = Counter(canonical_element(record) for record in output_records)
        permutation_ok = source_elements == output_elements
        if not permutation_ok:
            findings.append(
                Finding(
                    "element_multiset_mismatch",
                    "Output elements or occurrence counts differ from the input.",
                    {
                        "missing": counter_preview(source_elements - output_elements),
                        "extra": counter_preview(output_elements - source_elements),
                        "source_count": len(source_records),
                        "output_count": len(output_records),
                    },
                )
            )
    except Exception as exc:
        permutation_ok = False
        findings.append(
            Finding(
                "permutation_check_error",
                "The permutation check could not compare record multisets.",
                {"error": repr(exc)},
            )
        )

    key_values: list[Any] = []
    key_order_ok = True
    key_extraction_failed = False
    for index, record in enumerate(output_records):
        try:
            key_values.append(key_fn(record))
        except Exception as exc:
            key_extraction_failed = True
            key_order_ok = False
            findings.append(
                Finding(
                    "sort_key_extraction_error",
                    "The sort-key function failed on an output record.",
                    {"index": index, "error": repr(exc)},
                )
            )
            break

    if not key_extraction_failed:
        key_violations: list[dict[str, Any]] = []
        for index in range(len(key_values) - 1):
            try:
                out_of_order = key_values[index] > key_values[index + 1]
            except TypeError as exc:
                key_order_ok = False
                findings.append(
                    Finding(
                        "sort_key_not_orderable",
                        "Adjacent sort keys cannot be compared in ascending order.",
                        {"index": index, "error": repr(exc)},
                    )
                )
                break
            if out_of_order:
                key_order_ok = False
                key_violations.append(
                    {
                        "index": index,
                        "before_key": json_safe(key_values[index]),
                        "after_key": json_safe(key_values[index + 1]),
                        "before_id": json_safe(output_ids[index]),
                        "after_id": json_safe(output_ids[index + 1]),
                    }
                )
        if key_violations:
            findings.append(
                Finding(
                    "sort_key_order_violation",
                    "Output sort keys are not non-decreasing.",
                    {
                        "violation_count": len(key_violations),
                        "violations": key_violations[:50],
                    },
                )
            )

    tie_order_ok = True
    if not key_extraction_failed and identifier_ok and unique_identifiers:
        source_key_values: list[Any] | None = []
        try:
            source_key_values = [key_fn(record) for record in source_records]
        except Exception:
            source_key_values = None

        source_position = {
            record_id: index for index, record_id in enumerate(source_ids)
        }
        tie_groups: list[dict[str, Any]] = []
        for output_index, key_value in enumerate(key_values):
            matching_group = next(
                (group for group in tie_groups if keys_equal(group["key"], key_value)),
                None,
            )
            if matching_group is None:
                matching_group = {
                    "key": key_value,
                    "output_indices": [],
                    "ids": [],
                    "positions": [],
                }
                tie_groups.append(matching_group)
            matching_group["output_indices"].append(output_index)
            matching_group["ids"].append(output_ids[output_index])
            matching_group["positions"].append(source_position.get(output_ids[output_index]))

        for tie_group in tie_groups:
            actual_ids = tie_group["ids"]
            positions = tie_group["positions"]
            expected_ids: list[Any] = []
            if source_key_values is not None:
                for source_index, source_key in enumerate(source_key_values):
                    if keys_equal(source_key, tie_group["key"]):
                        expected_ids.append(source_ids[source_index])

            has_missing_position = any(position is None for position in positions)
            position_reversed = any(
                positions[index] is not None
                and positions[index + 1] is not None
                and positions[index] > positions[index + 1]
                for index in range(len(positions) - 1)
            )
            sequence_matches_source = actual_ids == expected_ids
            if len(actual_ids) > 1 and (
                has_missing_position or position_reversed or not sequence_matches_source
            ):
                tie_order_ok = False
                findings.append(
                    Finding(
                        "same_key_order_violation",
                        "Equal-key record identifiers do not preserve source order.",
                        {
                            "sort_key": json_safe(tie_group["key"]),
                            "actual_ids": json_safe(actual_ids),
                            "expected_source_ids": json_safe(expected_ids),
                            "source_positions": json_safe(positions),
                        },
                    )
                )

    ok = identifier_ok and permutation_ok and key_order_ok and tie_order_ok
    return ContractReport(
        group=group,
        ok=ok,
        source_count=len(source_records),
        output_count=len(output_records),
        identifier_ok=identifier_ok,
        permutation_ok=permutation_ok,
        key_order_ok=key_order_ok,
        tie_order_ok=tie_order_ok,
        findings=findings,
        duration_ms=(time.perf_counter() - started) * 1000.0,
    )


@dataclass
class SuiteReport:
    groups: list[ContractReport]
    duration_ms: float
    contract_version: str = CONTRACT_VERSION
    mutation_control: dict[str, Any] | None = None

    @property
    def ok(self) -> bool:
        return all(group.ok for group in self.groups)

    @property
    def group_count(self) -> int:
        return len(self.groups)

    @property
    def passed_groups(self) -> int:
        return sum(group.ok for group in self.groups)

    @property
    def failed_groups(self) -> int:
        return sum(not group.ok for group in self.groups)

    @property
    def total_records(self) -> int:
        return sum(group.source_count for group in self.groups)

    def conclusions(self) -> list[dict[str, Any]]:
        return [conclusion(group) for group in self.groups]

    def digest(self) -> str:
        payload = json.dumps(
            {"contract_version": self.contract_version, "groups": self.conclusions()},
            ensure_ascii=False,
            sort_keys=True,
            separators=(",", ":"),
        )
        return hashlib.sha256(payload.encode("utf-8")).hexdigest()

    def to_dict(self) -> dict[str, Any]:
        return {
            "contract_version": self.contract_version,
            "ok": self.ok,
            "summary": {
                "group_count": self.group_count,
                "passed_groups": self.passed_groups,
                "failed_groups": self.failed_groups,
                "total_records": self.total_records,
                "duration_ms": round(self.duration_ms, 3),
            },
            "contract_digest": self.digest(),
            "mutation_control": self.mutation_control,
            "groups": [group.to_dict() for group in self.groups],
        }


def conclusion(group: ContractReport) -> dict[str, Any]:
    return {
        "group": group.group,
        "ok": group.ok,
        "source_count": group.source_count,
        "output_count": group.output_count,
        "identifier_ok": group.identifier_ok,
        "permutation_ok": group.permutation_ok,
        "key_order_ok": group.key_order_ok,
        "tie_order_ok": group.tie_order_ok,
        "finding_codes": [finding.code for finding in group.findings],
    }


def build_contract_catalog() -> dict[str, list[SamplingRecord]]:
    """Build deterministic cases totaling exactly 200 records."""
    catalog: dict[str, list[SamplingRecord]] = {}
    catalog["empty_input"] = []
    catalog["single_record"] = [
        SamplingRecord("S-0001", "only-key", {"reading": 7}, "single")
    ]

    distinct_records = [
        SamplingRecord(f"D-{index:04d}", f"distinct-key-{index:03d}", {"index": index})
        for index in range(27)
    ]
    random.Random(20261210).shuffle(distinct_records)
    catalog["distinct_sort_keys"] = distinct_records

    catalog["same_key_pair"] = [
        SamplingRecord(
            "P-0001", "shared-key", {"site": "north", "reading": 1}, "pair"
        ),
        SamplingRecord(
            "P-0002", "shared-key", {"site": "north", "reading": 1}, "pair"
        ),
    ]

    catalog["same_key_many"] = [
        SamplingRecord(f"M-{index:04d}", "shared-key", {"sequence": index}, "many")
        for index in range(1, 65)
    ]

    mixed_records: list[SamplingRecord] = []
    bucket_counts = [18, 16, 15, 14, 13, 12, 18]
    record_number = 1
    for bucket, count in enumerate(bucket_counts):
        for local_index in range(count):
            mixed_records.append(
                SamplingRecord(
                    f"X-{record_number:04d}",
                    f"bucket-{bucket}",
                    {"bucket": bucket, "local_index": local_index},
                    f"data-group-{bucket}",
                )
            )
            record_number += 1
    random.Random(20261211).shuffle(mixed_records)
    catalog["mixed_duplicate_keys"] = mixed_records

    assert sum(len(records) for records in catalog.values()) == 200
    return catalog


def build_mutation_catalog() -> dict[str, list[SamplingRecord]]:
    return {
        "empty_control": [],
        "distinct_key_control": [
            SamplingRecord("CTL-D-1", "alpha", {"value": 1}),
            SamplingRecord("CTL-D-2", "beta", {"value": 2}),
        ],
        "same_key_failure": [
            SamplingRecord("BAD-001", "same-key", {"probe": 1}),
            SamplingRecord("BAD-002", "same-key", {"probe": 1}),
        ],
        "other_distinct_control": [
            SamplingRecord("CTL-O-1", "gamma", {"value": 3}),
            SamplingRecord("CTL-O-2", "delta", {"value": 4}),
        ],
    }


def record_from_json(value: Any) -> SamplingRecord:
    if isinstance(value, SamplingRecord):
        return value
    if not isinstance(value, Mapping):
        raise ValueError("Each sampling record must be a JSON object.")
    if "record_id" not in value or "sort_key" not in value:
        raise ValueError("Each sampling record requires record_id and sort_key.")
    return SamplingRecord(
        record_id=str(value["record_id"]),
        sort_key=value["sort_key"],
        value=value.get("value"),
        group=value.get("group"),
    )


def load_catalog(path: Path) -> dict[str, list[SamplingRecord]]:
    """Load a catalog from a mapping of groups or a list of records."""
    data = json.loads(path.read_text(encoding="utf-8"))
    if isinstance(data, list):
        return {"input_batch": [record_from_json(record) for record in data]}
    if not isinstance(data, Mapping):
        raise ValueError("Batch input must be a JSON object or list of records.")

    raw_groups = data.get("groups", data)
    if isinstance(raw_groups, Mapping):
        return {
            str(group_name): [record_from_json(record) for record in records]
            for group_name, records in raw_groups.items()
        }
    if isinstance(raw_groups, list):
        catalog: dict[str, list[SamplingRecord]] = {}
        for item in raw_groups:
            if not isinstance(item, Mapping) or "name" not in item:
                raise ValueError("Each grouped batch requires a name and records.")
            catalog[str(item["name"])] = [
                record_from_json(record) for record in item.get("records", [])
            ]
        return catalog
    raise ValueError("Batch groups must be an object or a list of named groups.")


def run_contract_suite(
    catalog: Mapping[str, Sequence[Any]] | None = None,
    sorter: Callable[[Sequence[Any]], Sequence[Any]] = stable_sort_records,
) -> SuiteReport:
    if catalog is None:
        catalog = build_contract_catalog()

    started = time.perf_counter()
    reports: list[ContractReport] = []
    for group_name, source_records in catalog.items():
        group_started = time.perf_counter()
        try:
            output_records = list(sorter(source_records))
            report = verify_contract(group_name, source_records, output_records)
        except Exception as exc:
            report = ContractReport(
                group=group_name,
                ok=False,
                source_count=len(source_records),
                output_count=0,
                identifier_ok=False,
                permutation_ok=False,
                key_order_ok=False,
                tie_order_ok=False,
                findings=[
                    Finding(
                        "suite_execution_error",
                        f"{type(exc).__name__}: {exc}",
                        {"error": repr(exc)},
                    )
                ],
                duration_ms=(time.perf_counter() - group_started) * 1000.0,
            )
        reports.append(report)
    return SuiteReport(reports, (time.perf_counter() - started) * 1000.0)


def run_mutation_control() -> dict[str, Any]:
    suite = run_contract_suite(
        build_mutation_catalog(), sorter=buggy_reverse_equal_key_sort
    )
    failed_groups = [group.group for group in suite.groups if not group.ok]
    passed_groups = [group.group for group in suite.groups if group.ok]
    failed_group = next(
        group for group in suite.groups if group.group == "same_key_failure"
    )
    order_findings = [
        finding for finding in failed_group.findings
        if finding.code == "same_key_order_violation"
    ]
    detected = (
        failed_groups == ["same_key_failure"]
        and failed_group.permutation_ok
        and not failed_group.tie_order_ok
        and bool(order_findings)
        and set(passed_groups)
        == {"empty_control", "distinct_key_control", "other_distinct_control"}
    )
    return {
        "detected": detected,
        "expected_failed_group": "same_key_failure",
        "failed_groups": failed_groups,
        "passed_groups": passed_groups,
        "permutation_remained_in_failed_group": failed_group.permutation_ok,
        "order_finding_codes": [finding.code for finding in order_findings],
        "group_conclusions": suite.conclusions(),
        "reports": [group.to_dict() for group in suite.groups],
    }


def render_summary(report: dict[str, Any]) -> str:
    summary = report["summary"]
    lines = [
        "Sampling record ordering contract",
        (
            f"groups={summary['group_count']} passed={summary['passed_groups']} "
            f"failed={summary['failed_groups']} records={summary['total_records']} "
            f"duration={summary['duration_ms']:.3f} ms"
        ),
        f"digest={report['contract_digest']}",
    ]
    for group in report["groups"]:
        status = "PASS" if group["ok"] else "FAIL"
        lines.append(
            f"[{status}] {group['group']}: "
            f"records={group['source_count']}->{group['output_count']} "
            f"identifiers={group['identifier_ok']} "
            f"permutation={group['permutation_ok']} "
            f"key_order={group['key_order_ok']} "
            f"same_key_order={group['tie_order_ok']}"
        )
        for finding in group["findings"]:
            lines.append(f"      {finding['code']}: {finding['message']}")
    mutation = report.get("mutation_control")
    if mutation:
        lines.append(
            "mutation_control: "
            f"detected={mutation['detected']} "
            f"failed_groups={mutation['failed_groups']} "
            f"permutation_remained={mutation['permutation_remained_in_failed_group']}"
        )
    return "\n".join(lines)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Verify permutation and stable same-key identifier order."
    )
    parser.add_argument(
        "--input",
        help="Optional JSON catalog: group mapping, named groups, or record list.",
    )
    parser.add_argument(
        "--output",
        default=DEFAULT_REPORT_PATH,
        help="Path for the JSON evidence report.",
    )
    parser.add_argument(
        "--max-evidence-bytes",
        type=int,
        default=MAX_EVIDENCE_BYTES,
        help="Fail if the JSON evidence exceeds this many bytes.",
    )
    parser.add_argument(
        "--check-published",
        action="store_true",
        help="Rerun the contract and compare its digest with the published report.",
    )
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    catalog = load_catalog(Path(args.input)) if args.input else None
    suite = run_contract_suite(catalog)
    mutation_control = run_mutation_control()
    suite.mutation_control = mutation_control
    report = suite.to_dict()
    payload = json.dumps(
        report, ensure_ascii=False, indent=2, allow_nan=False
    ).encode("utf-8")
    evidence_size = len(payload) + 1

    if evidence_size > args.max_evidence_bytes:
        print(
            f"Evidence too large: {evidence_size} bytes > {args.max_evidence_bytes}",
            file=sys.stderr,
        )
        return 2

    if args.check_published:
        published_path = Path(args.output)
        if not published_path.exists():
            print(f"Published report not found: {published_path}", file=sys.stderr)
            return 2
        published = json.loads(published_path.read_text(encoding="utf-8"))
        if published.get("contract_digest") != report["contract_digest"]:
            print(
                "Published report digest does not match the current contract result.",
                file=sys.stderr,
            )
            return 1
        if not mutation_control["detected"]:
            print(
                "Mutation control failed to detect same-key reordering.",
                file=sys.stderr,
            )
            return 1
        print(f"Confirmed {published_path} digest {report['contract_digest']}")
        print(render_summary(report))
        return 0 if suite.ok else 1

    output_path = Path(args.output)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_bytes(payload + b"\n")
    print(render_summary(report))
    print(f"Evidence written: {output_path} ({evidence_size} bytes)")

    if not suite.ok or not mutation_control["detected"]:
        print("Sampling order contract verification failed.", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
