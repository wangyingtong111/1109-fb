"""Unit tests for the two-plan common-boundary scheduler.

These tests are deliberately self-contained (no Lean server) so the scheduling
guarantees stay fast and deterministic.
"""

import time

import pytest

from leanclient.scheduler import (
    BoundaryVerdict,
    CommonBoundaryResult,
    DevicePlan,
    TwoPlanScheduler,
    common_period,
    earliest_common_boundary,
)


@pytest.mark.unit
def test_common_period_is_lcm_for_normal_periods():
    assert common_period(4, 6) == 12
    assert common_period(6, 4) == 12
    assert common_period(12, 18) == 36
    assert common_period(7, 13) == 91


@pytest.mark.unit
def test_common_period_rejects_non_positive_periods():
    with pytest.raises(ValueError):
        common_period(0, 5)
    with pytest.raises(ValueError):
        common_period(5, 0)
    with pytest.raises(ValueError):
        common_period(-1, 5)


@pytest.mark.unit
def test_single_step_period_absorbs_any_positive_period():
    # A single-step plan accepts every point, so the shared period is the
    # other plan's period.
    assert common_period(1, 7) == 7
    assert common_period(9, 1) == 9
    assert common_period(1, 1) == 1


@pytest.mark.unit
def test_earliest_common_boundary_basic_and_from_origin():
    assert earliest_common_boundary(4, 6) == 12
    # From a later origin, the next LCM multiple is returned (closed form).
    assert earliest_common_boundary(4, 6, origin=12) == 12
    assert earliest_common_boundary(4, 6, origin=13) == 24
    assert earliest_common_boundary(4, 6, origin=24) == 24
    assert earliest_common_boundary(4, 6, origin=25) == 36


@pytest.mark.unit
def test_no_earlier_positive_common_boundary_than_lcm():
    left = DevicePlan("A", 4)
    right = DevicePlan("B", 6)
    scheduler = TwoPlanScheduler(left, right)
    guarantee = scheduler.common_boundary()
    assert guarantee.exists
    assert guarantee.common_period == 12
    assert guarantee.boundary == 12
    # Every strictly smaller positive time point is rejected by at least one plan.
    for point in range(1, guarantee.boundary):
        verdict = scheduler.evaluate_claim(point)
        assert not verdict.both_accept


@pytest.mark.unit
def test_zero_period_plan_only_accepts_its_origin():
    stationary = DevicePlan("S", 0, origin=0)
    assert stationary.accepts(0)
    assert not stationary.accepts(1)
    assert not stationary.accepts(12)

    moved = DevicePlan("S0", 0, origin=5)
    assert moved.accepts(5)
    assert not moved.accepts(0)
    assert not moved.accepts(6)


@pytest.mark.unit
def test_zero_period_has_no_positive_common_boundary():
    scheduler = TwoPlanScheduler(DevicePlan("A", 0), DevicePlan("B", 6))
    can_start, guarantee = scheduler.can_start()
    assert can_start is False
    assert isinstance(guarantee, CommonBoundaryResult)
    assert guarantee.exists is False
    assert guarantee.common_period is None
    assert guarantee.boundary is None

    both_zero = TwoPlanScheduler(DevicePlan("A", 0), DevicePlan("B", 0))
    assert both_zero.can_start()[0] is False


@pytest.mark.unit
def test_zero_and_single_step_can_show_same_value_but_differ_in_guarantee():
    # At boundary 0 both accept, even though one is stationary and one steps.
    zero_scheduler = TwoPlanScheduler(DevicePlan("Z", 0), DevicePlan("B", 1))
    step_scheduler = TwoPlanScheduler(DevicePlan("A", 1), DevicePlan("B", 1))

    zero_verdict = zero_scheduler.evaluate_claim(0)
    step_verdict = step_scheduler.evaluate_claim(0)
    assert zero_verdict.both_accept == step_verdict.both_accept is True

    # The guarantees differ: a zero period can never start at a positive
    # boundary, while two single-step plans can start immediately.
    assert zero_scheduler.can_start()[0] is False
    assert step_scheduler.can_start()[0] is True
    assert step_scheduler.common_boundary().boundary == 1


@pytest.mark.unit
def test_single_step_scheduler_starts_at_one():
    scheduler = TwoPlanScheduler(DevicePlan("A", 1), DevicePlan("B", 7))
    guarantee = scheduler.common_boundary()
    assert guarantee.exists
    assert guarantee.common_period == 7
    assert guarantee.boundary == 7
    verdict = scheduler.evaluate_claim(7)
    assert verdict.both_accept
    assert verdict.accepted_by() == ("A", "B")


@pytest.mark.unit
def test_claim_evaluates_each_plan_independently():
    scheduler = TwoPlanScheduler(DevicePlan("A", 4), DevicePlan("B", 6))
    verdict = scheduler.evaluate_claim(8)
    assert isinstance(verdict, BoundaryVerdict)
    # 8 is on A's grid but off B's grid.
    assert verdict.left.accepts is True
    assert verdict.right.accepts is False
    assert verdict.both_accept is False
    assert verdict.accepted_by() == ("A",)

    other = scheduler.evaluate_claim(18)
    assert other.left.accepts is False
    assert other.right.accepts is True
    assert other.accepted_by() == ("B",)


@pytest.mark.unit
def test_origin_respected_when_deciding_applicability():
    scheduler = TwoPlanScheduler(
        DevicePlan("A", 4, origin=8), DevicePlan("B", 6, origin=0)
    )
    # 4 is on the raw grid of A but precedes A's origin, so A rejects it.
    verdict = scheduler.evaluate_claim(4)
    assert verdict.left.accepts is False
    assert verdict.right.accepts is False

    guarantee = scheduler.common_boundary()
    # The common boundary must be reachable from the later origin (8).
    assert guarantee.boundary == 12
    assert scheduler.evaluate_claim(12).both_accept


@pytest.mark.unit
def test_claims_are_memoised_but_keyed_by_full_configuration():
    scheduler = TwoPlanScheduler(DevicePlan("A", 4), DevicePlan("B", 6))
    first = scheduler.evaluate_claim(12)
    second = scheduler.evaluate_claim(12)
    assert first is second
    assert scheduler.evidence_size() == 1

    # Different settings that happen to reach the same numeric boundary do not
    # reuse the prior verdict: the approved inputs and conditions differ.
    scheduler.replace_plan("left", DevicePlan("A", 2))
    new_verdict = scheduler.evaluate_claim(12)
    assert new_verdict is not first
    assert new_verdict.both_accept
    assert scheduler.evidence_size() == 2


@pytest.mark.unit
def test_editing_one_plan_keeps_prior_confirmed_results():
    scheduler = TwoPlanScheduler(DevicePlan("A", 4), DevicePlan("B", 6))
    old_guarantee = scheduler.common_boundary()
    old_verdict = scheduler.evaluate_claim(12)

    scheduler.replace_plan("right", DevicePlan("B", 5))

    # The previously confirmed result remains readable under its own conditions.
    recorded = scheduler.recorded_results()
    assert old_guarantee in recorded
    assert old_verdict in recorded

    # The untouched side's prior applicability is still available unchanged.
    assert old_verdict.left.plan.period == 4
    assert old_verdict.left.accepts is True

    # New queries are evaluated against the current configuration.
    new_guarantee = scheduler.common_boundary()
    assert new_guarantee.common_period == 20
    assert new_guarantee is not old_guarantee


@pytest.mark.unit
def test_later_diagnostic_does_not_overwrite_other_current_result():
    scheduler = TwoPlanScheduler(DevicePlan("A", 4), DevicePlan("B", 6))
    verdict_twelve = scheduler.evaluate_claim(12)
    verdict_eight = scheduler.evaluate_claim(8)
    # A later claim cannot replace an earlier one.
    assert scheduler.evaluate_claim(12) is verdict_twelve
    assert scheduler.evaluate_claim(8) is verdict_eight
    assert verdict_twelve.both_accept
    assert verdict_eight.both_accept is False


@pytest.mark.unit
def test_large_legal_periods_stay_compact_in_closed_form():
    big_left = 10**18 + 3
    big_right = 10**18 + 7
    scheduler = TwoPlanScheduler(
        DevicePlan("A", big_left), DevicePlan("B", big_right)
    )
    guarantee = scheduler.common_boundary()
    assert guarantee.exists
    assert guarantee.common_period == common_period(big_left, big_right)
    # The record is a single integer formula, not an expansion over time points.
    assert scheduler.evidence_size() == 1
    # The shared period is consistent with both grids.
    assert guarantee.common_period % big_left == 0
    assert guarantee.common_period % big_right == 0


@pytest.mark.unit
def test_invalid_periods_and_boundaries_are_rejected():
    with pytest.raises(ValueError):
        DevicePlan("A", -1)
    with pytest.raises(ValueError):
        DevicePlan("A", 4, origin=-2)
    scheduler = TwoPlanScheduler(DevicePlan("A", 4), DevicePlan("B", 6))
    with pytest.raises(ValueError):
        scheduler.evaluate_claim(-1)
    with pytest.raises(ValueError):
        scheduler.replace_plan("middle", DevicePlan("X", 3))


@pytest.mark.unit
def test_two_hundred_short_inputs_are_fast_and_evidence_is_small():
    scheduler = TwoPlanScheduler(DevicePlan("A", 4), DevicePlan("B", 6))
    start = time.perf_counter()
    for point in range(200):
        scheduler.evaluate_claim(point)
    scheduler.common_boundary()
    elapsed = time.perf_counter() - start
    assert elapsed < 15.0

    # Persist every record and confirm the evidence stays well under 12 MiB.
    import orjson

    payload = orjson.dumps(
        [
            {
                "boundary": item.boundary,
                "left": item.left.accepts,
                "right": item.right.accepts,
            }
            for item in scheduler.history()
            if isinstance(item, BoundaryVerdict)
        ]
    )
    assert len(payload) < 12 * 1024 * 1024
    assert len(payload) < 100_000  # 200 tiny records, not an expanded grid
    assert scheduler.evidence_size() == 201
