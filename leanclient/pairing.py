"""Segment-wise versus batch pairing of two segmented collection sources.

Two collection sources each hand over their samples split into segments.
Samples taken at the same time are paired.  There are two ways to read the
data:

* segment_pairing pairs the two sides segment by segment (the segment with
  index ``k`` on the left is zipped with segment ``k`` on the right) and
  concatenates the resulting pairs.
* batch_pairing first flattens both sides into a single sample stream and
  then zips the two whole streams.

When the segment boundaries (the cumulative prefix lengths) line up on both
sides, both readings produce exactly the same pairs.  When a boundary is
shifted while the total length stays identical, segment-wise pairing drops a
sample early; first_mismatch_segment reports the first segment whose boundary
stops agreeing, without ever looking at the sample values.

The functions here mirror the executable Lean definitions in
``pairing/Pairing/SegmentPairing.lean`` one-to-one.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Generic, List, Optional, Sequence, Tuple, TypeVar

__all__ = [
    "PairingReport",
    "PairingConclusion",
    "prefix_length",
    "boundary_aligned_at",
    "boundaries_aligned",
    "segment_pairing",
    "batch_pairing",
    "first_mismatch_segment",
    "dropped_in_segment",
    "build_report",
    "compare_readings",
    "PairingKernel",
]

A = TypeVar("A")
B = TypeVar("B")


def _zip(left: Sequence[A], right: Sequence[B]) -> List[Tuple[A, B]]:
    """Lean ``List.zip``: pair up to the shorter length."""
    return list(zip(left, right))


def prefix_length(segments: Sequence[Sequence[A]], k: int) -> int:
    """Cumulative sample count of the first ``k`` segments (Lean prefixLength)."""
    return sum(len(segment) for segment in segments[:k])


def boundary_aligned_at(
    seg_a: Sequence[Sequence[A]], seg_b: Sequence[Sequence[B]], k: int
) -> bool:
    """Whether the boundary after the first ``k`` segments lines up."""
    return prefix_length(seg_a, k) == prefix_length(seg_b, k)


def boundaries_aligned(
    seg_a: Sequence[Sequence[A]], seg_b: Sequence[Sequence[B]]
) -> bool:
    """Whether every common-segment boundary lines up (Lean BoundariesAligned)."""
    common = min(len(seg_a), len(seg_b))
    return all(boundary_aligned_at(seg_a, seg_b, k) for k in range(common + 1))


def segment_pairing(
    seg_a: Sequence[Sequence[A]], seg_b: Sequence[Sequence[B]]
) -> List[Tuple[A, B]]:
    """Pair segment by segment, then concatenate the per-segment pairs."""
    pairs: List[Tuple[A, B]] = []
    for left, right in zip(seg_a, seg_b):
        pairs.extend(_zip(left, right))
    return pairs


def batch_pairing(
    seg_a: Sequence[Sequence[A]], seg_b: Sequence[Sequence[B]]
) -> List[Tuple[A, B]]:
    """Flatten both sides first, then zip the two whole streams."""
    flat_a = [sample for segment in seg_a for sample in segment]
    flat_b = [sample for segment in seg_b for sample in segment]
    return _zip(flat_a, flat_b)


def first_mismatch_segment(
    seg_a: Sequence[Sequence[A]], seg_b: Sequence[Sequence[B]]
) -> Optional[int]:
    """Return the first segment index whose boundary does not line up.

    Returns ``None`` when every common-segment boundary agrees.  Only the
    actual segment positions (cumulative lengths) are inspected, so a sample
    moved across a boundary that happens to equal its neighbour is detected.
    """
    common = min(len(seg_a), len(seg_b))
    for k in range(common + 1):
        if not boundary_aligned_at(seg_a, seg_b, k):
            return k
    return None


def dropped_in_segment(
    seg_a: Sequence[Sequence[A]], seg_b: Sequence[Sequence[B]]
) -> List[int]:
    """Samples dropped inside each common segment (the per-segment length gap)."""
    return [
        max(len(left), len(right)) - min(len(left), len(right))
        for left, right in zip(seg_a, seg_b)
    ]


@dataclass(frozen=True)
class PairingConclusion:
    """Status of each of the two pairing readings for one run."""

    segment_aligned: bool
    batch_aligned: bool
    readings_agree: bool

    @property
    def status(self) -> str:
        """Human-readable combined conclusion."""
        return "aligned" if self.readings_agree else "diverged"


@dataclass(frozen=True)
class PairingReport(Generic[A, B]):
    """Full executable report for one segmented run.

    Mirrors the Lean SegmentPairingReport and adds the batch-side data so the
    Python side can answer the side-by-side reading question directly.
    """

    seg_a: Tuple[Tuple[A, ...], ...]
    seg_b: Tuple[Tuple[B, ...], ...]
    segment_pairs: Tuple[Tuple[A, B], ...]
    batch_pairs: Tuple[Tuple[A, B], ...]
    first_mismatch: Optional[int]
    aligned: bool
    last_pair: Optional[Tuple[A, B]]
    dropped_in_segment: Tuple[int, ...]
    segment_dropped: int
    batch_dropped: int
    conclusion: PairingConclusion

    @property
    def pairs(self) -> List[Tuple[A, B]]:
        """The pairs actually retained by the segment-wise reading."""
        return list(self.segment_pairs)

    def to_dict(self) -> dict:
        """JSON-friendly snapshot of every reported quantity."""
        return {
            "seg_a": [list(segment) for segment in self.seg_a],
            "seg_b": [list(segment) for segment in self.seg_b],
            "segment_pairs": [list(pair) for pair in self.segment_pairs],
            "batch_pairs": [list(pair) for pair in self.batch_pairs],
            "first_mismatch": self.first_mismatch,
            "aligned": self.aligned,
            "last_pair": None if self.last_pair is None else list(self.last_pair),
            "dropped_in_segment": list(self.dropped_in_segment),
            "segment_dropped": self.segment_dropped,
            "batch_dropped": self.batch_dropped,
            "conclusion": {
                "segment_aligned": self.conclusion.segment_aligned,
                "batch_aligned": self.conclusion.batch_aligned,
                "readings_agree": self.conclusion.readings_agree,
                "status": self.conclusion.status,
            },
        }


def build_report(
    seg_a: Sequence[Sequence[A]], seg_b: Sequence[Sequence[B]]
) -> PairingReport[A, B]:
    """Compute both readings and the full divergence report for a run."""
    seg_pairs = segment_pairing(seg_a, seg_b)
    batched = batch_pairing(seg_a, seg_b)
    aligned = boundaries_aligned(seg_a, seg_b)
    mismatch = first_mismatch_segment(seg_a, seg_b)
    per_segment_dropped = dropped_in_segment(seg_a, seg_b)

    flat_a = [sample for segment in seg_a for sample in segment]
    flat_b = [sample for segment in seg_b for sample in segment]
    batch_dropped = max(len(flat_a), len(flat_b)) - min(len(flat_a), len(flat_b))
    segment_dropped = sum(per_segment_dropped)

    readings_agree = seg_pairs == batched
    conclusion = PairingConclusion(
        segment_aligned=aligned,
        batch_aligned=(len(flat_a) == len(flat_b)),
        readings_agree=readings_agree,
    )

    return PairingReport(
        seg_a=tuple(tuple(segment) for segment in seg_a),
        seg_b=tuple(tuple(segment) for segment in seg_b),
        segment_pairs=tuple(seg_pairs),
        batch_pairs=tuple(batched),
        first_mismatch=mismatch,
        aligned=aligned,
        last_pair=seg_pairs[-1] if seg_pairs else None,
        dropped_in_segment=tuple(per_segment_dropped),
        segment_dropped=segment_dropped,
        batch_dropped=batch_dropped,
        conclusion=conclusion,
    )


def compare_readings(
    seg_a: Sequence[Sequence[A]], seg_b: Sequence[Sequence[B]]
) -> PairingReport[A, B]:
    """Side-by-side check of the segment-wise and batch readings.

    From the returned report the caller recovers the actual last retained
    pair, how many samples were discarded, and each reading's status.
    """
    return build_report(seg_a, seg_b)


@dataclass
class PairingKernel(Generic[A, B]):
    """Versioned wrapper around the pure pairing functions.

    Every computed report is stored under the kernel version that produced
    it.  Swapping the order of the sample inputs or correcting a boundary
    creates a new run key, while reports produced earlier stay bound to the
    version that generated them.
    """

    version: str = "1.0.0"
    _runs: dict = field(default_factory=dict, init=False, repr=False)

    def _key(
        self, seg_a: Sequence[Sequence[A]], seg_b: Sequence[Sequence[B]]
    ) -> Tuple[Tuple[Tuple[A, ...], ...], Tuple[Tuple[B, ...], ...]]:
        return (
            tuple(tuple(segment) for segment in seg_a),
            tuple(tuple(segment) for segment in seg_b),
        )

    def run(
        self, seg_a: Sequence[Sequence[A]], seg_b: Sequence[Sequence[B]]
    ) -> PairingReport[A, B]:
        """Compute (or fetch the cached) report for a run under this version."""
        key = self._key(seg_a, seg_b)
        cached = self._runs.get(key)
        if cached is not None:
            return cached[1]
        report = build_report(seg_a, seg_b)
        self._runs[key] = (self.version, report)
        return report

    def stored_version(
        self, seg_a: Sequence[Sequence[A]], seg_b: Sequence[Sequence[B]]
    ) -> Optional[str]:
        """Return the version that produced the stored report, if any."""
        entry = self._runs.get(self._key(seg_a, seg_b))
        return None if entry is None else entry[0]

    def swap_sides(
        self, seg_a: Sequence[Sequence[A]], seg_b: Sequence[Sequence[B]]
    ) -> PairingReport[B, A]:
        """Run with the two sources exchanged, as a distinct run."""
        return self.run(seg_b, seg_a)

    def with_boundary_corrected(
        self,
        seg_a: Sequence[Sequence[A]],
        corrected_a: Sequence[Sequence[A]],
        seg_b: Sequence[Sequence[B]],
    ) -> PairingReport[A, B]:
        """Re-run after fixing one side's boundaries; the old run is untouched."""
        return self.run(corrected_a, seg_b)

    def runs(self) -> int:
        """Number of distinct runs currently stored by the kernel."""
        return len(self._runs)
