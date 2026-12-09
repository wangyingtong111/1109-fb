"""Capture one observation round and derive the overlap verdict.

The split between :class:`CollectedRound` (raw native evidence) and
:func:`analyze_round` (the deterministic interpretation) is deliberate: the
same saved evidence can be replayed byte-for-byte without touching the target
again.
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Sequence, Tuple

from pygdbmi.viewforensics.maps import (
    maps_fingerprint,
    parse_maps,
    readable_holes,
    split_by_owners,
)
from pygdbmi.viewforensics.model import (
    MissingView,
    OverlapInterval,
    ReadRecord,
    ReadStatus,
    Segment,
    Verdict,
    ViewReadSummary,
    ViewSpec,
    intersect,
)
from pygdbmi.viewforensics.sources import EvidenceSource, MemoryReadError, timed_read


DEFAULT_CHUNK_SIZE = 65536


def chunk_intervals(start: int, size: int, chunk_size: int) -> List[Tuple[int, int]]:
    """Split a view into bounded native reads of at most ``chunk_size``."""

    chunks = []
    remaining = size
    cursor = start
    while remaining > 0:
        step = min(remaining, chunk_size)
        chunks.append((cursor, step))
        cursor += step
        remaining -= step
    return chunks


def merge_ranges(ranges: Sequence[Dict[str, int]]) -> List[Dict[str, int]]:
    """Merge adjacent/overlapping half-open integer ranges."""

    if not ranges:
        return []
    ordered = sorted(ranges, key=lambda item: (item["start"], item["end"]))
    merged = [dict(ordered[0])]
    for item in ordered[1:]:
        last = merged[-1]
        if item["start"] <= last["end"]:
            last["end"] = max(last["end"], item["end"])
        else:
            merged.append(dict(item))
    return merged


@dataclass
class CollectedRound:
    """Raw evidence captured in one bounded, read-only observation round."""

    observation_id: str
    requested_views: List[ViewSpec]
    captured_views: List[ViewSpec]
    missing_view_names: List[str]
    maps_text: str
    maps_sha256: str
    read_records: List[ReadRecord] = field(default_factory=list)
    view_keys: Dict[str, str] = field(default_factory=dict)
    chunk_size: int = DEFAULT_CHUNK_SIZE
    total_bytes_requested: int = 0
    total_bytes_read: int = 0
    duration_us: int = 0

    def records_for(self, view_key: str) -> List[ReadRecord]:
        return [
            record for record in self.read_records if record.view_key == view_key
        ]


def collect_round(
    source: EvidenceSource,
    observation_id: str,
    views: Sequence[ViewSpec],
    chunk_size: int = DEFAULT_CHUNK_SIZE,
) -> CollectedRound:
    """Capture maps and every available view through bounded native reads.

    ``views`` may contain :class:`MissingView` entries: a view that the current
    round could not sample is recorded as missing rather than silently dropped.
    """

    maps_text = source.read_maps()
    requested = [view for view in views if not isinstance(view, MissingView)]
    missing = [view.name for view in views if isinstance(view, MissingView)]

    round_data = CollectedRound(
        observation_id=observation_id,
        requested_views=list(requested),
        captured_views=list(requested),
        missing_view_names=missing,
        maps_text=maps_text,
        maps_sha256=maps_fingerprint(maps_text),
        chunk_size=chunk_size,
    )

    for index, view in enumerate(requested):
        view_key = "%s#%d" % (view.name, index)
        round_data.view_keys[view_key] = view.name
        round_data.total_bytes_requested += view.size
        for address, size in chunk_intervals(view.start, view.size, chunk_size):
            try:
                data, elapsed_us = timed_read(source, address, size)
            except MemoryReadError as exc:
                round_data.read_records.append(
                    ReadRecord(
                        address=address,
                        size=size,
                        status=ReadStatus.UNREADABLE,
                        sha256="",
                        view=view.name,
                        view_key=view_key,
                        error=str(exc),
                    )
                )
                continue

            digest = hashlib.sha256(data).hexdigest()
            round_data.read_records.append(
                ReadRecord(
                    address=address,
                    size=size,
                    status=ReadStatus.OK,
                    sha256=digest,
                    view=view.name,
                    view_key=view_key,
                    duration_us=elapsed_us,
                )
            )
            round_data.total_bytes_read += size
            round_data.duration_us += elapsed_us

    return round_data


def _summarize_view(
    view: ViewSpec, records: Sequence[ReadRecord], segments: Sequence[Segment]
) -> ViewReadSummary:
    digest = hashlib.sha256()
    readable_size = 0
    unreadable = list(readable_holes(list(segments), view.start, view.end))
    for record in sorted(records, key=lambda item: item.address):
        if record.status == ReadStatus.OK:
            digest.update(record.sha256.encode("ascii"))
            readable_size += record.size
        else:
            unreadable.append(
                {"start": record.address, "end": record.address + record.size}
            )
    content_sha256 = digest.hexdigest() if readable_size == view.size else None
    return ViewReadSummary(
        spec=view,
        readable_size=readable_size,
        unreadable_ranges=merge_ranges(unreadable),
        content_sha256=content_sha256,
    )


def _overlap_intervals(
    segments: Sequence[Segment], start: int, end: int
) -> List[OverlapInterval]:
    return [
        OverlapInterval(start=piece.start, end=piece.end, owner=piece)
        for piece in split_by_owners(list(segments), start, end)
    ]


def analyze_round(round_data: CollectedRound) -> "ObservationReport":
    """Deterministically turn captured evidence into an audit report."""

    from pygdbmi.viewforensics.model import ObservationReport

    segments = parse_maps(round_data.maps_text)
    summaries = [
        _summarize_view(
            view,
            round_data.records_for("%s#%d" % (view.name, index)),
            segments,
        )
        for index, view in enumerate(round_data.captured_views)
    ]
    inaccessible = merge_ranges(
        [hole for summary in summaries for hole in summary.unreadable_ranges]
    )

    overlaps: List[OverlapInterval] = []
    verified: List[Dict[str, int]] = []
    content_equal: Optional[bool] = None
    verdict = Verdict.INCOMPLETE
    note = ""

    if round_data.missing_view_names:
        note = (
            "only %d of the views were sampled this round; "
            "no sharing conclusion is possible"
            % len(round_data.captured_views)
        )
    elif len(round_data.captured_views) < 2:
        note = "fewer than two views were captured; evidence is incomplete"
    else:
        left, right = round_data.captured_views[0], round_data.captured_views[1]
        geometry = intersect(left.start, left.end, right.start, right.end)
        if geometry is None:
            verdict = Verdict.DISJOINT_COPY
            note = (
                "virtual address ranges do not intersect; matching bytes, if "
                "any, are independent copies"
            )
            if len(summaries) == 2 and all(
                summary.content_sha256 is not None for summary in summaries
            ):
                content_equal = (
                    summaries[0].content_sha256 == summaries[1].content_sha256
                )
        else:
            overlaps = _overlap_intervals(
                segments, geometry["start"], geometry["end"]
            )
            overlap_holes = merge_ranges(
                readable_holes(
                    segments, geometry["start"], geometry["end"]
                )
                + [
                    {
                        "start": record.address,
                        "end": record.address + record.size,
                    }
                    for record in round_data.read_records
                    if record.status == ReadStatus.UNREADABLE
                    and geometry["start"] <= record.address
                    and record.address + record.size <= geometry["end"]
                ]
            )
            readable_overlap = geometry["end"] - geometry["start"] - sum(
                hole["end"] - hole["start"] for hole in overlap_holes
            )
            if overlap_holes:
                verified = merge_ranges(
                    [
                        {
                            "start": max(geometry["start"], record.address),
                            "end": min(
                                geometry["end"], record.address + record.size
                            ),
                        }
                        for record in round_data.read_records
                        if record.status == ReadStatus.OK
                        and record.address < geometry["end"]
                        and record.address + record.size > geometry["start"]
                    ]
                )
                note = (
                    "overlap is geometrically certain but part of the shared "
                    "interval could not be read natively"
                )
                if readable_overlap > 0:
                    verdict = Verdict.PARTIAL_OVERLAP
            else:
                verified = [{"start": geometry["start"], "end": geometry["end"]}]
                if (
                    left.start == right.start
                    and left.end == right.end
                ):
                    verdict = Verdict.IDENTICAL_RANGE
                    note = "both views name the same virtual address range"
                else:
                    verdict = Verdict.PARTIAL_OVERLAP
                    note = "only the reported interval is shared by the two views"

    evidence_complete = (
        not round_data.missing_view_names
        and not inaccessible
        and verdict != Verdict.INCOMPLETE
    )

    return ObservationReport(
        observation_id=round_data.observation_id,
        verdict=verdict,
        views=list(round_data.captured_views),
        missing_views=list(round_data.missing_view_names),
        overlaps=overlaps,
        view_summaries=summaries,
        inaccessible_ranges=inaccessible,
        verified_intervals=verified,
        content_equal=content_equal,
        maps_sha256=round_data.maps_sha256,
        chunk_size=round_data.chunk_size,
        evidence_complete=evidence_complete,
        note=note,
    )
