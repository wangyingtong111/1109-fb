"""Pytest coverage for the calibration semantics and Lean re-checks."""

from __future__ import annotations

import pytest

from harness.kernel import (
    Application,
    Slot,
    Status,
    bench_apply,
    build_evidence,
    classify,
    touched_targets,
    validated_apply,
)


def test_five_statuses_are_distinct():
    src = [10, 20, 30]
    dst = [1, 2, 3, 4]
    cases = {
        Status.TARGET_COLLISION: (Slot(0, 0), Slot(1, 0)),
        Status.SOURCE_OUT_OF_BOUNDS: (Slot(9, 0),),
        Status.TARGET_OUT_OF_BOUNDS: (Slot(0, 9),),
        Status.VALID: (Slot(0, 2), Slot(1, 3)),
    }
    results = {classify(app, len(src), len(dst)) for app in cases.values()}
    assert results == set(cases)


def test_fan_out_same_source_is_valid():
    app: Application = (Slot(0, 0), Slot(0, 1))
    assert classify(app, 2, 3) is Status.VALID


def test_collision_is_atomic_and_unconfirmed():
    src = [0, 0]
    dst = [5, 2]
    app: Application = (Slot(0, 0), Slot(0, 0))
    table, ok = validated_apply(app, src, dst)
    assert ok is False
    assert table == dst


def test_overflow_keeps_table_and_reports_no_modification():
    src = [9, 4]
    dst = [5, 2, 8]
    app: Application = (Slot(0, 0), Slot(1, 3))
    table, ok = validated_apply(app, src, dst)
    assert ok is False
    assert table == dst


def test_bench_differs_from_kernel_on_traps():
    src = [9, 4]
    dst = [5, 2, 8]
    app: Application = (Slot(0, 0), Slot(1, 3))
    bench_table, _ = bench_apply(app, src, dst)
    kernel_table, kernel_ok = validated_apply(app, src, dst)
    assert bench_table != kernel_table
    assert bench_table[0] == 9  # first write landed
    assert kernel_ok is False


def test_valid_application_installs_exact_reads_and_keeps_untouched():
    src = [10, 20, 30]
    dst = [1, 2, 3, 4]
    app: Application = (Slot(0, 2), Slot(1, 3))
    table, ok = validated_apply(app, src, dst)
    assert ok is True
    assert table == [1, 2, 10, 20]


def test_evidence_only_mentions_touched_targets():
    src = list(range(8))
    dst = list(range(100, 164))
    app: Application = (Slot(0, 10), Slot(1, 11))
    evidence = build_evidence(app, src, dst)
    assert set(evidence) == {10, 11}
    assert touched_targets(app, len(dst)) == [10, 11]


def test_evidence_size_independent_of_untouched_slots():
    app: Application = (Slot(0, 0), Slot(1, 1))
    small = build_evidence(app, list(range(4)), list(range(4)))
    large = build_evidence(app, list(range(4)), list(range(4000)))
    assert len(small) == len(large) == 2


@pytest.mark.integration
def test_lean_kernel_rechecks_statuses():
    from harness.config import make_config
    from harness.lean_verify import LeanChecker

    checker = LeanChecker(make_config())
    assert checker.check_status((Slot(0, 0), Slot(0, 0)), [0, 0], [5, 2],
                                Status.TARGET_COLLISION)
    assert checker.check_status((Slot(0, 9),), [0], [5],
                                Status.TARGET_OUT_OF_BOUNDS)
