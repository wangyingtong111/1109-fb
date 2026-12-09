"""Parsing and querying of native memory mapping tables.

Two read-only native sources are accepted:

* the ``/proc/<pid>/maps`` text format (space separated fields);
* the console text returned by GDB for ``info proc mappings``, whose newer
  versions print a column header and whose older versions omit it.

Only read access is ever performed; parsing text cannot perturb the debuggee.
"""

from __future__ import annotations

import hashlib
import re
from typing import List, Optional

from pygdbmi.viewforensics.model import Segment


_RANGE_RE = re.compile(r"^([0-9a-fA-F]+)-([0-9a-fA-F]+)$")
_HEX_RE = re.compile(r"^0x[0-9a-fA-F]+$")


def parse_maps(text: str) -> List[Segment]:
    """Parse procfs or GDB ``info proc mappings`` text into segments.

    Lines that do not describe a mapping are ignored, which keeps the parser
    robust against GDB banners and column headers.
    """

    segments: List[Segment] = []
    for raw_line in text.splitlines():
        line = raw_line.strip()
        if not line:
            continue
        fields = line.split()

        range_match = _RANGE_RE.match(fields[0])
        if range_match is not None:
            # procfs: start-end perms offset dev inode [path]
            if len(fields) < 6:
                continue
            start = int(range_match.group(1), 16)
            end = int(range_match.group(2), 16)
            perms = fields[1]
            offset = int(fields[2], 16)
            device = fields[3]
            inode = int(fields[4])
            path = " ".join(fields[5:]) if len(fields) > 5 else ""
        elif (
            _HEX_RE.match(fields[0])
            and len(fields) >= 2
            and _HEX_RE.match(fields[1])
        ):
            # GDB: 0xSTART 0xEND 0xSIZE 0xOFFSET perms? [path]
            start = int(fields[0], 16)
            end = int(fields[1], 16)
            offset = (
                int(fields[3], 16)
                if len(fields) > 3 and _HEX_RE.match(fields[3])
                else 0
            )
            perms = ""
            path_fields = []
            for field in fields[4:]:
                if re.fullmatch(r"[rwsxp-]{4}", field):
                    perms = field
                else:
                    path_fields.append(field)
            device = ""
            inode = 0
            path = " ".join(path_fields)
        else:
            continue

        segments.append(
            Segment(
                start=start,
                end=end,
                perms=perms,
                offset=offset,
                device=device,
                inode=inode,
                path=path,
            )
        )
    return segments


def maps_fingerprint(text: str) -> str:
    """Stable fingerprint of the raw native mapping text."""

    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def owner_of(segments: List[Segment], address: int) -> Optional[Segment]:
    """Return the mapping that contains ``address`` or ``None``."""

    for segment in segments:
        if segment.start <= address < segment.end:
            return segment
    return None


def split_by_owners(
    segments: List[Segment], start: int, end: int
) -> List[Segment]:
    """Split a byte interval at mapping boundaries.

    Returned pseudo-segments preserve the owning mapping's metadata.  Addresses
    not covered by any mapping are returned with an empty ``perms`` marker so
    that unbacked holes stay distinguishable from real mappings.
    """

    pieces: List[Segment] = []
    cursor = start
    while cursor < end:
        owner = owner_of(segments, cursor)
        if owner is None:
            next_start = end
            for segment in segments:
                if segment.start > cursor:
                    next_start = min(next_start, segment.start)
            piece_end = min(next_start, end)
            pieces.append(
                Segment(
                    start=cursor,
                    end=piece_end,
                    perms="",
                    offset=0,
                    device="",
                    inode=0,
                    path="<unmapped>",
                )
            )
            cursor = piece_end
        else:
            piece_end = min(owner.end, end)
            pieces.append(
                Segment(
                    start=cursor,
                    end=piece_end,
                    perms=owner.perms,
                    offset=owner.offset + (cursor - owner.start),
                    device=owner.device,
                    inode=owner.inode,
                    path=owner.path,
                )
            )
            cursor = piece_end
    return pieces


def readable_holes(
    segments: List[Segment], start: int, end: int
) -> List[dict]:
    """Return sub-ranges that are missing or not readable in the maps."""

    holes: List[dict] = []
    for piece in split_by_owners(segments, start, end):
        if not piece.perms or "r" not in piece.perms:
            holes.append({"start": piece.start, "end": piece.end})
    return holes
