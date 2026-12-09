"""Tests for native mapping-table parsing and ownership queries."""

import pytest

from pygdbmi.viewforensics import parse_maps
from pygdbmi.viewforensics.maps import (
    maps_fingerprint,
    owner_of,
    readable_holes,
    split_by_owners,
)


PROCFS_MAPS = (
    "7f1000-7f5000 rw-p 00000000 fd:01 100 /run/app\n"
    "7f5000-7f6000 r--p 00004000 fd:01 100 /run/app\n"
    "7f6000-7f8000 ---p 00000000 00:00 0\n"
)

GDB_MAPS = (
    "\n"
    "Mapped address spaces:\n\n"
    "  Start Addr    End Addr      Size       Offset   Perm  objfile\n"
    "          0x7f1000   0x7f5000  0x4000 0x00000000 rw-p /run/app\n"
    "          0x7f5000   0x7f6000  0x1000 0x00004000 r--p /run/app\n"
)


@pytest.mark.parametrize("text", [PROCFS_MAPS, GDB_MAPS])
def test_parser_handles_both_native_formats(text):
    segments = parse_maps(text)
    assert len(segments) == 2
    first = segments[0]
    assert first.start == 0x7F1000
    assert first.end == 0x7F5000
    assert first.perms == "rw-p"
    assert first.path == "/run/app"
    assert segments[1].offset == 0x4000


def test_parser_ignores_banners_and_blank_lines():
    segments = parse_maps("header line\n\n" + GDB_MAPS)
    assert {segment.start for segment in segments} == {0x7F1000, 0x7F5000}


def test_fingerprint_is_stable_and_text_sensitive():
    assert maps_fingerprint(PROCFS_MAPS) == maps_fingerprint(PROCFS_MAPS)
    assert maps_fingerprint(PROCFS_MAPS) != maps_fingerprint(PROCFS_MAPS + " ")


def test_owner_and_hole_detection():
    segments = parse_maps(PROCFS_MAPS)
    owner = owner_of(segments, 0x7F5100)
    assert owner is not None
    assert owner.perms == "r--p"
    assert owner_of(segments, 0x7F9000) is None

    pieces = split_by_owners(segments, 0x7F4000, 0x7F7000)
    assert [piece.start for piece in pieces] == [0x7F4000, 0x7F5000, 0x7F6000]

    holes = readable_holes(segments, 0x7F4000, 0x7F7000)
    assert holes == [{"start": 0x7F6000, "end": 0x7F7000}]


def test_unmapped_gap_is_marked_distinctly():
    segments = parse_maps(
        "1000-2000 rw-p 00000000 fd:00 1 /run/a\n"
        "4000-5000 rw-p 00000000 fd:00 2 /run/b\n"
    )
    pieces = split_by_owners(segments, 0x1000, 0x5000)
    gap = next(piece for piece in pieces if piece.path == "<unmapped>")
    assert gap.start == 0x2000
    assert gap.end == 0x4000
    assert gap.perms == ""
