"""Tests for bounded bundles, replay and the observation hash chain."""

import os

import pytest

from pygdbmi.viewforensics import (
    EvidenceBundle,
    MissingView,
    ReplayError,
    Verdict,
    ViewSpec,
    capture_to_bundle,
    compare_observations,
)


def _maps():
    return (
        "000000010000-000000014000 rw-p 00000000 fd:00 1 /run/app\n"
        "000000020000-000000024000 rw-p 00000000 fd:00 1 /run/app\n"
    )


def _bundle_with_two_rounds(tmp_path):
    from pygdbmi.viewforensics import InMemorySource

    bundle = EvidenceBundle(str(tmp_path))
    payload = b"abcdefgh" * 512
    first_source = InMemorySource(
        _maps(),
        {0x10000: payload, 0x20000: payload},
    )
    capture_to_bundle(
        bundle,
        first_source,
        "round-1",
        [ViewSpec("view_a", 0x10000, 0x1000), ViewSpec("view_b", 0x20000, 0x1000)],
        chunk_size=4096,
    )

    second_source = InMemorySource(
        _maps(),
        {0x10000: b"z" * 0x1000, 0x20000: b"z" * 0x1000},
    )
    capture_to_bundle(
        bundle,
        second_source,
        "round-2",
        [ViewSpec("view_a", 0x10000, 0x1000), ViewSpec("view_b", 0x20000, 0x1000)],
        chunk_size=4096,
    )
    return bundle


def test_replay_reproduces_the_report_verbatim(tmp_path):
    bundle = _bundle_with_two_rounds(tmp_path)
    result = bundle.replay("round-1")
    assert result["replay_verified"] is True
    assert result["report"]["verdict"] == Verdict.DISJOINT_COPY.value
    assert result["report"]["content_equal"] is True


def test_hash_chain_distinguishes_observations_at_reused_addresses(tmp_path):
    bundle = _bundle_with_two_rounds(tmp_path)
    bundle.verify_chain()
    comparison = compare_observations(bundle, "round-1", "round-2")
    assert comparison["relation"].startswith("distinct_observations")
    change = next(
        item for item in comparison["view_changes"] if item["name"] == "view_a"
    )
    assert change["address_reuse"] is True
    assert "distinct observation" in change["detail"]


def test_same_observation_comparison_is_labeled(tmp_path):
    bundle = _bundle_with_two_rounds(tmp_path)
    comparison = compare_observations(bundle, "round-1", "round-1")
    assert comparison["relation"] == "same_observation"


def test_tampering_breaks_replay(tmp_path):
    bundle = _bundle_with_two_rounds(tmp_path)
    manifest_path = os.path.join(
        bundle.root, "observations", "round-1", "maps.txt"
    )
    with open(manifest_path, "a", encoding="utf-8") as handle:
        handle.write("0000000f0000-0000000f1000 rw-p 00000000 fd:00 9 /evil\n")
    with pytest.raises(ReplayError):
        bundle.replay("round-1")


def test_sample_size_does_not_grow_with_address_space(tmp_path):
    from pygdbmi.viewforensics import InMemorySource

    # A small mapping table that spans an enormous address range: only two
    # small views are ever read, so bundle size must stay bounded by the views.
    sparse_maps = (
        "0000000100000000-0000000100001000 rw-p 00000000 fd:00 1 /run/app\n"
        "0000007f00001000-0000007f00002000 rw-p 00000000 fd:00 1 /run/app\n"
    )
    source = InMemorySource(
        sparse_maps,
        {0x100000000: b"q" * 0x1000, 0x7F00001000: b"q" * 0x1000},
    )
    bundle = EvidenceBundle(str(tmp_path / "sparse"))
    capture_to_bundle(
        bundle,
        source,
        "sparse-round",
        [
            ViewSpec("view_a", 0x100000000, 0x1000),
            ViewSpec("view_b", 0x7F00001000, 0x1000),
        ],
        chunk_size=4096,
    )

    round_dir = os.path.join(bundle.observations_dir, "sparse-round")
    total = sum(
        os.path.getsize(os.path.join(round_dir, name))
        for name in os.listdir(round_dir)
    )
    # Two 4 KiB views plus compact metadata: comfortably under 32 KiB regardless
    # of the span covered by the mapping table.
    assert total < 32 * 1024
    assert source.read_count == 2


def test_incomplete_round_replays_without_claiming_overlap(tmp_path):
    from pygdbmi.viewforensics import InMemorySource

    bundle = EvidenceBundle(str(tmp_path / "incomplete"))
    source = InMemorySource(
        _maps(),
        {0x10000: b"a" * 0x1000},
    )
    capture_to_bundle(
        bundle,
        source,
        "only-one-head",
        [ViewSpec("view_a", 0x10000, 0x1000), MissingView("view_b")],
        chunk_size=4096,
    )
    result = bundle.replay("only-one-head")
    assert result["report"]["verdict"] == Verdict.INCOMPLETE.value
    assert result["report"]["missing_views"] == ["view_b"]
    assert result["report"]["evidence_complete"] is False
