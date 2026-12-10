"""Diagnostics for state retained across soft reboots.

The static ELF remains the source of truth for layout and file-backed
initialization.  Runtime evidence is supplied as a bounded event trace:

* ``boot`` and ``reset`` events open a new phase;
* ``sample``/``read`` events carry an observed byte range;
* ``write`` and ``init``/``reinit`` events mark state changes.

A range is reported as retained only when it is observed on both sides of a
reset, its bytes are equal, no overlapping change occurs between the two
observations, and the range is declared as retained either in the trace or by
an ELF section name such as ``.noinit`` or ``.retained``.

An observation is never used as proof of a complete reboot by itself.  The
module also reports unobserved ranges, file-only evidence, samples that were
taken before a later reinitialization, and address collisions that differ only
in their low bits.
"""

from __future__ import annotations

import base64
import hashlib
import json
import math
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import IO, Any, Iterable, Mapping, Sequence

from .constants import SH_FLAGS
from .elffile import ELFFile


DEFAULT_MAX_RECORD_BYTES = 1 << 20
_RETAINED_SECTION_RE = re.compile(
    r"(?:^|[._-])(noinit|no_init|retained|persistent|persist|uninit)(?:[._-]|$)",
    re.IGNORECASE,
)


class TraceError(ValueError):
    """The runtime observation trace is malformed."""


class RecordTooLargeError(TraceError):
    """A single local observation record exceeds the capture budget."""


class BudgetError(TraceError):
    """The declared observation budget is invalid or was exceeded."""


@dataclass(frozen=True, order=True)
class AddressRange:
    start: int
    end: int

    def __post_init__(self) -> None:
        if self.start < 0 or self.end < self.start:
            raise TraceError(f"invalid address range {self.start:#x}..{self.end:#x}")

    @property
    def size(self) -> int:
        return self.end - self.start

    def overlaps(self, other: AddressRange) -> bool:
        return self.start < other.end and other.start < self.end

    def intersection(self, other: AddressRange) -> AddressRange | None:
        start = max(self.start, other.start)
        end = min(self.end, other.end)
        return AddressRange(start, end) if start < end else None


@dataclass(frozen=True)
class RetainedPolicy:
    range: AddressRange
    label: str


@dataclass(frozen=True)
class BootPhase:
    id: str
    index: int
    start_seq: int
    parent: str | None = None
    order: tuple[str, ...] = ()


@dataclass(frozen=True)
class TraceEvent:
    kind: str
    seq: int
    time_ns: int
    phase: str
    address: int | None = None
    data: bytes | None = None
    size: int = 0
    reason: str = ""
    label: str = ""


@dataclass
class ObservationTrace:
    events: list[TraceEvent]
    phases: list[BootPhase]
    policies: list[RetainedPolicy] = field(default_factory=list)
    baseline_seconds: float | None = None
    observed_seconds: float | None = None
    warnings: list[str] = field(default_factory=list)

    @property
    def phase_by_id(self) -> dict[str, BootPhase]:
        return {phase.id: phase for phase in self.phases}


@dataclass(frozen=True)
class StaticRegion:
    name: str
    range: AddressRange
    kind: str
    file_initialized: bool
    writable: bool
    alloc: bool


@dataclass(frozen=True)
class BudgetReport:
    max_record_bytes: int
    largest_record_bytes: int
    record_limit_ok: bool
    baseline_seconds: float | None
    observed_seconds: float | None
    extra_seconds: float | None
    overhead_fraction: float | None
    overhead_ok: bool | None


@dataclass(frozen=True)
class ChangeRecord:
    seq: int
    time_ns: int
    phase: str
    kind: str
    range: AddressRange
    reason: str
    effect: str
    changed_bytes: int | None
    prior_digest: str | None
    new_digest: str | None


@dataclass(frozen=True)
class ObservationRecord:
    seq: int
    time_ns: int
    phase: str
    range: AddressRange
    digest: str
    status: str
    prior_seq: int | None
    prior_phase: str | None


@dataclass(frozen=True)
class RetainedProof:
    range: AddressRange
    before_seq: int
    after_seq: int
    before_phase: str
    after_phase: str
    digest: str
    policy: str


@dataclass(frozen=True)
class CrossPhaseMatch:
    range: AddressRange
    before_seq: int
    after_seq: int
    before_phase: str
    after_phase: str
    digest: str
    retained: bool


@dataclass(frozen=True)
class SamePhaseRepeat:
    range: AddressRange
    first_seq: int
    last_seq: int
    phase: str
    digest: str


@dataclass(frozen=True)
class UnobservedRange:
    name: str
    range: AddressRange
    kind: str
    file_initialized: bool
    evidence: str


@dataclass(frozen=True)
class LowBitCollision:
    low_bits: int
    mask: int
    addresses: tuple[int, ...]


@dataclass
class RetainedStateReport:
    elf_name: str
    phases: list[BootPhase]
    policies: list[RetainedPolicy]
    budget: BudgetReport
    changes: list[ChangeRecord]
    observations: list[ObservationRecord]
    retained: list[RetainedProof]
    cross_phase: list[CrossPhaseMatch]
    same_phase_repeats: list[SamePhaseRepeat]
    unobserved: list[UnobservedRange]
    file_only: list[UnobservedRange]
    low_bit_collisions: list[LowBitCollision]
    warnings: list[str]

    def to_dict(self) -> dict[str, Any]:
        def address_range(value: AddressRange) -> dict[str, Any]:
            return {"start": value.start, "end": value.end, "size": value.size}

        return {
            "elf": self.elf_name,
            "phases": [
                {
                    "id": phase.id,
                    "index": phase.index,
                    "parent": phase.parent,
                    "start_seq": phase.start_seq,
                    "order": list(phase.order),
                }
                for phase in self.phases
            ],
            "policy": [
                {"range": address_range(policy.range), "label": policy.label}
                for policy in self.policies
            ],
            "budget": {
                "max_record_bytes": self.budget.max_record_bytes,
                "largest_record_bytes": self.budget.largest_record_bytes,
                "record_limit_ok": self.budget.record_limit_ok,
                "baseline_seconds": self.budget.baseline_seconds,
                "observed_seconds": self.budget.observed_seconds,
                "extra_seconds": self.budget.extra_seconds,
                "overhead_fraction": self.budget.overhead_fraction,
                "overhead_ok": self.budget.overhead_ok,
            },
            "changes": [
                {
                    "seq": change.seq,
                    "time_ns": change.time_ns,
                    "phase": change.phase,
                    "kind": change.kind,
                    "range": address_range(change.range),
                    "reason": change.reason,
                    "effect": change.effect,
                    "changed_bytes": change.changed_bytes,
                    "prior_digest": change.prior_digest,
                    "new_digest": change.new_digest,
                }
                for change in self.changes
            ],
            "observations": [
                {
                    "seq": observation.seq,
                    "time_ns": observation.time_ns,
                    "phase": observation.phase,
                    "range": address_range(observation.range),
                    "digest": observation.digest,
                    "status": observation.status,
                    "prior_seq": observation.prior_seq,
                    "prior_phase": observation.prior_phase,
                }
                for observation in self.observations
            ],
            "retained": [
                {
                    "range": address_range(proof.range),
                    "before_seq": proof.before_seq,
                    "after_seq": proof.after_seq,
                    "before_phase": proof.before_phase,
                    "after_phase": proof.after_phase,
                    "digest": proof.digest,
                    "policy": proof.policy,
                }
                for proof in self.retained
            ],
            "cross_phase": [
                {
                    "range": address_range(match.range),
                    "before_seq": match.before_seq,
                    "after_seq": match.after_seq,
                    "before_phase": match.before_phase,
                    "after_phase": match.after_phase,
                    "digest": match.digest,
                    "retained": match.retained,
                }
                for match in self.cross_phase
            ],
            "same_phase_repeats": [
                {
                    "range": address_range(repeat.range),
                    "first_seq": repeat.first_seq,
                    "last_seq": repeat.last_seq,
                    "phase": repeat.phase,
                    "digest": repeat.digest,
                }
                for repeat in self.same_phase_repeats
            ],
            "unobserved": [
                {
                    "name": item.name,
                    "range": address_range(item.range),
                    "kind": item.kind,
                    "file_initialized": item.file_initialized,
                    "evidence": item.evidence,
                }
                for item in self.unobserved
            ],
            "file_only": [
                {
                    "name": item.name,
                    "range": address_range(item.range),
                    "kind": item.kind,
                    "file_initialized": item.file_initialized,
                    "evidence": item.evidence,
                }
                for item in self.file_only
            ],
            "low_bit_collisions": [
                {
                    "low_bits": collision.low_bits,
                    "mask": collision.mask,
                    "addresses": list(collision.addresses),
                }
                for collision in self.low_bit_collisions
            ],
            "warnings": list(self.warnings),
        }

    def format_text(self) -> str:
        lines = [
            f"ELF: {self.elf_name}",
            f"phases: {len(self.phases)}",
        ]
        for phase in self.phases:
            parent = f" parent={phase.parent}" if phase.parent else ""
            order = f" order={','.join(phase.order)}" if phase.order else ""
            lines.append(
                f"  phase {phase.index}: {phase.id} start_seq={phase.start_seq}"
                f"{parent}{order}"
            )

        budget = self.budget
        if budget.overhead_ok is None:
            overhead = "overhead=not-verified"
        else:
            overhead = (
                f"overhead={budget.overhead_fraction:.3f}x "
                f"({'ok' if budget.overhead_ok else 'exceeded'})"
            )
        lines.append(
            f"budget: max-record={budget.max_record_bytes}B "
            f"largest={budget.largest_record_bytes}B "
            f"{'ok' if budget.record_limit_ok else 'exceeded'}; {overhead}"
        )

        lines.append("effective changes:")
        if not self.changes:
            lines.append("  none")
        for change in self.changes:
            changed = (
                f"{change.changed_bytes}B"
                if change.changed_bytes is not None
                else "unknown"
            )
            lines.append(
                f"  #{change.seq} {change.phase} t={change.time_ns}ns "
                f"{change.kind} {_format_range(change.range)} "
                f"effect={change.effect} changed={changed}"
                f"{(' reason=' + change.reason) if change.reason else ''}"
            )

        lines.append("retained (proved across reset):")
        if not self.retained:
            lines.append("  none")
        for proof in self.retained:
            lines.append(
                f"  {_format_range(proof.range)} "
                f"{proof.before_phase}#{proof.before_seq} -> "
                f"{proof.after_phase}#{proof.after_seq} "
                f"sha256={proof.digest[:16]} policy={proof.policy}"
            )

        if self.cross_phase:
            lines.append("cross-phase reads:")
            for match in self.cross_phase:
                kind = "switch" if match.retained else "not-retained"
                lines.append(
                    f"  {_format_range(match.range)} "
                    f"{match.before_phase}#{match.before_seq} -> "
                    f"{match.after_phase}#{match.after_seq} "
                    f"{kind} sha256={match.digest[:16]}"
                )

        if self.same_phase_repeats:
            lines.append("same-phase repeats:")
            for repeat in self.same_phase_repeats:
                lines.append(
                    f"  {_format_range(repeat.range)} {repeat.phase} "
                    f"#{repeat.first_seq}..#{repeat.last_seq} "
                    f"sha256={repeat.digest[:16]}"
                )

        lines.append("file-only evidence:")
        if not self.file_only:
            lines.append("  none")
        for item in self.file_only:
            lines.append(
                f"  {item.name} {_format_range(item.range)} "
                f"kind={item.kind} evidence={item.evidence}"
            )

        lines.append("unobserved ranges:")
        if not self.unobserved:
            lines.append("  none")
        for item in self.unobserved:
            lines.append(
                f"  {item.name} {_format_range(item.range)} "
                f"kind={item.kind} evidence={item.evidence}"
            )

        if self.low_bit_collisions:
            lines.append("low-bit address collisions (full addresses differ):")
            for collision in self.low_bit_collisions:
                addresses = ", ".join(f"{address:#x}" for address in collision.addresses)
                lines.append(
                    f"  low{collision.low_bits}={collision.mask:#x}: {addresses}"
                )

        if self.warnings:
            lines.append("warnings:")
            for warning in self.warnings:
                lines.append(f"  {warning}")
        return "\n".join(lines)


def load_trace(
    source: str | Path | IO[str] | Mapping[str, Any] | Sequence[Any],
) -> ObservationTrace:
    """Load and validate a runtime observation trace.

    ``source`` may be a mapping, a JSON document path, a JSONL path, or an
    already-open text stream.  A bare sequence is interpreted as event list.
    """
    if isinstance(source, Mapping):
        document: Any = source
    elif isinstance(source, (str, Path)):
        with open(source, encoding="utf-8") as stream:
            document = _load_json_or_jsonl(stream)
    else:
        document = _load_json_or_jsonl(source)

    if isinstance(document, Mapping):
        raw_events = document.get("events", [])
        baseline_seconds = _optional_float(document.get("baseline_seconds"))
        observed_seconds = _optional_float(document.get("observed_seconds"))
        raw_policies = _as_list(document.get("retained", []))
        budget = document.get("budget")
        if isinstance(budget, Mapping):
            if baseline_seconds is None:
                baseline_seconds = _optional_float(budget.get("baseline_seconds"))
            if observed_seconds is None:
                observed_seconds = _optional_float(budget.get("observed_seconds"))
    elif isinstance(document, Sequence) and not isinstance(
        document, (str, bytes, bytearray)
    ):
        raw_events = list(document)
        baseline_seconds = None
        observed_seconds = None
        raw_policies = []
    else:
        raise TraceError("trace must be an object or a list of events")

    if not isinstance(raw_events, Sequence) or isinstance(
        raw_events, (str, bytes, bytearray)
    ):
        raise TraceError("trace 'events' must be a list")

    parsed: list[TraceEvent] = []
    phases: list[BootPhase] = []
    phase_ids: set[str] = set()
    policies = _parse_policies(raw_policies, "trace")
    warnings: list[str] = []
    current_phase: BootPhase | None = None
    previous_seq = -1

    for index, raw_event in enumerate(raw_events):
        if not isinstance(raw_event, Mapping):
            raise TraceError(f"event {index} must be an object")
        event = _parse_event(raw_event, index, previous_seq)
        if event.seq <= previous_seq:
            raise TraceError(
                f"event {index} sequence {event.seq} is not greater than "
                f"the preceding sequence {previous_seq}"
            )
        previous_seq = event.seq
        kind = event.kind
        if kind in ("boot", "reset"):
            phase_id = _string_field(raw_event, "boot", "phase", "id")
            if not phase_id:
                phase_id = f"phase-{len(phases)}"
            if phase_id in phase_ids:
                raise TraceError(f"duplicate phase id {phase_id!r}")
            parent = _optional_string(raw_event.get("parent"))
            if parent is None and current_phase is not None:
                parent = current_phase.id
            order = _parse_order(raw_event.get("order"))
            phase = BootPhase(
                id=phase_id,
                index=len(phases),
                start_seq=event.seq,
                parent=parent,
                order=order,
            )
            phases.append(phase)
            phase_ids.add(phase_id)
            current_phase = phase
            parsed.append(
                TraceEvent(
                    kind=kind,
                    seq=event.seq,
                    time_ns=event.time_ns,
                    phase=phase.id,
                    size=event.size,
                    reason=event.reason,
                    label=event.label,
                )
            )
            policies.extend(_parse_policies(_as_list(raw_event.get("retained", [])),
                                             f"{phase.id}.retained"))
            reinitialized = _as_list(
                raw_event.get("reinitialized", raw_event.get("reinit", []))
            )
            for declared in _parse_policies(
                reinitialized, f"{phase.id}.reinitialized"
            ):
                parsed.append(
                    TraceEvent(
                        kind="init",
                        seq=event.seq,
                        time_ns=event.time_ns,
                        phase=phase.id,
                        address=declared.range.start,
                        size=declared.range.size,
                        reason="reset",
                        label=declared.label,
                    )
                )
            continue

        if current_phase is None:
            current_phase = BootPhase(id="phase-0", index=0, start_seq=-1)
            phases.append(current_phase)
            phase_ids.add(current_phase.id)
            warnings.append(
                "trace has runtime events before its first boot event; "
                "an implicit phase-0 was created"
            )

        if kind in ("retain", "retained"):
            policies.extend(
                _parse_policies([raw_event], f"event-{event.seq}")
            )
            continue

        parsed.append(
            TraceEvent(
                kind=kind,
                seq=event.seq,
                time_ns=event.time_ns,
                phase=current_phase.id,
                address=event.address,
                data=event.data,
                size=event.size,
                reason=event.reason,
                label=event.label,
            )
        )

    if not phases:
        raise TraceError("trace contains no boot phases")
    if not any(event.kind in ("sample", "observe", "read") for event in parsed):
        warnings.append("trace contains no runtime observations")

    return ObservationTrace(
        events=parsed,
        phases=phases,
        policies=_merge_policies(policies),
        baseline_seconds=baseline_seconds,
        observed_seconds=observed_seconds,
        warnings=warnings,
    )


def analyze_retained_state(
    elf: ELFFile | str | Path | IO[bytes],
    trace: ObservationTrace | str | Path | IO[str] | Mapping[str, Any] | Sequence[Any],
    *,
    max_record_bytes: int = DEFAULT_MAX_RECORD_BYTES,
    retained_sections: Iterable[str] = (),
    elf_name: str | None = None,
    low_address_bits: int = 16,
) -> RetainedStateReport:
    """Compare static ELF layout with a runtime observation trace."""
    if max_record_bytes <= 0:
        raise BudgetError("max_record_bytes must be positive")
    if max_record_bytes > DEFAULT_MAX_RECORD_BYTES:
        raise BudgetError(
            f"max_record_bytes may not exceed {DEFAULT_MAX_RECORD_BYTES} bytes"
        )
    if not 1 <= low_address_bits <= 63:
        raise BudgetError("low_address_bits must be between 1 and 63")

    owned_stream: IO[bytes] | None = None
    if isinstance(elf, ELFFile):
        elf_file = elf
    elif isinstance(elf, (str, Path)):
        owned_stream = open(elf, "rb")
        try:
            elf_file = ELFFile(owned_stream)
        except Exception:
            owned_stream.close()
            raise
        if elf_name is None:
            elf_name = str(elf)
    else:
        elf_file = ELFFile(elf)
    try:
        if elf_name is None:
            elf_name = str(getattr(elf_file.stream, "name", "<stream>"))
        if not isinstance(trace, ObservationTrace):
            trace = load_trace(trace)

        largest_record = max(
            (
                event.size
                for event in trace.events
                if event.data is not None
            ),
            default=0,
        )
        if largest_record > max_record_bytes:
            raise RecordTooLargeError(
                f"local observation record is {largest_record} bytes; "
                f"limit is {max_record_bytes} bytes"
            )

        phases = trace.phases
        phase_by_id = trace.phase_by_id
        policies = list(trace.policies)
        regions = _static_regions(elf_file)
        policies.extend(_named_retained_policies(regions, retained_sections))
        policies = _merge_policies(policies)
        warnings = list(trace.warnings)

        observations = [
            event for event in trace.events
            if event.kind in ("sample", "observe", "read")
        ]
        changes = [
            event for event in trace.events
            if event.kind in ("write", "init", "reinit")
        ]
        _validate_event_phases(trace.events, phase_by_id)

        budget = _make_budget_report(
            trace, max_record_bytes, largest_record
        )
        if budget.record_limit_ok is False:
            raise BudgetError(
                f"local observation record is {largest_record} bytes; "
                f"limit is {max_record_bytes} bytes"
            )
        if budget.overhead_ok is False:
            warnings.append(
                "observation overhead exceeds the baseline runtime"
            )

        change_records = _build_change_records(
            changes, observations
        )
        observation_records = _build_observation_records(
            observations, changes, policies, phase_by_id
        )
        retained, cross_phase = _build_retained_evidence(
            observations, changes, policies, phase_by_id
        )
        same_phase = _build_same_phase_repeats(observations, changes)
        unobserved, file_only = _build_unobserved_ranges(
            regions, observations, changes
        )
        collisions = _build_low_bit_collisions(observations, low_address_bits)
        _append_warnings(
            warnings,
            trace,
            observation_records,
            retained,
            collisions,
            regions,
        )

        return RetainedStateReport(
            elf_name=elf_name,
            phases=phases,
            policies=policies,
            budget=budget,
            changes=change_records,
            observations=observation_records,
            retained=retained,
            cross_phase=cross_phase,
            same_phase_repeats=same_phase,
            unobserved=unobserved,
            file_only=file_only,
            low_bit_collisions=collisions,
            warnings=warnings,
        )
    finally:
        # A caller-supplied stream remains the caller's responsibility.
        if owned_stream is not None:
            owned_stream.close()


def _load_json_or_jsonl(stream: IO[str]) -> Any:
    text = stream.read()
    if not text.strip():
        raise TraceError("trace is empty")
    try:
        return json.loads(text)
    except json.JSONDecodeError as whole_error:
        events: list[Any] = []
        for line_number, line in enumerate(text.splitlines(), 1):
            if not line.strip():
                continue
            try:
                events.append(json.loads(line))
            except json.JSONDecodeError as line_error:
                raise TraceError(
                    f"invalid JSON at line {line_number}: {line_error.msg}"
                ) from whole_error
        if events:
            return {"events": events}
        raise TraceError(f"invalid JSON: {whole_error.msg}") from whole_error


def _parse_event(
    raw: Mapping[str, Any], index: int, previous_seq: int
) -> TraceEvent:
    kind = str(raw.get("type", raw.get("kind", ""))).lower()
    aliases = {
        "observe": "sample",
        "read": "sample",
        "reinit": "init",
    }
    kind = aliases.get(kind, kind)
    if kind not in ("boot", "reset", "sample", "write", "init", "retain", "retained"):
        raise TraceError(f"event {index} has unsupported type {kind!r}")

    seq = raw.get("seq", previous_seq + 1)
    if not isinstance(seq, int) or isinstance(seq, bool) or seq < 0:
        raise TraceError(f"event {index} has invalid sequence number {seq!r}")
    time_ns = _parse_int(raw.get("time_ns", seq), "time_ns", index)
    if time_ns < 0:
        raise TraceError(f"event {index} has negative time_ns")

    address = raw.get("address")
    data_value = raw.get("data")
    data: bytes | None = None
    if data_value is not None:
        data = _parse_bytes(data_value, raw.get("encoding"), index)
    if address is None:
        if kind in ("sample", "write", "init", "retain", "retained"):
            if data is not None:
                raise TraceError(f"event {index} needs an address for its data")
        return TraceEvent(
            kind=kind,
            seq=seq,
            time_ns=time_ns,
            phase="",
            reason=str(raw.get("reason", "")),
            label=str(raw.get("label", "")),
        )

    address_number = _parse_int(address, "address", index)
    size = raw.get("size")
    declared_size: int | None = None
    if size is not None:
        declared_size = _parse_int(size, "size", index)
        if declared_size < 0:
            raise TraceError(f"event {index} has negative size")
        if data is not None and declared_size != len(data):
            raise TraceError(
                f"event {index} declares size {declared_size} but carries "
                f"{len(data)} data bytes"
            )
    if data is None and kind in ("sample",):
        raise TraceError(f"sample event {index} needs data bytes")
    if data is None and declared_size is None and kind in ("write", "init"):
        raise TraceError(f"event {index} needs data or size")
    return TraceEvent(
        kind=kind,
        seq=seq,
        time_ns=time_ns,
        phase="",
        address=address_number,
        data=data,
        size=len(data) if data is not None else (declared_size or 0),
        reason=str(raw.get("reason", "")),
        label=str(raw.get("label", "")),
    )


def _parse_bytes(value: Any, encoding: Any, index: int) -> bytes:
    if isinstance(value, list):
        if not all(isinstance(item, int) and 0 <= item <= 255 for item in value):
            raise TraceError(f"event {index} data list must contain bytes")
        return bytes(value)
    if not isinstance(value, str):
        raise TraceError(f"event {index} data must be a string or byte list")
    if encoding == "base64":
        try:
            return base64.b64decode(value, validate=True)
        except ValueError as error:
            raise TraceError(f"event {index} has invalid base64 data") from error
    if encoding not in (None, "", "hex"):
        raise TraceError(f"event {index} has unsupported encoding {encoding!r}")
    compact = "".join(value.split())
    if compact.startswith(("0x", "0X")):
        compact = compact[2:]
    if compact.startswith(("0X", "0x")):
        compact = compact[2:]
    if len(compact) % 2:
        raise TraceError(f"event {index} hex data has an odd length")
    try:
        return bytes.fromhex(compact)
    except ValueError as error:
        raise TraceError(f"event {index} has invalid hex data") from error


def _parse_policies(raw_policies: Any, source: str) -> list[RetainedPolicy]:
    policies: list[RetainedPolicy] = []
    for index, raw in enumerate(_as_list(raw_policies)):
        if not isinstance(raw, Mapping):
            raise TraceError(f"{source} policy {index} must be an object")
        if "start" in raw and "end" in raw:
            start = _parse_int(raw["start"], "start", index)
            end = _parse_int(raw["end"], "end", index)
        else:
            start = _parse_int(raw.get("address"), "address", index)
            size = _parse_int(raw.get("size"), "size", index)
            end = start + size
        label = str(raw.get("label", raw.get("name", f"{source}[{index}]")))
        policies.append(RetainedPolicy(AddressRange(start, end), label))
    return policies


def _parse_order(value: Any) -> tuple[str, ...]:
    if value is None:
        return ()
    if not isinstance(value, Sequence) or isinstance(value, str):
        raise TraceError("boot order must be a list of names")
    return tuple(str(item) for item in value)


def _static_regions(elf: ELFFile) -> list[StaticRegion]:
    regions: list[StaticRegion] = []
    for section in elf.iter_sections():
        if section.is_null():
            continue
        size = section["sh_size"]
        if not size:
            continue
        flags = section["sh_flags"]
        alloc = bool(flags & SH_FLAGS.SHF_ALLOC)
        writable = bool(flags & SH_FLAGS.SHF_WRITE)
        kind = str(section["sh_type"])
        file_initialized = kind != "SHT_NOBITS"
        regions.append(
            StaticRegion(
                name=section.name or f"section-{len(regions)}",
                range=AddressRange(section["sh_addr"], section["sh_addr"] + size),
                kind=kind,
                file_initialized=file_initialized,
                writable=writable,
                alloc=alloc,
            )
        )
    if any(region.alloc for region in regions):
        return regions

    # Section-less ELF files still expose the loadable layout.
    for index, segment in enumerate(elf.iter_segments()):
        if segment["p_type"] != "PT_LOAD" or not segment["p_memsz"]:
            continue
        start = segment["p_vaddr"]
        end = start + segment["p_memsz"]
        file_end = min(end, start + segment["p_filesz"])
        if file_end > start:
            regions.append(
                StaticRegion(
                    name=f"LOAD[{index}].file",
                    range=AddressRange(start, file_end),
                    kind="PT_LOAD.file",
                    file_initialized=True,
                    writable=bool(int(segment["p_flags"]) & 0x2),
                    alloc=True,
                )
            )
        if end > file_end:
            regions.append(
                StaticRegion(
                    name=f"LOAD[{index}].zero",
                    range=AddressRange(file_end, end),
                    kind="PT_LOAD.mem",
                    file_initialized=False,
                    writable=bool(int(segment["p_flags"]) & 0x2),
                    alloc=True,
                )
            )
    return regions


def _named_retained_policies(
    regions: Sequence[StaticRegion], retained_sections: Iterable[str]
) -> list[RetainedPolicy]:
    requested = {name.lstrip(".") for name in retained_sections}
    policies: list[RetainedPolicy] = []
    for region in regions:
        short_name = region.name.lstrip(".")
        if (
            short_name in requested
            or _RETAINED_SECTION_RE.search(region.name)
        ):
            policies.append(
                RetainedPolicy(region.range, f"elf-section:{region.name}")
            )
    return policies


def _make_budget_report(
    trace: ObservationTrace,
    max_record_bytes: int,
    largest_record_bytes: int,
) -> BudgetReport:
    baseline = trace.baseline_seconds
    observed = trace.observed_seconds
    extra: float | None = None
    fraction: float | None = None
    overhead_ok: bool | None = None
    if baseline is not None or observed is not None:
        if baseline is None or observed is None:
            raise BudgetError(
                "both baseline_seconds and observed_seconds are required "
                "to check observation overhead"
            )
        if baseline <= 0:
            raise BudgetError("baseline_seconds must be positive")
        if observed < baseline:
            raise BudgetError(
                "observed_seconds may not be smaller than baseline_seconds"
            )
        extra = observed - baseline
        fraction = extra / baseline
        overhead_ok = extra <= baseline
    return BudgetReport(
        max_record_bytes=max_record_bytes,
        largest_record_bytes=largest_record_bytes,
        record_limit_ok=largest_record_bytes <= max_record_bytes,
        baseline_seconds=baseline,
        observed_seconds=observed,
        extra_seconds=extra,
        overhead_fraction=fraction,
        overhead_ok=overhead_ok,
    )


def _build_change_records(
    changes: Sequence[TraceEvent],
    observations: Sequence[TraceEvent],
) -> list[ChangeRecord]:
    records: list[ChangeRecord] = []
    for change in changes:
        assert change.address is not None
        address_range = AddressRange(change.address, change.address + change.size)
        if change.data is None:
            records.append(
                ChangeRecord(
                    seq=change.seq,
                    time_ns=change.time_ns,
                    phase=change.phase,
                    kind=change.kind,
                    range=address_range,
                    reason=change.reason,
                    effect="declared-only",
                    changed_bytes=None,
                    prior_digest=None,
                    new_digest=None,
                )
            )
            continue
        prior = _latest_data_before(
            address_range,
            change.seq,
            [*observations, *changes],
        )
        if prior is None:
            effect = "unknown-prior"
            changed_bytes = None
            prior_digest = None
        else:
            prior_range, prior_data = prior
            overlap = address_range.intersection(prior_range)
            if overlap is None:
                effect = "unknown-prior"
                changed_bytes = None
                prior_digest = None
            else:
                before = _slice_range(prior_range, prior_data, overlap)
                after = _slice_range(address_range, change.data, overlap)
                changed_bytes = sum(a != b for a, b in zip(before, after))
                effect = "changed" if changed_bytes else "none"
                prior_digest = _digest(before)
        assert change.data is not None
        records.append(
            ChangeRecord(
                seq=change.seq,
                time_ns=change.time_ns,
                phase=change.phase,
                kind=change.kind,
                range=address_range,
                reason=change.reason,
                effect=effect,
                changed_bytes=changed_bytes,
                prior_digest=prior_digest,
                new_digest=_digest(change.data),
            )
        )
    return records


def _build_observation_records(
    observations: Sequence[TraceEvent],
    changes: Sequence[TraceEvent],
    policies: Sequence[RetainedPolicy],
    phase_by_id: Mapping[str, BootPhase],
) -> list[ObservationRecord]:
    records: list[ObservationRecord] = []
    for observation in observations:
        assert observation.address is not None and observation.data is not None
        address_range = AddressRange(
            observation.address, observation.address + len(observation.data)
        )
        last_change = _last_overlapping_change_before(
            address_range, observation.seq, observation.phase, changes
        )
        prior = _last_overlapping_observation_before(
            address_range, observation.seq, observations
        )
        prior_seq: int | None = None
        prior_phase: str | None = None
        status: str

        if last_change is not None:
            status = (
                "current-after-reinit"
                if last_change.kind == "init"
                else "current-after-write"
            )
        elif prior is None:
            status = "first-observation"
        else:
            prior_obs, prior_range, prior_data = prior
            overlap = address_range.intersection(prior_range)
            assert overlap is not None
            equal = (
                _slice_range(prior_range, prior_data, overlap)
                == _slice_range(address_range, observation.data, overlap)
            )
            prior_seq = prior_obs.seq
            prior_phase = prior_obs.phase
            if prior_obs.phase == observation.phase:
                status = "same-phase-repeat" if equal else "same-phase-change"
            elif equal:
                status = (
                    "retained-across-reset"
                    if (
                        _is_adjacent_phase(
                            prior_obs.phase, observation.phase, phase_by_id
                        )
                        and _range_fully_covered(overlap, policies)
                    )
                    else "prior-value-not-reinitialized"
                )
            else:
                status = "cross-phase-change"

        records.append(
            ObservationRecord(
                seq=observation.seq,
                time_ns=observation.time_ns,
                phase=observation.phase,
                range=address_range,
                digest=_digest(observation.data),
                status=status,
                prior_seq=prior_seq,
                prior_phase=prior_phase,
            )
        )
    return records


def _build_retained_evidence(
    observations: Sequence[TraceEvent],
    changes: Sequence[TraceEvent],
    policies: Sequence[RetainedPolicy],
    phase_by_id: Mapping[str, BootPhase],
) -> tuple[list[RetainedProof], list[CrossPhaseMatch]]:
    proofs: list[RetainedProof] = []
    matches: list[CrossPhaseMatch] = []
    seen_matches: set[tuple[int, int, int, int, str]] = set()
    for after in observations:
        assert after.address is not None and after.data is not None
        after_range = AddressRange(after.address, after.address + len(after.data))
        for before in observations:
            if before.seq >= after.seq:
                continue
            if before.phase == after.phase:
                continue
            assert before.address is not None and before.data is not None
            before_range = AddressRange(
                before.address, before.address + len(before.data)
            )
            overlap = before_range.intersection(after_range)
            if overlap is None:
                continue
            before_bytes = _slice_range(before_range, before.data, overlap)
            after_bytes = _slice_range(after_range, after.data, overlap)
            if before_bytes != after_bytes:
                continue
            if _has_change_between(overlap, before.seq, after.seq, changes):
                continue
            digest = _digest(before_bytes)
            key = (
                overlap.start,
                overlap.end,
                before.seq,
                after.seq,
                digest,
            )
            if key in seen_matches:
                continue
            seen_matches.add(key)
            adjacent = _is_adjacent_phase(
                before.phase, after.phase, phase_by_id
            )
            policy_segments = _covered_segments(overlap, policies)
            is_retained = adjacent and _range_fully_covered(overlap, policies)
            matches.append(
                CrossPhaseMatch(
                    range=overlap,
                    before_seq=before.seq,
                    after_seq=after.seq,
                    before_phase=before.phase,
                    after_phase=after.phase,
                    digest=digest,
                    retained=is_retained,
                )
            )
            if not adjacent:
                continue
            for segment, policy in policy_segments:
                proofs.append(
                    RetainedProof(
                        range=segment,
                        before_seq=before.seq,
                        after_seq=after.seq,
                        before_phase=before.phase,
                        after_phase=after.phase,
                        digest=digest,
                        policy=policy.label,
                    )
                )
    proofs.sort(key=lambda proof: (proof.range.start, proof.after_seq))
    matches.sort(key=lambda match: (match.range.start, match.after_seq))
    return _merge_proofs(proofs), matches


def _build_same_phase_repeats(
    observations: Sequence[TraceEvent],
    changes: Sequence[TraceEvent],
) -> list[SamePhaseRepeat]:
    by_location: dict[tuple[int, int, str], list[TraceEvent]] = {}
    for observation in observations:
        assert observation.address is not None and observation.data is not None
        key = (
            observation.address,
            len(observation.data),
            observation.phase,
        )
        by_location.setdefault(key, []).append(observation)
    repeats: list[SamePhaseRepeat] = []
    for (address, size, phase), group in by_location.items():
        address_range = AddressRange(address, address + size)
        run: list[TraceEvent] = []
        for observation in group:
            assert observation.data is not None
            if run:
                same_value = run[-1].data == observation.data
                changed_between = _has_change_between(
                    address_range, run[-1].seq, observation.seq, changes
                )
                if not same_value or changed_between:
                    if len(run) > 1:
                        _append_repeat(repeats, address_range, phase, run)
                    run = []
            run.append(observation)
        if len(run) > 1:
            _append_repeat(repeats, address_range, phase, run)
    repeats.sort(key=lambda repeat: (repeat.range.start, repeat.first_seq))
    return repeats


def _append_repeat(
    repeats: list[SamePhaseRepeat],
    address_range: AddressRange,
    phase: str,
    run: Sequence[TraceEvent],
) -> None:
    assert run[0].data is not None
    repeats.append(
        SamePhaseRepeat(
            range=address_range,
            first_seq=run[0].seq,
            last_seq=run[-1].seq,
            phase=phase,
            digest=_digest(run[0].data),
        )
    )


def _build_unobserved_ranges(
    regions: Sequence[StaticRegion],
    observations: Sequence[TraceEvent],
    changes: Sequence[TraceEvent],
) -> tuple[list[UnobservedRange], list[UnobservedRange]]:
    coverage: list[AddressRange] = []
    for obs in observations:
        if obs.address is not None and obs.data is not None:
            coverage.append(
                AddressRange(obs.address, obs.address + len(obs.data))
            )
    coverage.extend(
        AddressRange(change.address, change.address + change.size)
        for change in changes
        if change.address is not None and change.data is not None
    )
    coverage = _merge_ranges(coverage)
    writable = [region for region in regions if region.writable]
    target_regions = writable or [region for region in regions if region.alloc]
    unobserved: list[UnobservedRange] = []
    file_only: list[UnobservedRange] = []
    for region in target_regions:
        gaps = _subtract_ranges(region.range, coverage)
        for gap in gaps:
            fully_unobserved = gap == region.range
            evidence = (
                "file-only"
                if region.file_initialized
                else "no-static-initial-value"
            )
            item = UnobservedRange(
                name=region.name,
                range=gap,
                kind=region.kind,
                file_initialized=region.file_initialized,
                evidence=evidence,
            )
            unobserved.append(item)
            if fully_unobserved and region.file_initialized:
                file_only.append(item)
    unobserved.sort(key=lambda item: (item.range.start, item.name))
    file_only.sort(key=lambda item: (item.range.start, item.name))
    return unobserved, file_only


def _build_low_bit_collisions(
    observations: Sequence[TraceEvent], low_bits: int
) -> list[LowBitCollision]:
    mask = (1 << low_bits) - 1
    by_low: dict[int, set[int]] = {}
    for observation in observations:
        if observation.address is None or observation.data is None:
            continue
        by_low.setdefault(observation.address & mask, set()).add(
            observation.address
        )
    return [
        LowBitCollision(
            low_bits=low_bits,
            mask=low,
            addresses=tuple(sorted(addresses)),
        )
        for low, addresses in sorted(by_low.items())
        if len(addresses) > 1
    ]


def _append_warnings(
    warnings: list[str],
    trace: ObservationTrace,
    observations: Sequence[ObservationRecord],
    retained: Sequence[RetainedProof],
    collisions: Sequence[LowBitCollision],
    regions: Sequence[StaticRegion],
) -> None:
    observed_phases = {observation.phase for observation in observations}
    if len(trace.phases) == 1:
        warnings.append(
            "only one boot phase was observed; no complete reboot transition "
            "was confirmed"
        )
    elif len(observed_phases) < 2:
        warnings.append(
            "runtime observations cover fewer than two phases; no complete "
            "reboot transition was confirmed"
        )
    if trace.phases and len(trace.phases) > 1 and not retained:
        warnings.append(
            "no range met all retained-state requirements across adjacent phases"
        )
    if collisions:
        warnings.append(
            "observations with identical low address bits were kept separate by "
            "their full addresses and phases"
        )
    known = [region for region in regions if region.alloc]
    for observation in observations:
        if not any(region.range.overlaps(observation.range) for region in known):
            warnings.append(
                f"observation #{observation.seq} at "
                f"{_format_range(observation.range)} is outside known allocated "
                "ELF regions"
            )
        if observation.status in ("same-phase-change", "cross-phase-change"):
            warnings.append(
                f"observation #{observation.seq} at "
                f"{_format_range(observation.range)} differs from the previous "
                "reading, but no write or init event explains when the change "
                "occurred"
            )


def _last_overlapping_change_before(
    address_range: AddressRange,
    seq: int,
    phase: str,
    changes: Sequence[TraceEvent],
) -> TraceEvent | None:
    for change in reversed(changes):
        if change.seq >= seq:
            continue
        if change.phase != phase:
            continue
        assert change.address is not None
        change_range = AddressRange(
            change.address, change.address + change.size
        )
        if change_range.overlaps(address_range):
            return change
    return None


def _last_overlapping_observation_before(
    address_range: AddressRange,
    seq: int,
    observations: Sequence[TraceEvent],
) -> tuple[TraceEvent, AddressRange, bytes] | None:
    for observation in reversed(observations):
        if observation.seq >= seq:
            continue
        assert observation.address is not None and observation.data is not None
        observation_range = AddressRange(
            observation.address, observation.address + len(observation.data)
        )
        if observation_range.overlaps(address_range):
            return observation, observation_range, observation.data
    return None


def _latest_data_before(
    address_range: AddressRange,
    seq: int,
    events: Sequence[TraceEvent],
) -> tuple[AddressRange, bytes] | None:
    for event in reversed(events):
        if event.seq >= seq:
            continue
        if event.address is None or event.data is None:
            continue
        event_range = AddressRange(event.address, event.address + len(event.data))
        if event_range.overlaps(address_range):
            return event_range, event.data
    return None


def _has_change_between(
    address_range: AddressRange,
    before_seq: int,
    after_seq: int,
    changes: Sequence[TraceEvent],
) -> bool:
    for change in changes:
        if not before_seq < change.seq < after_seq:
            continue
        assert change.address is not None
        change_range = AddressRange(
            change.address, change.address + change.size
        )
        if change_range.overlaps(address_range):
            return True
    return False


def _is_adjacent_phase(
    before_phase: str,
    after_phase: str,
    phase_by_id: Mapping[str, BootPhase],
) -> bool:
    before = phase_by_id.get(before_phase)
    after = phase_by_id.get(after_phase)
    return (
        before is not None
        and after is not None
        and after.index == before.index + 1
    )


def _slice_range(
    address_range: AddressRange, data: bytes, wanted: AddressRange
) -> bytes:
    start = wanted.start - address_range.start
    end = wanted.end - address_range.start
    return data[start:end]


def _digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _range_fully_covered(
    address_range: AddressRange, policies: Sequence[RetainedPolicy]
) -> bool:
    return bool(_covered_segments(address_range, policies))


def _covered_segments(
    address_range: AddressRange, policies: Sequence[RetainedPolicy]
) -> list[tuple[AddressRange, RetainedPolicy]]:
    intersections: list[tuple[AddressRange, RetainedPolicy]] = []
    for policy in policies:
        overlap = address_range.intersection(policy.range)
        if overlap is not None:
            intersections.append((overlap, policy))
    merged = _merge_ranges([entry[0] for entry in intersections])
    if len(merged) != 1 or merged[0] != address_range:
        return []
    labels = sorted({entry[1].label for entry in intersections})
    return [(address_range, RetainedPolicy(address_range, "+".join(labels)))]


def _merge_proofs(proofs: Sequence[RetainedProof]) -> list[RetainedProof]:
    merged: list[RetainedProof] = []
    for proof in proofs:
        if (
            merged
            and merged[-1].after_seq == proof.after_seq
            and merged[-1].before_seq == proof.before_seq
            and merged[-1].range.end == proof.range.start
            and merged[-1].digest == proof.digest
            and merged[-1].policy == proof.policy
        ):
            previous = merged[-1]
            merged[-1] = RetainedProof(
                range=AddressRange(previous.range.start, proof.range.end),
                before_seq=previous.before_seq,
                after_seq=previous.after_seq,
                before_phase=previous.before_phase,
                after_phase=previous.after_phase,
                digest=previous.digest,
                policy=previous.policy,
            )
        else:
            merged.append(proof)
    return merged


def _merge_policies(
    policies: Sequence[RetainedPolicy],
) -> list[RetainedPolicy]:
    if not policies:
        return []
    ordered = sorted(policies, key=lambda policy: (policy.range.start, policy.range.end))
    merged: list[RetainedPolicy] = []
    for policy in ordered:
        if (
            merged
            and policy.range.start <= merged[-1].range.end
            and policy.label == merged[-1].label
        ):
            previous = merged[-1]
            merged[-1] = RetainedPolicy(
                AddressRange(
                    previous.range.start,
                    max(previous.range.end, policy.range.end),
                ),
                previous.label,
            )
        else:
            merged.append(policy)
    return merged


def _merge_ranges(ranges: Sequence[AddressRange]) -> list[AddressRange]:
    ordered = sorted(ranges, key=lambda value: (value.start, value.end))
    merged: list[AddressRange] = []
    for value in ordered:
        if merged and value.start <= merged[-1].end:
            merged[-1] = AddressRange(
                merged[-1].start, max(merged[-1].end, value.end)
            )
        else:
            merged.append(value)
    return merged


def _subtract_ranges(
    container: AddressRange, cutter: Sequence[AddressRange]
) -> list[AddressRange]:
    result: list[AddressRange] = []
    cursor = container.start
    for value in _merge_ranges(cutter):
        if value.end <= cursor:
            continue
        if value.start >= container.end:
            break
        if value.start > cursor:
            result.append(AddressRange(cursor, min(value.start, container.end)))
        cursor = max(cursor, value.end)
        if cursor >= container.end:
            break
    if cursor < container.end:
        result.append(AddressRange(cursor, container.end))
    return [value for value in result if value.start < value.end]


def _validate_event_phases(
    events: Sequence[TraceEvent], phase_by_id: Mapping[str, BootPhase]
) -> None:
    for event in events:
        if event.kind in ("boot", "reset"):
            continue
        if event.phase not in phase_by_id:
            raise TraceError(f"event #{event.seq} refers to unknown phase {event.phase!r}")


def _parse_int(value: Any, field: str, index: int) -> int:
    if isinstance(value, int) and not isinstance(value, bool):
        return value
    if isinstance(value, str):
        try:
            return int(value, 0)
        except ValueError:
            try:
                return int(value, 10)
            except ValueError as error:
                raise TraceError(
                    f"event {index} has invalid {field} {value!r}"
                ) from error
    raise TraceError(f"event {index} has invalid {field} {value!r}")


def _optional_float(value: Any) -> float | None:
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise TraceError(f"expected a number, got {value!r}")
    result = float(value)
    if not math.isfinite(result):
        raise TraceError(f"expected a finite number, got {value!r}")
    return result


def _as_list(value: Any) -> list[Any]:
    if value is None:
        return []
    if isinstance(value, list):
        return value
    return [value]


def _string_field(raw: Mapping[str, Any], *names: str) -> str | None:
    for name in names:
        value = raw.get(name)
        if value is not None:
            return str(value)
    return None


def _optional_string(value: Any) -> str | None:
    return None if value is None else str(value)


def _format_range(address_range: AddressRange) -> str:
    return f"{address_range.start:#018x}..{address_range.end:#018x}"
