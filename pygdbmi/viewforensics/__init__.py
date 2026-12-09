"""Read-only runtime forensics for two measurement views in a local ELF.

The package answers one question with native evidence: do the two views
currently overlap in virtual address space, and if only part intersects,
exactly which byte interval is shared?
"""

from pygdbmi.viewforensics.analyze import (
    CollectedRound,
    analyze_round,
    collect_round,
)
from pygdbmi.viewforensics.bundle import (
    EvidenceBundle,
    ReplayError,
    ReplaySource,
    capture_to_bundle,
)
from pygdbmi.viewforensics.comparisons import compare_observations
from pygdbmi.viewforensics.gdb_source import GdbEvidenceSource
from pygdbmi.viewforensics.maps import parse_maps
from pygdbmi.viewforensics.model import (
    MissingView,
    ObservationReport,
    ReadRecord,
    ReadStatus,
    Segment,
    Verdict,
    ViewSpec,
)
from pygdbmi.viewforensics.sources import (
    EvidenceSource,
    InMemorySource,
    MemoryReadError,
    ProcfsSource,
)

__all__ = [
    "CollectedRound",
    "EvidenceBundle",
    "EvidenceSource",
    "GdbEvidenceSource",
    "InMemorySource",
    "MemoryReadError",
    "MissingView",
    "ObservationReport",
    "ProcfsSource",
    "ReadRecord",
    "ReadStatus",
    "ReplayError",
    "ReplaySource",
    "Segment",
    "Verdict",
    "ViewSpec",
    "analyze_round",
    "capture_to_bundle",
    "collect_round",
    "compare_observations",
    "parse_maps",
]
