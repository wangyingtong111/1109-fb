"""Domain model for read-only runtime view overlap forensics.

A *view* is a named, contiguous virtual address range that a debuggee program
exposes as one of its two measurement views.  The relationship between two
views is decided at runtime by the program: it is not derivable from static
symbol positions in the ELF file.

Every verdict in this package is grounded in virtual addresses and in the
mappings that own those addresses.  View names and identical byte contents are
recorded as corroboration only and never take the place of address and
ownership evidence.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from enum import Enum
from typing import Any, Dict, List, Optional


class Verdict(Enum):
    """Relationship between two observed views.

    The enum values are stable strings so that reports serialize verbatim.
    """

    #: Both ranges exist and cover exactly the same virtual addresses.
    IDENTICAL_RANGE = "identical_range"
    #: Both ranges exist and only a strict sub-range is shared.
    PARTIAL_OVERLAP = "partial_overlap"
    #: Both ranges exist at disjoint virtual addresses; equal content, if any,
    #: means an independent copy rather than shared bytes.
    DISJOINT_COPY = "disjoint_copy"
    #: The current round did not capture enough evidence for a conclusion.
    INCOMPLETE = "incomplete"


class ReadStatus(Enum):
    """Outcome of a bounded read of a single memory chunk."""

    OK = "ok"
    UNREADABLE = "unreadable"


@dataclass(frozen=True)
class Segment:
    """One parsed memory mapping (one maps line or one GDB mapping row)."""

    start: int
    end: int
    perms: str
    offset: int
    device: str
    inode: int
    path: str

    @property
    def size(self) -> int:
        return self.end - self.start

    def to_dict(self) -> Dict[str, Any]:
        data = asdict(self)
        data["start"] = hex(self.start)
        data["end"] = hex(self.end)
        data["offset"] = hex(self.offset)
        return data


@dataclass(frozen=True)
class ViewSpec:
    """A view as captured in one observation round."""

    name: str
    start: int
    size: int

    @property
    def end(self) -> int:
        return self.start + self.size

    def to_dict(self) -> Dict[str, Any]:
        return {"name": self.name, "start": hex(self.start), "size": self.size}


class MissingView(ViewSpec):
    """A view that the current round could not sample."""

    def __init__(self, name: str) -> None:
        super().__init__(name=name, start=0, size=0)

    def to_dict(self) -> Dict[str, Any]:
        return {"name": self.name, "missing": True}


@dataclass(frozen=True)
class ReadRecord:
    """A single bounded native read, kept verbatim for replay."""

    address: int
    size: int
    status: ReadStatus
    sha256: str
    view: Optional[str]
    view_key: str
    error: Optional[str] = None
    duration_us: int = 0

    def to_dict(self) -> Dict[str, Any]:
        return {
            "address": hex(self.address),
            "size": self.size,
            "status": self.status.value,
            "sha256": self.sha256,
            "view": self.view,
            "view_key": self.view_key,
            "error": self.error,
            "duration_us": self.duration_us,
        }


@dataclass(frozen=True)
class ViewReadSummary:
    """Per-view reading outcome."""

    spec: ViewSpec
    readable_size: int
    unreadable_ranges: List[Dict[str, int]] = field(default_factory=list)
    content_sha256: Optional[str] = None

    @property
    def fully_readable(self) -> bool:
        return self.readable_size == self.spec.size and not self.unreadable_ranges

    def to_dict(self) -> Dict[str, Any]:
        return {
            "spec": self.spec.to_dict(),
            "readable_size": self.readable_size,
            "unreadable_ranges": [
                {"start": hex(item["start"]), "end": hex(item["end"])}
                for item in self.unreadable_ranges
            ],
            "content_sha256": self.content_sha256,
            "fully_readable": self.fully_readable,
        }


@dataclass(frozen=True)
class OverlapInterval:
    """A shared byte interval, attributed to the mapping that owns it."""

    start: int
    end: int
    owner: Optional[Segment]

    @property
    def size(self) -> int:
        return self.end - self.start

    def to_dict(self) -> Dict[str, Any]:
        return {
            "start": hex(self.start),
            "end": hex(self.end),
            "size": self.size,
            "owner": self.owner.to_dict() if self.owner is not None else None,
        }


@dataclass
class ObservationReport:
    """The audit-ready verdict for one observation round."""

    observation_id: str
    verdict: Verdict
    views: List[ViewSpec]
    missing_views: List[str]
    overlaps: List[OverlapInterval]
    view_summaries: List[ViewReadSummary]
    inaccessible_ranges: List[Dict[str, int]]
    verified_intervals: List[Dict[str, int]]
    content_equal: Optional[bool]
    maps_sha256: str
    chunk_size: int
    evidence_complete: bool = True
    note: str = ""

    def to_dict(self) -> Dict[str, Any]:
        def encode_ranges(ranges: List[Dict[str, int]]) -> List[Dict[str, str]]:
            return [
                {"start": hex(item["start"]), "end": hex(item["end"])}
                for item in ranges
            ]

        return {
            "observation_id": self.observation_id,
            "verdict": self.verdict.value,
            "views": [view.to_dict() for view in self.views],
            "missing_views": list(self.missing_views),
            "overlaps": [overlap.to_dict() for overlap in self.overlaps],
            "view_summaries": [summary.to_dict() for summary in self.view_summaries],
            "inaccessible_ranges": encode_ranges(self.inaccessible_ranges),
            "verified_intervals": encode_ranges(self.verified_intervals),
            "content_equal": self.content_equal,
            "maps_sha256": self.maps_sha256,
            "chunk_size": self.chunk_size,
            "evidence_complete": self.evidence_complete,
            "note": self.note,
        }


def intersect(
    start_a: int, end_a: int, start_b: int, end_b: int
) -> Optional[Dict[str, int]]:
    """Return the half-open intersection of two ranges, or ``None``."""

    lo = max(start_a, start_b)
    hi = min(end_a, end_b)
    if lo < hi:
        return {"start": lo, "end": hi}
    return None
