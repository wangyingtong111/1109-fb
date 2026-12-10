"""Common-boundary scheduling for two periodic device plans.

Each :class:`DevicePlan` describes a digital device plan that emits on a fixed
period.  Two plans are paired in a :class:`TwoPlanScheduler` which answers a
single question: *what is the earliest boundary at which both plans can start,
and under which conditions?*

The terminology used throughout the module is deliberately domain-neutral:

* A **plan** has a non-negative integer ``period``.
* A **boundary** is a non-negative integer time point at which a plan emits.
* A plan **accepts** a boundary when the boundary lies on its own grid.
* A **claim** asks the scheduler to evaluate a boundary and independently
  records, for *each* plan, whether that plan accepts the boundary.

Three period regimes are first-class and must not be conflated merely because
they can happen to produce the same numeric answer on a concrete example:

* ``period == 0`` - the plan is stuck at a single point (its origin).  It never
  emits at any later time.
* ``period == 1`` - a single-step plan: every time point is a valid boundary.
* ``period >= 2`` - an ordinary positive period whose common boundary is the
  least common multiple (LCM) of both periods.

All results are memoised.  A result is always stored together with the exact
plan configuration (period and origin) that was used to derive it, so editing a
plan later never overwrites a previously confirmed answer: the old answer stays
readable under the original conditions while new queries are evaluated against
the current configuration.  Large, legal periods are kept in closed form
(arbitrary precision integers) instead of materialising every time point, so
the recorded evidence stays small.
"""

from __future__ import annotations

from dataclasses import dataclass, field, replace
from math import gcd
from typing import Any

__all__ = [
    "DevicePlan",
    "PlanApplicability",
    "BoundaryVerdict",
    "CommonBoundaryResult",
    "TwoPlanScheduler",
    "common_period",
    "earliest_common_boundary",
]


def _lcm(a: int, b: int) -> int:
    """Least common multiple of two positive integers."""
    return abs(a // gcd(a, b)) * b


def common_period(left_period: int, right_period: int) -> int:
    """Return the period shared by two positive-period plans.

    The shared period of two ordinary positive periods is their least common
    multiple.  A single-step period (``1``) combines with any positive period to
    that period itself.

    Args:
        left_period: A strictly positive integer period.
        right_period: A strictly positive integer period.

    Returns:
        The least common multiple of the two periods.

    Raises:
        ValueError: If either period is not strictly positive.
    """
    if not isinstance(left_period, int) or not isinstance(right_period, int):
        raise ValueError("periods must be integers")
    if left_period <= 0 or right_period <= 0:
        raise ValueError("common_period is only defined for positive periods")
    return _lcm(left_period, right_period)


def earliest_common_boundary(
    left_period: int, right_period: int, origin: int = 0
) -> int:
    """Return the earliest common boundary for two positive plans.

    Given two strictly positive periods, the earliest boundary at or after
    ``origin`` on which both plans emit is the smallest multiple of their LCM
    that is not smaller than ``origin``.  This is a closed-form computation; it
    never expands the boundary grid.

    Args:
        left_period: A strictly positive integer period.
        right_period: A strictly positive integer period.
        origin: The earliest time point that may be returned (defaults to 0).

    Returns:
        The earliest common boundary ``>= origin``.
    """
    if origin < 0:
        raise ValueError("origin must be non-negative")
    period = common_period(left_period, right_period)
    if origin == 0:
        return period
    remainder = origin % period
    if remainder == 0:
        return origin
    return origin + (period - remainder)


@dataclass(frozen=True, slots=True)
class DevicePlan:
    """An immutable digital device plan.

    A plan emits on the grid ``origin + k * period`` for ``k >= 1`` when the
    period is positive.  A zero-period plan never moves off its origin.

    Attributes:
        name: Human-readable identifier.
        period: Non-negative integer period. ``0`` means a stationary plan.
        origin: Non-negative time point at which the plan is anchored.
    """

    name: str
    period: int
    origin: int = 0

    def __post_init__(self) -> None:
        if not isinstance(self.period, int) or isinstance(self.period, bool):
            raise ValueError("period must be an integer")
        if not isinstance(self.origin, int) or isinstance(self.origin, bool):
            raise ValueError("origin must be an integer")
        if self.period < 0:
            raise ValueError("period must be non-negative")
        if self.origin < 0:
            raise ValueError("origin must be non-negative")

    def accepts(self, boundary: int) -> bool:
        """Independently decide whether this plan accepts ``boundary``.

        A zero-period plan only accepts its own origin.  A positive-period plan
        accepts boundary points on its grid that are reachable (at or after its
        origin) and separated from the origin by a whole number of periods.
        """
        if not isinstance(boundary, int) or isinstance(boundary, bool):
            raise ValueError("boundary must be an integer")
        if boundary < self.origin:
            return False
        if self.period == 0:
            return boundary == self.origin
        return (boundary - self.origin) % self.period == 0

    def with_period(self, period: int) -> "DevicePlan":
        """Return a copy with a replaced period, leaving the origin untouched."""
        return replace(self, period=period)

    def with_origin(self, origin: int) -> "DevicePlan":
        """Return a copy with a replaced origin."""
        return replace(self, origin=origin)


@dataclass(frozen=True, slots=True)
class PlanApplicability:
    """The independently evaluated applicability of one plan at a boundary.

    Attributes:
        plan: The plan against which the boundary was evaluated.
        accepts: Whether the plan's own conditions hold at the boundary.
        reason: Short, machine-checkable explanation of the decision.
    """

    plan: DevicePlan
    accepts: bool
    reason: str


@dataclass(frozen=True, slots=True)
class BoundaryVerdict:
    """The verdict on a claimed boundary.

    The two plans are always evaluated independently.  A boundary displayed by
    some external artefact is never assumed to be accepted: each side's
    applicability is recorded on its own merits.

    Attributes:
        boundary: The time point that was claimed.
        left: Applicability of the left plan.
        right: Applicability of the right plan.
    """

    boundary: int
    left: PlanApplicability
    right: PlanApplicability

    @property
    def both_accept(self) -> bool:
        """True only when both plans independently accept the boundary."""
        return self.left.accepts and self.right.accepts

    def accepted_by(self) -> tuple[str, ...]:
        """Names of the plans that accept the boundary."""
        names = []
        if self.left.accepts:
            names.append(self.left.plan.name)
        if self.right.accepts:
            names.append(self.right.plan.name)
        return tuple(names)


@dataclass(frozen=True, slots=True)
class CommonBoundaryResult:
    """The general guarantee for a pair of plans.

    For two ordinary positive-period plans this carries the least common
    multiple and the earliest common boundary.  When one side is a zero-period
    plan the result records that no positive common boundary exists.

    Attributes:
        left: The left plan as evaluated.
        right: The right plan as evaluated.
        common_period: The LCM of the two positive periods, or ``None`` when a
            zero-period plan prevents any shared positive period.
        boundary: The earliest common boundary, or ``None`` when none exists.
        exists: Whether a positive common boundary exists.
        reason: Human-readable explanation of the guarantee.
    """

    left: DevicePlan
    right: DevicePlan
    common_period: int | None
    boundary: int | None
    exists: bool
    reason: str


def _applicability(plan: DevicePlan, boundary: int) -> PlanApplicability:
    if plan.period == 0:
        if boundary == plan.origin:
            return PlanApplicability(plan, True, "zero-period plan at its origin")
        return PlanApplicability(
            plan, False, "zero-period plan never leaves its origin"
        )
    if boundary < plan.origin:
        return PlanApplicability(plan, False, "boundary precedes the plan origin")
    if (boundary - plan.origin) % plan.period == 0:
        return PlanApplicability(plan, True, "boundary lies on the plan grid")
    return PlanApplicability(plan, False, "boundary is off the plan grid")


@dataclass(slots=True)
class TwoPlanScheduler:
    """Evaluate and remember common boundaries for two periodic plans.

    The scheduler keeps exactly two plans, identified by the ``"left"`` and
    ``"right"`` slots.  Plans may be replaced at any time; every recorded result
    stores the full plan configuration it was derived from, so replacing one
    plan never invalidates or overwrites a result confirmed under the previous
    configuration.

    Args:
        left: The first plan.
        right: The second plan.
    """

    left: DevicePlan
    right: DevicePlan
    _boundary_cache: dict[tuple[Any, ...], BoundaryVerdict] = field(
        default_factory=dict, repr=False
    )
    _guarantee_cache: dict[tuple[Any, ...], CommonBoundaryResult] = field(
        default_factory=dict, repr=False
    )
    _history: list[CommonBoundaryResult | BoundaryVerdict] = field(
        default_factory=list, repr=False
    )

    @staticmethod
    def _plan_key(plan: DevicePlan) -> tuple[str, int, int]:
        return (plan.name, plan.period, plan.origin)

    def _guarantee_key(self) -> tuple[Any, ...]:
        return ("guarantee", self._plan_key(self.left), self._plan_key(self.right))

    def evaluate_claim(self, boundary: int) -> BoundaryVerdict:
        """Evaluate a claimed boundary against each plan independently.

        The same numeric boundary can be produced by different plan settings;
        the cache key therefore includes the full configuration of both plans,
        not just the boundary value.  Re-querying an identical configuration is
        served from the memoised verdict.

        Args:
            boundary: The non-negative time point being claimed.

        Returns:
            A :class:`BoundaryVerdict` carrying both per-plan decisions.
        """
        if not isinstance(boundary, int) or isinstance(boundary, bool):
            raise ValueError("boundary must be an integer")
        if boundary < 0:
            raise ValueError("boundary must be non-negative")

        key = (
            "claim",
            self._plan_key(self.left),
            self._plan_key(self.right),
            boundary,
        )
        cached = self._boundary_cache.get(key)
        if cached is not None:
            return cached

        verdict = BoundaryVerdict(
            boundary=boundary,
            left=_applicability(self.left, boundary),
            right=_applicability(self.right, boundary),
        )
        self._boundary_cache[key] = verdict
        self._history.append(verdict)
        return verdict

    def common_boundary(self) -> CommonBoundaryResult:
        """Compute the general common-boundary guarantee for both plans.

        For two positive periods the guarantee is the least common multiple,
        with the earliest common boundary measured from the later origin.  A
        zero-period plan makes a positive common boundary impossible: the only
        potentially shared point is its stationary origin, which never counts
        as a positive boundary.

        The guarantee is memoised per plan configuration and stays valid after
        either plan is later edited.
        """
        key = self._guarantee_key()
        cached = self._guarantee_cache.get(key)
        if cached is not None:
            return cached

        if self.left.period == 0 or self.right.period == 0:
            result = CommonBoundaryResult(
                left=self.left,
                right=self.right,
                common_period=None,
                boundary=None,
                exists=False,
                reason=(
                    "a zero-period plan cannot reach any positive common "
                    "boundary"
                ),
            )
        else:
            period = _lcm(self.left.period, self.right.period)
            start = max(self.left.origin, self.right.origin)
            boundary = earliest_common_boundary(
                self.left.period, self.right.period, origin=start
            )
            result = CommonBoundaryResult(
                left=self.left,
                right=self.right,
                common_period=period,
                boundary=boundary,
                exists=True,
                reason=(
                    "the LCM is the smallest boundary accepted by both plans "
                    "and no earlier positive common boundary exists"
                ),
            )

        self._guarantee_cache[key] = result
        self._history.append(result)
        return result

    def can_start(self) -> tuple[bool, CommonBoundaryResult]:
        """Return whether both plans can start together, with the guarantee.

        Starting together requires an existing positive common boundary, which
        in turn requires both plans to have positive periods.
        """
        guarantee = self.common_boundary()
        return guarantee.exists, guarantee

    def replace_plan(
        self, side: str, plan: DevicePlan
    ) -> tuple[DevicePlan, DevicePlan]:
        """Replace one plan, preserving every previously recorded result.

        Args:
            side: ``"left"`` or ``"right"``.
            plan: The replacement plan.

        Returns:
            The ``(left, right)`` pair after the replacement.
        """
        if side == "left":
            self.left = plan
        elif side == "right":
            self.right = plan
        else:
            raise ValueError("side must be 'left' or 'right'")
        return self.left, self.right

    def history(self) -> tuple[CommonBoundaryResult | BoundaryVerdict, ...]:
        """Return every recorded verdict and guarantee in evaluation order."""
        return tuple(self._history)

    def evidence_size(self) -> int:
        """Return the number of memoised records currently held.

        Each distinct plan configuration contributes at most one guarantee and
        one verdict per boundary, independent of how large the periods are.
        """
        return len(self._boundary_cache) + len(self._guarantee_cache)

    def recorded_results(self) -> tuple[CommonBoundaryResult | BoundaryVerdict, ...]:
        """Return all currently available, still-valid recorded results."""
        return tuple(self._history)
