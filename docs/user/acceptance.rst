Dimensional tolerance acceptance
================================

.. currentmodule:: pint.acceptance

The :mod:`pint.acceptance` package turns the legacy "compare against an exact
nominal value" check into an *interval* judgement for quality-inspection
records (for example an outer-diameter reading).  It uses a
:class:`~pint.UnitRegistry` for every unit operation, so a tolerance expressed
in centimetres is directly compatible with a millimetre nominal value.

Three verdicts are possible:

* :data:`Verdict.ACCEPT` – the whole measured interval is inside the allowed
  window;
* :data:`Verdict.REJECT` – the whole measured interval is outside the allowed
  window;
* :data:`Verdict.REVIEW` – the intervals overlap, so a human must reconcile the
  record.

Decisions are always taken on the full-precision converted magnitudes.
Rounding is applied only when the human-readable receipt is rendered and never
feeds back into the decision.

Basic interval judgement
------------------------

.. code-block:: python

    from pint.acceptance import AcceptanceService

    svc = AcceptanceService()
    receipt = svc.inspect(
        "9 mm",
        upper_tolerance_raw="0.20 cm",          # units may differ
        allowed_lower_raw="9 mm",
        allowed_upper_raw="10 mm",
        lower_raw="9 mm",
        upper_raw="11 mm",
        identifier="R1",
    )
    receipt.verdict      # Verdict.REVIEW (the upper endpoint crosses 10 mm)
    print(receipt.render())

Re-rendering with whole-millimetre formatting leaves the verdict unchanged
because the stored magnitude keeps its full precision:

.. code-block:: python

    rounded = svc.inspect(..., display_spec=".0f~")
    rounded.verdict      # still Verdict.REVIEW

An explicit tolerance of ``"0"`` means an exact, zero-width window and still
passes at the nominal value.  A dimensionally incompatible tolerance (for
example ``"5 kg"`` against a millimetre nominal) raises
:class:`ToleranceInputError` whose ``field`` attribute pinpoints
``tolerance.upper`` / ``tolerance.lower`` instead of silently dropping the
tolerance.

Boundary policy and asymmetric tolerances
-----------------------------------------

:class:`BoundaryPolicy` controls whether an endpoint exactly on a threshold
counts as inside:

.. code-block:: python

    from pint.acceptance import BoundaryPolicy

    svc.inspect(..., value_raw="10 mm",
                policy=BoundaryPolicy.INCLUSIVE)  # ACCEPT
    svc.inspect(..., value_raw="10 mm",
                policy=BoundaryPolicy.EXCLUSIVE)  # REJECT

Upper and lower tolerances are independent and never rewritten to be equal,
so asymmetric specifications are preserved.  The receipt reports which
endpoint crossed which bound and states that the full-precision quantities are
the formal basis of the decision.

Piecewise calibration
---------------------

When a tolerance uses another *declared* calibration whose curve changes
direction at test points, mapping only the two endpoints can miss an interior
peak.  A :class:`CalibrationProfile` holds the allowed
:class:`CalibrationSegment` pieces, each tagged with the definition its
boundary comes from:

.. code-block:: python

    from pint.acceptance import CalibrationProfile, CalibrationSegment

    profile = CalibrationProfile(
        name="probe",
        source_unit="mm",
        target_unit="mm",
        registry=svc.registry,
        segments=(
            CalibrationSegment(0, 10, slope=1.0, intercept=0.0,
                               definition="DEF-A"),
            CalibrationSegment(10, 20, slope=-1.0, intercept=20.0,
                               definition="DEF-B"),
        ),
    )

``convert_range`` samples every junction, so a direction change cannot hide an
interior extremum, and only succeeds when the whole range is covered by
declared segments.  With a partial definition, point conversion still works
but a range conversion raises :class:`RangeNotGuaranteedError`, routing the
record to review rather than inferring pass/fail from display precision.

The simple, same-dimension, globally-linear case (plain millimetre to
centimetre and similar) needs no profile at all – Pint performs the linear
conversion directly.  The legacy single-value comparison remains available
through :meth:`AcceptanceService.passes_exact`.
