"""Tests for the overlap verdict engine."""

from pygdbmi.viewforensics import Verdict, ViewSpec, analyze_round, collect_round
from pygdbmi.viewforensics.analyze import chunk_intervals, merge_ranges


def _chunks_for(start, size, chunk_size, pattern):
    chunks = {}
    for address, length in chunk_intervals(start, size, chunk_size):
        chunks[(address, length)] = bytes(
            pattern[(index + address) % len(pattern)]
            for index in range(length)
        )
    return chunks


def test_identical_range_even_after_names_or_content_match(builder):
    maps_text = builder.make_maps(
        [(0x1000, 0x5000, "rw-p", "/run/app")]
    )
    chunks = {}
    chunks.update(_chunks_for(0x2000, 0x1000, 4096, b"same-bytes"))
    source = builder.make_source(maps_text, chunks)

    left = ViewSpec("view_a", 0x2000, 0x1000)
    right = ViewSpec("view_b", 0x2000, 0x1000)
    round_data = collect_round(source, "obs-1", [left, right], chunk_size=4096)
    report = analyze_round(round_data)

    assert report.verdict == Verdict.IDENTICAL_RANGE
    assert report.evidence_complete is True
    assert report.overlaps[0].start == 0x2000
    assert report.overlaps[0].end == 0x3000
    assert report.overlaps[0].owner.path == "/run/app"


def test_disjoint_equal_content_is_a_copy_not_a_share(builder):
    maps_text = builder.make_maps(
        [
            (0x10000, 0x14000, "rw-p", "/run/app"),
            (0x20000, 0x24000, "rw-p", "/run/app"),
        ]
    )
    payload = bytes(range(256)) * 16
    chunks = {
        (0x10000, 0x1000): payload,
        (0x20000, 0x1000): payload,
    }
    source = builder.make_source(maps_text, chunks)

    left = ViewSpec("view_a", 0x10000, 0x1000)
    right = ViewSpec("view_b", 0x20000, 0x1000)
    report = analyze_round(
        collect_round(source, "obs-2", [left, right], chunk_size=4096)
    )

    assert report.verdict == Verdict.DISJOINT_COPY
    assert report.overlaps == []
    assert report.content_equal is True
    assert report.evidence_complete is True


def test_partial_overlap_names_the_exact_shared_interval(builder):
    maps_text = builder.make_maps(
        [(0x10000, 0x30000, "rw-p", "/run/app")]
    )
    chunks = {}
    chunks.update(_chunks_for(0x10000, 0x8000, 4096, b"abcd"))
    chunks.update(_chunks_for(0x14000, 0x8000, 4096, b"wxyz"))
    source = builder.make_source(maps_text, chunks)

    left = ViewSpec("view_a", 0x10000, 0x8000)
    right = ViewSpec("view_b", 0x14000, 0x8000)
    report = analyze_round(
        collect_round(source, "obs-3", [left, right], chunk_size=4096)
    )

    assert report.verdict == Verdict.PARTIAL_OVERLAP
    assert len(report.overlaps) == 1
    overlap = report.overlaps[0]
    assert overlap.start == 0x14000
    assert overlap.end == 0x18000
    assert overlap.size == 0x4000
    assert report.verified_intervals == [{"start": 0x14000, "end": 0x18000}]


def test_single_sampled_view_is_incomplete_not_shared(builder):
    from pygdbmi.viewforensics import MissingView

    maps_text = builder.make_maps([(0x1000, 0x5000, "rw-p", "/run/app")])
    source = builder.make_source(
        maps_text, _chunks_for(0x2000, 0x1000, 4096, b"abcd")
    )

    report = analyze_round(
        collect_round(
            source,
            "obs-4",
            [ViewSpec("view_a", 0x2000, 0x1000), MissingView("view_b")],
            chunk_size=4096,
        )
    )

    assert report.verdict == Verdict.INCOMPLETE
    assert report.missing_views == ["view_b"]
    assert report.evidence_complete is False
    assert report.overlaps == []


def test_unreadable_part_keeps_verified_sub_interval_distinct(builder):
    maps_text = builder.make_maps(
        [
            (0x10000, 0x15000, "rw-p", "/run/app"),
            (0x15000, 0x18000, "---p", "/run/app"),
            (0x18000, 0x20000, "rw-p", "/run/app"),
        ]
    )
    chunks = {}
    chunks.update(_chunks_for(0x10000, 0x5000, 4096, b"abcd"))
    chunks.update(_chunks_for(0x18000, 0x4000, 4096, b"abcd"))
    source = builder.make_source(maps_text, chunks)

    left = ViewSpec("view_a", 0x10000, 0xC000)
    right = ViewSpec("view_b", 0x14000, 0x8000)
    round_data = collect_round(source, "obs-5", [left, right], chunk_size=4096)
    report = analyze_round(round_data)

    assert report.verdict == Verdict.PARTIAL_OVERLAP
    assert report.evidence_complete is False
    assert report.inaccessible_ranges == [{"start": 0x15000, "end": 0x18000}]
    assert report.verified_intervals == [
        {"start": 0x14000, "end": 0x15000},
        {"start": 0x18000, "end": 0x1C000},
    ]
    assert report.overlaps[0].owner.perms == "rw-p"


def test_chunking_is_bounded_and_ranges_merge():
    intervals = chunk_intervals(0x1000, 100000, 4096)
    assert all(length <= 4096 for _address, length in intervals)
    assert sum(length for _address, length in intervals) == 100000

    merged = merge_ranges(
        [
            {"start": 10, "end": 20},
            {"start": 19, "end": 30},
            {"start": 40, "end": 50},
        ]
    )
    assert merged == [{"start": 10, "end": 30}, {"start": 40, "end": 50}]


def test_view_name_alone_never_drives_the_verdict(builder):
    # Same name, disjoint addresses: still a copy. Same bytes, disjoint
    # addresses: still a copy. Only addresses and mappings decide overlap.
    maps_text = builder.make_maps(
        [
            (0x10000, 0x12000, "rw-p", "/run/app"),
            (0x40000, 0x42000, "rw-p", "/run/app"),
        ]
    )
    payload = b"x" * 0x2000
    source = builder.make_source(
        maps_text,
        {(0x10000, 0x2000): payload, (0x40000, 0x2000): payload},
    )
    report = analyze_round(
        collect_round(
            source,
            "obs-6",
            [
                ViewSpec("same-name", 0x10000, 0x2000),
                ViewSpec("same-name", 0x40000, 0x2000),
            ],
            chunk_size=8192,
        )
    )
    assert report.verdict == Verdict.DISJOINT_COPY
    assert report.content_equal is True
