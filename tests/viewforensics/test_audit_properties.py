"""Property tests for audit speed, replay holes and mapping generations."""

from pygdbmi.viewforensics import (
    EvidenceBundle,
    InMemorySource,
    Verdict,
    ViewSpec,
    capture_to_bundle,
    compare_observations,
)
from pygdbmi.viewforensics.analyze import chunk_intervals


def test_repeated_stops_keep_bounded_reads_and_record_timing(tmp_path):
    maps_text = (
        "000000010000-000000020000 rw-p 00000000 fd:00 1 /run/app\n"
        "000000020000-000000030000 rw-p 00000000 fd:00 1 /run/app\n"
    )
    source = InMemorySource(
        maps_text,
        {
            **{
                address: b"a" * 0x1000
                for address, _ in chunk_intervals(0x10000, 0x4000, 4096)
            },
            **{
                address: b"b" * 0x1000
                for address, _ in chunk_intervals(0x20000, 0x4000, 4096)
            },
        },
    )
    chunk_size = 4096
    expected_reads_per_round = (
        len(chunk_intervals(0x10000, 0x4000, chunk_size))
        + len(chunk_intervals(0x20000, 0x4000, chunk_size))
    )

    bundle = EvidenceBundle(str(tmp_path))
    for round_index in range(5):
        capture_to_bundle(
            bundle,
            source,
            "stop-%d" % round_index,
            [
                ViewSpec("view_a", 0x10000, 0x4000),
                ViewSpec("view_b", 0x20000, 0x4000),
            ],
            chunk_size=chunk_size,
        )

    observations = bundle.list_observations()
    assert observations == ["stop-%d" % index for index in range(5)]
    for observation_id in observations:
        manifest = bundle.load_manifest(observation_id)
        assert manifest["metrics"]["read_count"] == expected_reads_per_round
        assert manifest["metrics"]["bytes_read"] == 0x8000
        assert "duration_us" in manifest["metrics"]
        bundle.replay(observation_id)


def test_partial_overlap_with_a_hole_is_replayable(tmp_path):
    maps_text = (
        "000000010000-000000015000 rw-p 00000000 fd:00 1 /run/app\n"
        "000000015000-000000018000 ---p 00000000 00:00 0\n"
        "000000018000-000000020000 rw-p 00000000 fd:00 1 /run/app\n"
    )
    chunks = {}
    for view in (
        ViewSpec("view_a", 0x10000, 0xC000),
        ViewSpec("view_b", 0x14000, 0x8000),
    ):
        for address, size in chunk_intervals(view.start, view.size, 4096):
            # The 0x15000-0x18000 hole is intentionally not backed.
            if address >= 0x15000 and address < 0x18000:
                continue
            chunks[(address, size)] = b"r" * size
    source = InMemorySource(maps_text, chunks)

    bundle = EvidenceBundle(str(tmp_path))
    capture_to_bundle(
        bundle,
        source,
        "hole-round",
        [
            ViewSpec("view_a", 0x10000, 0xC000),
            ViewSpec("view_b", 0x14000, 0x8000),
        ],
        chunk_size=4096,
    )
    result = bundle.replay("hole-round")
    report = result["report"]
    assert report["verdict"] == Verdict.PARTIAL_OVERLAP.value
    assert report["evidence_complete"] is False
    assert report["inaccessible_ranges"] == [
        {"start": "0x15000", "end": "0x18000"}
    ]


def test_address_reuse_across_mapping_generations_is_flagged(tmp_path):
    first_maps = (
        "000000010000-000000014000 rw-p 00000000 fd:00 1 /run/old\n"
        "000000020000-000000024000 rw-p 00000000 fd:00 1 /run/old\n"
    )
    second_maps = (
        "000000010000-000000014000 rw-p 00000000 fd:00 9 /run/new\n"
        "000000020000-000000024000 rw-p 00000000 fd:00 9 /run/new\n"
    )
    views = [
        ViewSpec("view_a", 0x10000, 0x1000),
        ViewSpec("view_b", 0x20000, 0x1000),
    ]
    bundle = EvidenceBundle(str(tmp_path / "generations"))
    capture_to_bundle(
        bundle,
        InMemorySource(
            first_maps,
            {0x10000: b"a" * 0x1000, 0x20000: b"b" * 0x1000},
        ),
        "gen-1",
        views,
        chunk_size=4096,
    )
    capture_to_bundle(
        bundle,
        InMemorySource(
            second_maps,
            {0x10000: b"c" * 0x1000, 0x20000: b"d" * 0x1000},
        ),
        "gen-2",
        views,
        chunk_size=4096,
    )
    bundle.verify_chain()
    comparison = compare_observations(bundle, "gen-1", "gen-2")
    assert comparison["relation"] == (
        "distinct_observations_new_mapping_generation"
    )
    assert comparison["mapping_generation_changed"] is True
    assert all(change["address_reuse"] for change in comparison["view_changes"])
