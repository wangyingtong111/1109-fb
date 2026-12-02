"""
pint.acceptance.calibration
~~~~~~~~~~~~~~~~~~~~~~~~~~~

Piecewise, declared calibration relationships.

Some tolerances are expressed in a second unit system whose conversion is not
the single global linear map Pint knows about: the calibration curve changes
direction at declared test points, so simply mapping the two endpoints of an
interval can miss an interior peak (or trough).

A :class:`CalibrationProfile` therefore stores the *segments* the business is
allowed to use and the definition each boundary comes from.  A whole range can
only be converted reliably when every piece of it is covered by declared,
known segments.  When the definition is only partial, individual point values
still convert, but a range conversion raises
:class:`RangeNotGuaranteedError` instead of guessing from display precision.

The simple, same-dimension, globally-linear case (plain mm -> cm and friends)
needs none of this and is handled directly by Pint in
mod:`pint.acceptance.service`.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    import pint


class CalibrationError(ValueError):
    """Base class for calibration definition problems."""


class RangeNotGuaranteedError(CalibrationError):
    """Raised when a whole range cannot be covered by declared segments.

    Point conversion may still be valid; the caller must route the record for
    manual review rather than inferring pass/fail from rounded output.
    """

    def __init__(self, message: str, *, uncovered: tuple[float, float]) -> None:
        super().__init__(message)
        self.uncovered = uncovered


@dataclass(frozen=True)
class CalibrationSegment:
    """One affine calibration piece ``y = slope * x + intercept``.

    ``x`` is expressed in the source (declared/raw) unit and ``y`` in the
    target (contract) unit.  ``slope`` may be negative, which is exactly the
    "direction changes on either side of a test point" situation.  The segment
    is valid on the closed interval ``[x_start, x_end]`` in source magnitude.
    ``definition`` names the source-of-truth document the boundary comes from.
    """

    x_start: float
    x_end: float
    slope: float
    intercept: float
    definition: str

    def __post_init__(self) -> None:
        if self.x_end < self.x_start:
            raise CalibrationError(
                f"segment x_end ({self.x_end}) < x_start ({self.x_start})"
            )

    def contains(self, x: float) -> bool:
        return self.x_start <= x <= self.x_end

    def convert_point(self, x: float) -> float:
        return self.slope * x + self.intercept

    def convert_range(
        self, x_lo: float, x_hi: float
    ) -> tuple[float, float]:
        """Map a source range contained in this segment to a target interval.

        Because the slope may be negative, the extrema are evaluated at both
        endpoints instead of assuming order is preserved.
        """
        lo = max(x_lo, self.x_start)
        hi = min(x_hi, self.x_end)
        values = (self.convert_point(lo), self.convert_point(hi))
        return min(values), max(values)


@dataclass(frozen=True)
class CalibrationProfile:
    """A declared, possibly non-monotonic calibration relationship.

    Segments must be provided in increasing source order and may touch at test
    points but must not overlap.  ``source_unit`` / ``target_unit`` carry the
    dimensional meaning; the affine coefficients work in magnitudes expressed
    in those units.
    """

    name: str
    source_unit: str
    target_unit: str
    segments: tuple[CalibrationSegment, ...]
    registry: pint.UnitRegistry

    def __post_init__(self) -> None:
        if not self.segments:
            raise CalibrationError("profile needs at least one segment")
        ordered = sorted(self.segments, key=lambda seg: seg.x_start)
        for previous, current in zip(ordered, ordered[1:]):
            if current.x_start < previous.x_end:
                raise CalibrationError(
                    "calibration segments overlap: "
                    f"{previous.definition} and {current.definition}"
                )
        object.__setattr__(self, "segments", tuple(ordered))

        # Dimensionality is validated lazily against the registry at first use
        # so construction never depends on registry readiness.
        self._check_dimensionality()

    def _check_dimensionality(self) -> None:
        source = self.registry.Unit(self.source_unit)
        target = self.registry.Unit(self.target_unit)
        if source.dimensionality != target.dimensionality:
            raise CalibrationError(
                f"calibration units must share dimensionality: "
                f"{source.dimensionality} vs {target.dimensionality}"
            )

    @property
    def domain_start(self) -> float:
        return self.segments[0].x_start

    @property
    def domain_end(self) -> float:
        return self.segments[-1].x_end

    def _segment_for(self, x: float) -> CalibrationSegment:
        for segment in self.segments:
            if segment.contains(x):
                return segment
        raise RangeNotGuaranteedError(
            f"point {x} is outside the declared calibration domain "
            f"[{self.domain_start}, {self.domain_end}] of {self.name!r}",
            uncovered=(x, x),
        )

    def convert_point(self, quantity: pint.Quantity) -> pint.Quantity:
        """Convert a single value; valid even when only part is defined."""
        source_mag = quantity.to(self.source_unit).magnitude
        segment = self._segment_for(float(source_mag))
        return self.registry.Quantity(
            segment.convert_point(float(source_mag)), self.target_unit
        )

    def covers(self, quantity_lo: pint.Quantity, quantity_hi: pint.Quantity) -> bool:
        """Return True only when the full range is inside declared segments."""
        lo = float(quantity_lo.to(self.source_unit).magnitude)
        hi = float(quantity_hi.to(self.source_unit).magnitude)
        if lo > hi:
            lo, hi = hi, lo
        cursor = lo
        for segment in self.segments:
            if cursor > hi:
                return True
            if segment.contains(cursor):
                # Advance through this segment; touching test points are shared.
                cursor = max(cursor, segment.x_end)
        return cursor >= hi

    def convert_range(
        self, quantity_lo: pint.Quantity, quantity_hi: pint.Quantity
    ) -> tuple[pint.Quantity, pint.Quantity]:
        """Convert a whole range, honouring interior peaks and direction flips.

        Raises :class:`RangeNotGuaranteedError` if any sub-range lacks a
        declared segment, so callers never assume coverage they cannot prove.
        """
        lo = float(quantity_lo.to(self.source_unit).magnitude)
        hi = float(quantity_hi.to(self.source_unit).magnitude)
        if lo > hi:
            lo, hi = hi, lo

        if not self.covers(quantity_lo, quantity_hi):
            uncovered_lo = self._first_uncovered(lo, hi)
            raise RangeNotGuaranteedError(
                "the full measured range is not covered by the declared "
                f"calibration segments of {self.name!r}; point conversion is "
                "available but the whole range cannot be guaranteed",
                uncovered=uncovered_lo,
            )

        extrema: list[float] = []
        remaining = lo
        for segment in self.segments:
            if remaining > hi:
                break
            if segment.x_end < remaining:
                continue
            clip_hi = min(hi, segment.x_end)
            # Evaluate both clipped endpoints.  Because the slope may be
            # negative and segments meet at test points, explicitly sampling
            # each junction guarantees an interior peak/trough is not missed.
            extrema.append(segment.convert_point(remaining))
            extrema.append(segment.convert_point(clip_hi))
            remaining = clip_hi

        result_lo = min(extrema)
        result_hi = max(extrema)
        return (
            self.registry.Quantity(result_lo, self.target_unit),
            self.registry.Quantity(result_hi, self.target_unit),
        )

    def _first_uncovered(self, lo: float, hi: float) -> tuple[float, float]:
        cursor = lo
        for segment in self.segments:
            if segment.contains(cursor):
                cursor = segment.x_end
                if cursor >= hi:
                    return (hi, hi)
            elif cursor < segment.x_start:
                return (cursor, min(segment.x_start, hi))
        return (cursor, hi)
