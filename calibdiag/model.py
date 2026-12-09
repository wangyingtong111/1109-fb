"""Typed data structures shared across the static and runtime layers."""

from __future__ import annotations

from dataclasses import dataclass, field

from . import EVIDENCE_RUNTIME, EVIDENCE_STATIC


@dataclass(frozen=True)
class ImageIdentity:
    """Fingerprints that bind a report to one concrete ELF file.

 ``path`` is the file the report was generated from; ``sha256`` and
    ``build_id`` come from the file contents / its GNU build-id note so the
    report can be independently matched to the actual image even if the path
    is later renamed.
    """

    path: str
    sha256: str
    build_id: str | None

    def to_dict(self) -> dict[str, str | None]:
        return {
            "path": self.path,
            "sha256": self.sha256,
            "build_id": self.build_id,
        }


@dataclass(frozen=True)
class CandidateTable:
    """A calibration table that *exists in the image*.

    This is purely static evidence: the table is addressable, but nothing
    here proves a run read it. Two candidates may legitimately carry the same
    ``check_value``; ``table_id`` stays unique because it is derived from the
    symbol and image fingerprints rather than the data.
    """

    table_id: str
    symbol: str
    section: str
    vaddr: int
    size: int
    elem_size: int
    elem_count: int
    check_value: int | None
    check_value_hex: str | None
    sha256: str
    evidence: str = EVIDENCE_STATIC

    def contains(self, addr: int) -> bool:
        return self.vaddr <= addr < self.vaddr + self.size

    def to_dict(self) -> dict[str, object]:
        return {
            "table_id": self.table_id,
            "symbol": self.symbol,
            "section": self.section,
            "vaddr": _hex(self.vaddr),
            "size": self.size,
            "elem_size": self.elem_size,
            "elem_count": self.elem_count,
            "check_value": _maybe_hex(self.check_value),
            "check_value_int": self.check_value,
            "sha256": self.sha256,
            "evidence": self.evidence,
        }


@dataclass(frozen=True)
class ObservedPoint:
    """One observed sample point inside a table."""

    index: int
    address: int
    value: int | None

    def to_dict(self) -> dict[str, object]:
        return {
            "index": self.index,
            "address": _hex(self.address),
            "value": _maybe_hex(self.value),
            "state": "observed",
        }


@dataclass
class RuntimeTable:
    """A table the run was *actually observed reading*.

    ``points`` is a bounded map of sample index -> observation. Indices that
    fall inside the recorded window but were never read are emitted as
    explicit ``unknown`` points; absent observations are never guessed.
    """

    table_id: str
    symbol: str
    runtime_address: int
    access_count: int
    points: dict[int, ObservedPoint] = field(default_factory=dict)
    first_access: int | None = None
    last_access: int | None = None
    evidence: str = EVIDENCE_RUNTIME

    def to_dict(self) -> dict[str, object]:
        ordered = sorted(self.points.values(), key=lambda p: p.index)
        return {
            "table_id": self.table_id,
            "symbol": self.symbol,
            "runtime_address": _hex(self.runtime_address),
            "first_access_address": _maybe_hex(self.first_access),
            "last_access_address": _maybe_hex(self.last_access),
            "access_count": self.access_count,
            "observed_count": len(self.points),
            "evidence": self.evidence,
            "points": [point.to_dict() for point in ordered],
        }


def _hex(value: int) -> str:
    return f"0x{value:x}"


def _maybe_hex(value: int | None) -> str | None:
    return None if value is None else _hex(value)
