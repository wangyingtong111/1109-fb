"""Replay must never reach beyond the bounded evidence that was captured."""

import pytest

from pygdbmi.viewforensics import (
    InMemorySource,
    ReplayError,
    ReplaySource,
    ViewSpec,
    collect_round,
)
from pygdbmi.viewforensics.sources import MemoryReadError


def test_replay_source_rejects_uncaptured_and_unreadable_reads():
    maps_text = "00001000-00002000 rw-p 00000000 fd:00 1 /run/app\n"
    source = InMemorySource(maps_text, {(0x1000, 0x100): b"x" * 0x100})
    round_data = collect_round(
        source,
        "scoped",
        [
            ViewSpec("view_a", 0x1000, 0x100),
            ViewSpec("view_b", 0x2000, 0x100),
        ],
        chunk_size=256,
    )
    replay = ReplaySource(round_data.maps_text, round_data.read_records)

    # An address never part of the sample cannot be reached during replay.
    with pytest.raises(ReplayError):
        replay.read_memory(0x9000, 16)

    unreadable = [
        record
        for record in round_data.read_records
        if record.address == 0x2000
    ]
    assert unreadable
    with pytest.raises(MemoryReadError):
        replay.read_memory(0x2000, 0x100)

    # Even a successfully captured read is served via recorded evidence, never
    # by re-materializing bytes during replay.
    with pytest.raises(ReplayError):
        replay.read_memory(0x1000, 0x100)
