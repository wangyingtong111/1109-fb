"""
pint.acceptance.inspection
~~~~~~~~~~~~~~~~~~~~~~~~~~

Pure interval logic for dimensional acceptance.

The module is deliberately free of any calibration concern: every quantity it
receives is already expressed in a single, directly comparable unit system.
Piecewise / non-linear calibration lives in :mod:`pint.acceptance.calibration`
and feeds already-converted intervals into :func:`evaluate`.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    import pint

#: Relative tolerance used only to neutralise floating point round-off when a
#: value is mathematically *exactly* on a threshold.  It is small enough that a
#: genuinely out-of-tolerance reading can never be pulled onto the boundary.
BOUNDARY_EPS = 1e-12


class Verdict(str, Enum):
    """Outcome of an acceptance evaluation."""

    ACCEPT = "accept"
    REJECT = "reject"
    REVIEW = "review"


#: Human readable, contract-style labels for the receipts.
DECISION_DISPLAY = {
    Verdict.ACCEPT: "直接通过",
    Verdict.REJECT: "直接拒绝",
    Verdict.REVIEW: "待核对",
}


class BoundaryPolicy(str, Enum):
    """Whether a value exactly on a threshold counts as inside the window.

    ``INCLUSIVE`` reproduces the conventional "less than or equal" contract;
    ``EXCLUSIVE`` treats a point on the boundary as a crossing.  The choice is
    supplied by the calling application and is never inferred.
    """

    INCLUSIVE = "inclusive"
    EXCLUSIVE = "exclusive"


@dataclass(frozen=True)
class ToleranceSpec:
    """Nominal value together with independent upper/lower tolerances.

    Each tolerance is a non-negative *magnitude* expressed in any unit of the
    same dimensionality as the nominal value (for example a millimetre nominal
    paired with a centimetre tolerance).  ``None`` means "no tolerance on that
    side", which collapses that bound onto the nominal value.

    Asymmetric tolerances are preserved: upper and lower are never averaged or
    rewritten to be equal.

    An explicit ``allowed_lower`` / ``allowed_upper`` may be supplied when the
    contract's acceptance window is authoritative on its own (the tolerance
    fields then remain recorded for traceability but do not derive the bounds).
    Explicit bounds always win; otherwise the window is nominal +/- tolerance.
    """

    nominal: pint.Quantity
    upper_tolerance: pint.Quantity | None = None
    lower_tolerance: pint.Quantity | None = None
    allowed_lower: pint.Quantity | None = None
    allowed_upper: pint.Quantity | None = None

    def __post_init__(self) -> None:
        for name in (
            "nominal",
            "upper_tolerance",
            "lower_tolerance",
            "allowed_lower",
            "allowed_upper",
        ):
            value = getattr(self, name)
            if value is not None and not isinstance(value, self.nominal.__class__):
                raise TypeError(f"{name} must be a Quantity, got {type(value)!r}")
        for name in ("upper_tolerance", "lower_tolerance"):
            value = getattr(self, name)
            if value is not None and value.magnitude < 0:
                raise ValueError(f"{name} must be non-negative, got {value}")
        if self.allowed_lower is not None and (
            self.allowed_lower.dimensionality != self.nominal.dimensionality
        ):
            raise ValueError("allowed_lower dimensionality must match nominal")
        if self.allowed_upper is not None and (
            self.allowed_upper.dimensionality != self.nominal.dimensionality
        ):
            raise ValueError("allowed_upper dimensionality must match nominal")

    @property
    def dimensionality(self) -> Any:
        return self.nominal.dimensionality

    def bounds(self) -> tuple[pint.Quantity, pint.Quantity]:
        """Return ``(lower_bound, upper_bound)`` in the nominal unit."""
        nominal = self.nominal
        if self.allowed_lower is not None and self.allowed_upper is not None:
            lower = self.allowed_lower.to(nominal.units)
            upper = self.allowed_upper.to(nominal.units)
        else:
            lower = nominal
            upper = nominal
            if self.lower_tolerance is not None:
                lower = nominal - self.lower_tolerance.to(nominal.units)
            if self.upper_tolerance is not None:
                upper = nominal + self.upper_tolerance.to(nominal.units)
            if self.allowed_lower is not None:
                lower = self.allowed_lower.to(nominal.units)
            if self.allowed_upper is not None:
                upper = self.allowed_upper.to(nominal.units)
        if lower.magnitude > upper.magnitude:
            raise ValueError("allowed lower bound exceeds upper bound")
        return lower, upper


@dataclass(frozen=True)
class MeasurementRecord:
    """A quality record.

    Provide either a single measured value (the legacy path) or both
    ``lower`` and ``upper`` endpoints of the measured interval.  Endpoints are
    normalised so that ``lower <= upper``.
    """

    value: pint.Quantity | None = None
    lower: pint.Quantity | None = None
    upper: pint.Quantity | None = None
    identifier: str = ""

    def __post_init__(self) -> None:
        qtype = self._qtype()
        candidates = [self.value, self.lower, self.upper]
        for name, candidate in zip(
            ("value", "lower", "upper"), candidates, strict=True
        ):
            if candidate is not None and not isinstance(candidate, qtype):
                raise TypeError(f"{name} must be a Quantity, got {type(candidate)!r}")

        if self.value is not None:
            if self.lower is not None or self.upper is not None:
                raise ValueError("provide either value or an interval, not both")
            object.__setattr__(self, "lower", self.value)
            object.__setattr__(self, "upper", self.value)
            return

        if self.lower is None or self.upper is None:
            raise ValueError("interval record requires both lower and upper")

        lo = self.lower.to(self.upper.units)
        if lo.magnitude > self.upper.magnitude:
            object.__setattr__(self, "lower", self.upper)
            object.__setattr__(self, "upper", lo)

    def _qtype(self) -> type:
        for candidate in (self.value, self.lower, self.upper):
            if candidate is not None:
                return candidate.__class__
        raise ValueError("MeasurementRecord needs at least one measured quantity")

    @property
    def is_point(self) -> bool:
        return self.lower == self.upper

    @property
    def dimensionality(self) -> Any:
        return self.lower.dimensionality


@dataclass(frozen=True)
class EndpointCrossing:
    """Which measured endpoint crossed which allowed bound."""

    endpoint: str  # "lower" | "upper"
    bound: str  # "lower" | "upper"
    measured: pint.Quantity
    threshold: pint.Quantity

    @property
    def label(self) -> str:
        endpoint = "下端" if self.endpoint == "lower" else "上端"
        bound = "下界" if self.bound == "lower" else "上界"
        return f"{endpoint}穿越{bound}"


@dataclass(frozen=True)
class Decision:
    """The full explanation backing a verdict."""

    verdict: Verdict
    record: MeasurementRecord
    spec: ToleranceSpec
    policy: BoundaryPolicy
    allowed_lower: pint.Quantity
    allowed_upper: pint.Quantity
    measured_lower: pint.Quantity
    measured_upper: pint.Quantity
    crossings: tuple[EndpointCrossing, ...] = field(default_factory=tuple)
    note: str = ""

    @property
    def reference_quantities(self) -> tuple[pint.Quantity, ...]:
        """Quantities used to explain the formal decision (full precision)."""
        return (
            self.allowed_lower,
            self.allowed_upper,
            self.measured_lower,
            self.measured_upper,
        )

    def crossing_summary(self) -> str:
        if not self.crossings:
            return ""
        return "；".join(crossing.label for crossing in self.crossings)


def _numerically_equal(a: float, b: float) -> bool:
    scale = max(1.0, abs(a), abs(b))
    return abs(a - b) <= BOUNDARY_EPS * scale


def _endpoint_position(
    magnitude: float,
    lower_bound: float,
    upper_bound: float,
    inside_when_equal: bool,
) -> int:
    """Classify an endpoint as below (-1), inside (0) or above (+1).

    An endpoint exactly on a bound is "inside" only when the boundary policy
    includes boundaries; otherwise it is reported as a crossing.
    """
    if _numerically_equal(magnitude, lower_bound):
        return 0 if inside_when_equal else -1
    if _numerically_equal(magnitude, upper_bound):
        return 0 if inside_when_equal else 1
    if magnitude < lower_bound:
        return -1
    if magnitude > upper_bound:
        return 1
    return 0


def evaluate(
    record: MeasurementRecord,
    spec: ToleranceSpec,
    *,
    policy: BoundaryPolicy = BoundaryPolicy.INCLUSIVE,
) -> Decision:
    """Compare a measured interval against the allowed window.

    All quantities are converted to the nominal unit before comparison, so the
    tolerance may be expressed in a different (but dimensionally compatible)
    unit.  Magnitudes keep their full precision; nothing is rounded here.
    """
    if record.dimensionality != spec.dimensionality:
        raise TypeError(
            "measurement and tolerance dimensionalities differ: "
            f"{record.dimensionality} vs {spec.dimensionality}"
        )

    allowed_lower, allowed_upper = spec.bounds()
    unit = allowed_lower.units
    measured_lower = record.lower.to(unit)
    measured_upper = record.upper.to(unit)

    inside_when_equal = policy is BoundaryPolicy.INCLUSIVE

    lower_pos = _endpoint_position(
        measured_lower.magnitude,
        allowed_lower.magnitude,
        allowed_upper.magnitude,
        inside_when_equal=inside_when_equal,
    )
    upper_pos = _endpoint_position(
        measured_upper.magnitude,
        allowed_lower.magnitude,
        allowed_upper.magnitude,
        inside_when_equal=inside_when_equal,
    )

    crossings: list[EndpointCrossing] = []
    if lower_pos < 0:
        crossings.append(
            EndpointCrossing("lower", "lower", measured_lower, allowed_lower)
        )
    if upper_pos > 0:
        crossings.append(
            EndpointCrossing("upper", "upper", measured_upper, allowed_upper)
        )

    if lower_pos == 0 and upper_pos == 0:
        # Both endpoints are inside the window (boundary inclusion decided by
        # the policy), so the whole measured interval is contained.
        verdict = Verdict.ACCEPT
    elif lower_pos > 0 or upper_pos < 0:
        # Both endpoints lie beyond the same side -> entirely outside.
        verdict = Verdict.REJECT
    else:
        # At least one endpoint crosses a bound while the other still overlaps
        # the window: partial overlap, so a human must reconcile the record.
        verdict = Verdict.REVIEW

    return Decision(
        verdict=verdict,
        record=record,
        spec=spec,
        policy=policy,
        allowed_lower=allowed_lower,
        allowed_upper=allowed_upper,
        measured_lower=measured_lower,
        measured_upper=measured_upper,
        crossings=tuple(crossings),
    )


def accept_record(
    record: MeasurementRecord,
    spec: ToleranceSpec,
    *,
    policy: BoundaryPolicy = BoundaryPolicy.INCLUSIVE,
) -> Verdict:
    """Convenience wrapper returning only the :class:`Verdict`."""
    return evaluate(record, spec, policy=policy).verdict
