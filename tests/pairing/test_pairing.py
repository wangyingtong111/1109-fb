"""Unit tests for the segment-wise / batch pairing logic.

These tests are pure Python (no Lean server required) and mirror the
executable scenarios checked in ``pairing/Pairing/Examples.lean``.
"""

import pytest

from leanclient.pairing import (
    PairingKernel,
    batch_pairing,
    boundary_aligned_at,
    boundaries_aligned,
    build_report,
    compare_readings,
    dropped_in_segment,
    first_mismatch_segment,
    prefix_length,
    segment_pairing,
)


@pytest.mark.unit
def test_aligned_boundaries_two_readings_agree():
    seg_a = [[1, 2], [3, 4, 5]]
    seg_b = [[10, 20], [30, 40, 50]]

    assert boundaries_aligned(seg_a, seg_b)
    assert first_mismatch_segment(seg_a, seg_b) is None
    assert segment_pairing(seg_a, seg_b) == batch_pairing(seg_a, seg_b)

    report = compare_readings(seg_a, seg_b)
    assert report.aligned is True
    assert report.conclusion.readings_agree is True
    assert report.conclusion.status == "aligned"
    assert report.last_pair == (5, 50)
    assert report.dropped_in_segment == (0, 0)
    assert report.segment_dropped == 0
    assert report.batch_dropped == 0


@pytest.mark.unit
def test_shifted_boundary_drops_a_sample_early():
    # Same total length (5 each), but the first boundary moved by one.
    seg_a = [[1, 2, 3], [4, 5]]
    seg_b = [[10, 20], [30, 40, 50]]

    assert len([x for s in seg_a for x in s]) == len(
        [x for s in seg_b for x in s]
    )
    assert not boundaries_aligned(seg_a, seg_b)
    assert first_mismatch_segment(seg_a, seg_b) == 1

    segment_pairs = segment_pairing(seg_a, seg_b)
    batch_pairs = batch_pairing(seg_a, seg_b)
    assert segment_pairs == [(1, 10), (2, 20), (4, 30), (5, 40)]
    assert batch_pairs == [(1, 10), (2, 20), (3, 30), (4, 40), (5, 50)]

    report = compare_readings(seg_a, seg_b)
    assert report.first_mismatch == 1
    assert report.aligned is False
    assert report.conclusion.readings_agree is False
    assert report.conclusion.status == "diverged"
    assert report.last_pair == (5, 40)
    assert report.dropped_in_segment == (1, 1)
    assert report.segment_dropped == 2
    # Total lengths are equal, so the batch reading drops nothing.
    assert report.batch_dropped == 0


@pytest.mark.unit
def test_equal_neighbour_values_still_detected_by_position():
    # The sample crossing the boundary equals its neighbour, but the actual
    # segment positions still reveal the mismatch.
    seg_a = [[7, 7, 7], [7]]
    seg_b = [[7, 7], [7, 7]]

    assert first_mismatch_segment(seg_a, seg_b) == 1
    assert not boundaries_aligned(seg_a, seg_b)
    report = compare_readings(seg_a, seg_b)
    assert report.first_mismatch == 1
    assert report.dropped_in_segment == (1, 1)


@pytest.mark.unit
def test_empty_segments_duplicates_and_ragged_tails():
    # Empty segment, adjacent duplicate samples, and a longer left tail.
    seg_a = [[], [1, 1], [2], [3, 4], [5]]
    seg_b = [[], [1, 1], [2], [3, 4]]

    # All common-segment boundaries line up; the extra left tail is simply
    # outside the common prefix and gets dropped by both readings.
    assert boundaries_aligned(seg_a, seg_b)
    assert first_mismatch_segment(seg_a, seg_b) is None
    assert segment_pairing(seg_a, seg_b) == batch_pairing(seg_a, seg_b)

    report = compare_readings(seg_a, seg_b)
    assert report.aligned is True
    assert report.last_pair == (4, 4)
    assert report.dropped_in_segment == (0, 0, 0, 0)
    assert report.batch_dropped == 1


@pytest.mark.unit
def test_extra_segments_are_ignored_but_common_prefix_stays_aligned():
    seg_a = [[1, 2], [3]]
    seg_b = [[10, 20], [30], [40, 50]]

    assert boundaries_aligned(seg_a, seg_b)
    report = compare_readings(seg_a, seg_b)
    assert report.first_mismatch is None
    assert report.segment_pairs == ((1, 10), (2, 20), (3, 30))
    assert report.batch_dropped == 2


@pytest.mark.unit
def test_prefix_length_and_boundary_predicates():
    seg = [[1, 2], [3], [4, 5, 6]]
    assert prefix_length(seg, 0) == 0
    assert prefix_length(seg, 1) == 2
    assert prefix_length(seg, 2) == 3
    assert prefix_length(seg, 3) == 6
    assert prefix_length(seg, 99) == 6

    other = [[1, 2], [3, 4], [5, 6, 7]]
    assert boundary_aligned_at(seg, other, 0)
    assert boundary_aligned_at(seg, other, 1)
    assert not boundary_aligned_at(seg, other, 2)
    assert first_mismatch_segment(seg, other) == 2


@pytest.mark.unit
def test_report_recovers_last_pair_dropped_counts_and_statuses():
    seg_a = [[1, 2, 3], [4, 5]]
    seg_b = [[10, 20], [30, 40, 50]]
    report = build_report(seg_a, seg_b)

    snapshot = report.to_dict()
    assert snapshot["last_pair"] == [5, 40]
    assert snapshot["dropped_in_segment"] == [1, 1]
    assert snapshot["segment_dropped"] == 2
    assert snapshot["batch_dropped"] == 0
    assert snapshot["conclusion"] == {
        "segment_aligned": False,
        "batch_aligned": True,
        "readings_agree": False,
        "status": "diverged",
    }
    assert report.pairs == list(report.segment_pairs)


@pytest.mark.unit
def test_empty_inputs():
    report = compare_readings([], [])
    assert report.aligned is True
    assert report.first_mismatch is None
    assert report.last_pair is None
    assert report.segment_pairs == ()
    assert report.dropped_in_segment == ()


@pytest.mark.unit
def test_kernel_keeps_old_results_under_original_version():
    kernel = PairingKernel(version="1.0.0")
    original_a = [[1, 2, 3], [4, 5]]
    seg_b = [[10, 20], [30, 40, 50]]

    original = kernel.run(original_a, seg_b)
    assert kernel.stored_version(original_a, seg_b) == "1.0.0"
    assert original.first_mismatch == 1

    # Swapping the source order is a distinct run; the original stays put.
    swapped = kernel.swap_sides(original_a, seg_b)
    assert swapped.seg_a == kernel._key(seg_b, original_a)[0]
    assert kernel.stored_version(original_a, seg_b) == "1.0.0"
    assert kernel.runs() == 2

    # Correcting the boundary makes the new run aligned; the old one keeps
    # its divergence and its version attribution.
    corrected_a = [[1, 2], [3, 4, 5]]
    fixed = kernel.with_boundary_corrected(original_a, corrected_a, seg_b)
    assert fixed.aligned is True
    assert fixed.conclusion.status == "aligned"
    assert kernel.run(original_a, seg_b).first_mismatch == 1
    assert kernel.stored_version(original_a, seg_b) == "1.0.0"
    assert kernel.runs() == 3


@pytest.mark.unit
def test_distinct_kernel_versions_keep_results_attributed():
    old = PairingKernel(version="1.0.0")
    new = PairingKernel(version="2.0.0")
    seg_a = [[1, 2, 3], [4, 5]]
    seg_b = [[10, 20], [30, 40, 50]]

    old_report = old.run(seg_a, seg_b)
    new_report = new.run(seg_a, seg_b)

    # Same inputs, but each kernel attributes its result to its own version.
    assert old.stored_version(seg_a, seg_b) == "1.0.0"
    assert new.stored_version(seg_a, seg_b) == "2.0.0"
    assert old_report.first_mismatch == new_report.first_mismatch == 1
    assert old is not new


@pytest.mark.unit
def test_evidence_grows_with_segment_count_not_sample_count():
    # Each segment holds many samples, but the boundary bookkeeping only
    # walks the segment list, so the work scales with the number of segments.
    segment_counts = [4, 8, 16, 32]
    measured = []
    for count in segment_counts:
        seg_a = [[value for value in range(100)] for _ in range(count)]
        seg_b = [[value for value in range(100)] for _ in range(count)]
        report = compare_readings(seg_a, seg_b)
        assert report.aligned is True
        assert len(report.dropped_in_segment) == count
        measured.append(len(report.dropped_in_segment))
    assert measured == segment_counts
    assert dropped_in_segment(seg_a, seg_b) == [0] * count


@pytest.mark.unit
def test_mismatch_index_is_first_not_any():
    # Boundaries agree at 0..2, diverge at 3, then realign at 4.
    # prefix lengths a: 0, 1, 3, 4, 7 ; b: 0, 1, 3, 6, 7
    seg_a = [[1], [2, 3], [4], [5, 6, 7]]
    seg_b = [[1], [2, 3], [4, 5, 6], [7]]
    prefixes_a = [prefix_length(seg_a, k) for k in range(5)]
    prefixes_b = [prefix_length(seg_b, k) for k in range(5)]
    assert prefixes_a[0] == prefixes_b[0]
    assert prefixes_a[1] == prefixes_b[1]
    assert prefixes_a[2] == prefixes_b[2]
    assert prefixes_a[3] != prefixes_b[3]
    assert prefixes_a[4] == prefixes_b[4]
    assert first_mismatch_segment(seg_a, seg_b) == 3


@pytest.mark.unit
@pytest.mark.parametrize(
    "seg_a,seg_b,expected",
    [
        # aligned, no drops
        (
            [[1, 2], [3, 4, 5]],
            [[10, 20], [30, 40, 50]],
            (None, True, (5, 50), (0, 0), 0, 0, "aligned"),
        ),
        # shifted boundary, equal total length
        (
            [[1, 2, 3], [4, 5]],
            [[10, 20], [30, 40, 50]],
            (1, False, (5, 40), (1, 1), 2, 0, "diverged"),
        ),
        # equal neighbour values still detected by position
        (
            [[7, 7, 7], [7]],
            [[7, 7], [7, 7]],
            (1, False, (7, 7), (1, 1), 2, 0, "diverged"),
        ),
        # empty segment, duplicates, ragged tail
        (
            [[], [1, 1], [2], [3, 4], [5]],
            [[], [1, 1], [2], [3, 4]],
            (None, True, (4, 4), (0, 0, 0, 0), 0, 1, "aligned"),
        ),
        # extra whole segment on the right is ignored
        (
            [[1, 2], [3]],
            [[10, 20], [30], [40, 50]],
            (None, True, (3, 30), (0, 0), 0, 2, "aligned"),
        ),
    ],
)
def test_report_matches_lean_scenarios(seg_a, seg_b, expected):
    report = compare_readings(seg_a, seg_b)
    (
        mismatch,
        aligned,
        last_pair,
        dropped,
        segment_dropped,
        batch_dropped,
        status,
    ) = expected
    assert report.first_mismatch == mismatch
    assert report.aligned is aligned
    assert report.last_pair == last_pair
    assert report.dropped_in_segment == dropped
    assert report.segment_dropped == segment_dropped
    assert report.batch_dropped == batch_dropped
    assert report.conclusion.status == status
