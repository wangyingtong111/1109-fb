"""
pint.acceptance.service
~~~~~~~~~~~~~~~~~~~~~~~

The application-facing :class:`AcceptanceService`.  It wires Pint unit parsing,
the interval logic in :mod:`pint.acceptance.inspection` and the optional
piecewise calibration in :mod:`pint.acceptance.calibration` into one entry
point that accepts the raw field values found on a quality record.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import pint

from .calibration import CalibrationProfile, RangeNotGuaranteedError
from .inspection import (
    DECISION_DISPLAY,
    BoundaryPolicy,
    Decision,
    MeasurementRecord,
    ToleranceSpec,
    Verdict,
    evaluate,
)


class ToleranceInputError(ValueError):
    """A tolerance/measurement field cannot be interpreted.

    ``field`` is the dotted position of the offending field (for example
    ``tolerance.upper``) so a genuinely incompatible unit is reported at its
    source instead of being silently treated as "no tolerance given".
    """

    def __init__(self, message: str, *, field: str) -> None:
        super().__init__(message)
        self.field = field


@dataclass(frozen=True)
class Receipt:
    """Read-only business receipt rendered in the contract's own format."""

    decision: Decision
    display_spec: str

    @property
    def verdict(self) -> Verdict:
        return self.decision.verdict

    @property
    def label(self) -> str:
        return DECISION_DISPLAY[self.decision.verdict]

    @property
    def crossings(self) -> tuple:
        return self.decision.crossings

    @property
    def crossing_summary(self) -> str:
        return self.decision.crossing_summary()

    def _fmt(self, quantity: pint.Quantity) -> str:
        return format(quantity, self.display_spec)

    def lines(self) -> list[str]:
        decision = self.decision
        lines = [
            f"记录: {decision.record.identifier or '(未编号)'}",
            f"判定: {self.label}",
            "允许区间: "
            f"[{self._fmt(decision.allowed_lower)}, "
            f"{self._fmt(decision.allowed_upper)}]",
            "实测区间: "
            f"[{self._fmt(decision.measured_lower)}, "
            f"{self._fmt(decision.measured_upper)}]",
            f"边界策略: {decision.policy.value}",
        ]
        if decision.crossings:
            detail = "；".join(
                f"{crossing.label}"
                f"(实测 {self._fmt(crossing.measured)} "
                f"对阈值 {self._fmt(crossing.threshold)})"
                for crossing in decision.crossings
            )
            lines.append(f"穿越: {detail}")
        lines.append(
            "正式依据: 以全精度换算量值比较，显示精度不参与判定"
        )
        if decision.note:
            lines.append(f"备注: {decision.note}")
        return lines

    def render(self) -> str:
        return "\n".join(self.lines())


class AcceptanceService:
    """Parse raw record fields and produce an interval verdict.

    Parameters
    ----------
    registry:
        The Pint registry used for parsing and conversion.  A default registry
        is created when omitted.
    default_display_spec:
        A Pint format spec applied only when rendering a receipt.  It never
        changes the underlying decision (for example rounding to whole units
        still leaves the full-precision comparison intact).
    """

    def __init__(
        self,
        registry: pint.UnitRegistry | None = None,
        *,
        default_display_spec: str = "~P",
    ) -> None:
        self.registry = registry if registry is not None else pint.UnitRegistry()
        self.default_display_spec = default_display_spec

    # ------------------------------------------------------------------ parse
    def _parse_quantity(self, raw: Any, *, field: str) -> pint.Quantity:
        if isinstance(raw, self.registry.Quantity):
            return raw
        if isinstance(raw, (int, float)):
            raise ToleranceInputError(
                f"field {field!r} is a bare number ({raw}); a unit is required",
                field=field,
            )
        if not isinstance(raw, str):
            raise ToleranceInputError(
                f"field {field!r} has unsupported type {type(raw).__name__}",
                field=field,
            )
        try:
            return self.registry.Quantity(raw)
        except Exception as exc:  # noqa: BLE001
            raise ToleranceInputError(
                f"field {field!r} cannot be parsed as a quantity ({raw!r}): {exc}",
                field=field,
            ) from exc

    def _parse_tolerance(
        self, raw: Any, *, field: str, nominal: pint.Quantity
    ) -> pint.Quantity | None:
        if raw is None:
            return None
        quantity = self._parse_quantity(raw, field=field)
        # A dimensionless literal zero is the documented "exact tolerance":
        # adopt the nominal unit rather than rejecting it as incompatible.
        if quantity.dimensionless and quantity.magnitude == 0:
            return self.registry.Quantity(0, nominal.units)
        if quantity.dimensionality != nominal.dimensionality:
            raise ToleranceInputError(
                f"field {field!r} is incompatible: {quantity.dimensionality} "
                f"cannot be used where {nominal.dimensionality} is required",
                field=field,
            )
        if quantity.magnitude < 0:
            raise ToleranceInputError(
                f"field {field!r} must be non-negative, got {raw!r}",
                field=field,
            )
        return quantity

    def build_spec(
        self,
        nominal_raw: Any,
        *,
        upper_tolerance_raw: Any = None,
        lower_tolerance_raw: Any = None,
        allowed_lower_raw: Any = None,
        allowed_upper_raw: Any = None,
    ) -> ToleranceSpec:
        nominal = self._parse_quantity(nominal_raw, field="nominal")
        upper = self._parse_tolerance(
            upper_tolerance_raw,
            field="tolerance.upper",
            nominal=nominal,
        )
        lower = self._parse_tolerance(
            lower_tolerance_raw,
            field="tolerance.lower",
            nominal=nominal,
        )
        allowed_lower = (
            self._parse_quantity(allowed_lower_raw, field="allowed.lower")
            if allowed_lower_raw is not None
            else None
        )
        allowed_upper = (
            self._parse_quantity(allowed_upper_raw, field="allowed.upper")
            if allowed_upper_raw is not None
            else None
        )
        return ToleranceSpec(
            nominal=nominal,
            upper_tolerance=upper,
            lower_tolerance=lower,
            allowed_lower=allowed_lower,
            allowed_upper=allowed_upper,
        )

    def build_record(
        self,
        *,
        value_raw: Any = None,
        lower_raw: Any = None,
        upper_raw: Any = None,
        identifier: str = "",
        calibration: CalibrationProfile | None = None,
    ) -> MeasurementRecord:
        if value_raw is not None:
            value = self._parse_quantity(value_raw, field="measurement.value")
            if calibration is not None:
                value = calibration.convert_point(value)
            return MeasurementRecord(value=value, identifier=identifier)

        lower = self._parse_quantity(lower_raw, field="measurement.lower")
        upper = self._parse_quantity(upper_raw, field="measurement.upper")

        if calibration is not None:
            # convert_range raises RangeNotGuaranteedError when any sub-range
            # lacks a declared segment.  Point conversion remains available via
            # build_record(value_raw=...) and never goes through this branch.
            lower, upper = calibration.convert_range(lower, upper)

        return MeasurementRecord(
            lower=lower, upper=upper, identifier=identifier
        )

    # ---------------------------------------------------------------- evaluate
    def evaluate(
        self,
        record: MeasurementRecord,
        spec: ToleranceSpec,
        *,
        policy: BoundaryPolicy = BoundaryPolicy.INCLUSIVE,
        display_spec: str | None = None,
    ) -> Receipt:
        decision = evaluate(record, spec, policy=policy)
        return Receipt(
            decision=decision,
            display_spec=display_spec or self.default_display_spec,
        )

    def inspect(
        self,
        nominal_raw: Any,
        *,
        upper_tolerance_raw: Any = None,
        lower_tolerance_raw: Any = None,
        allowed_lower_raw: Any = None,
        allowed_upper_raw: Any = None,
        value_raw: Any = None,
        lower_raw: Any = None,
        upper_raw: Any = None,
        identifier: str = "",
        policy: BoundaryPolicy = BoundaryPolicy.INCLUSIVE,
        calibration: CalibrationProfile | None = None,
        display_spec: str | None = None,
    ) -> Receipt:
        """One-shot entry point from raw record fields to a receipt."""
        spec = self.build_spec(
            nominal_raw,
            upper_tolerance_raw=upper_tolerance_raw,
            lower_tolerance_raw=lower_tolerance_raw,
            allowed_lower_raw=allowed_lower_raw,
            allowed_upper_raw=allowed_upper_raw,
        )
        record = self.build_record(
            value_raw=value_raw,
            lower_raw=lower_raw,
            upper_raw=upper_raw,
            identifier=identifier,
            calibration=calibration,
        )
        return self.evaluate(
            record, spec, policy=policy, display_spec=display_spec
        )

    # ---------------------------------------------------------- legacy helper
    def passes_exact(self, value_raw: Any, nominal_raw: Any) -> bool:
        """Legacy single-value comparison, kept open for old callers."""
        value = self._parse_quantity(value_raw, field="measurement.value")
        nominal = self._parse_quantity(nominal_raw, field="nominal")
        if value.dimensionality != nominal.dimensionality:
            raise ToleranceInputError(
                "measurement and nominal dimensionalities differ",
                field="measurement.value",
            )
        return value.to(nominal.units).magnitude == nominal.magnitude
