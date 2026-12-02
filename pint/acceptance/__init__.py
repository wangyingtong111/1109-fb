"""
pint.acceptance
~~~~~~~~~~~~~~~

Domain service for dimensional (outer-diameter style) quality-inspection
records.  It sits on top of a :class:`pint.UnitRegistry` and turns the old
"exact nominal value" comparison into an *interval* judgement:

* a measured interval that lies completely inside the allowed window is
  accepted directly (:data:`Verdict.ACCEPT`);
* a measured interval that lies completely outside the allowed window is
  rejected directly (:data:`Verdict.REJECT`);
* an overlapping interval is handed over for manual review
  (:data:`Verdict.REVIEW`).

The package only uses Pint for unit handling.  Decisions are always taken on
the full-precision converted magnitudes; display rounding is applied when the
human-readable receipt is rendered and never feeds back into the decision.
"""

from __future__ import annotations

from .calibration import (
    CalibrationError,
    CalibrationProfile,
    CalibrationSegment,
    RangeNotGuaranteedError,
)
from .inspection import (
    DECISION_DISPLAY,
    BoundaryPolicy,
    MeasurementRecord,
    ToleranceSpec,
    Verdict,
    accept_record,
    evaluate,
)
from .service import AcceptanceService, ToleranceInputError

__all__ = [
    "AcceptanceService",
    "BoundaryPolicy",
    "CalibrationError",
    "CalibrationProfile",
    "CalibrationSegment",
    "DECISION_DISPLAY",
    "MeasurementRecord",
    "RangeNotGuaranteedError",
    "ToleranceInputError",
    "ToleranceSpec",
    "Verdict",
    "accept_record",
    "evaluate",
]
