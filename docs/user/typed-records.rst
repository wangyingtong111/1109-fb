Typed Temperature Records
=========================

Absolute temperatures and temperature changes are different kinds of
measurement even when a legacy form stores both in the same unit.  Pint's
ordinary :class:`~pint.Quantity` remains unchanged; the record layer adds an
explicit business role for data whose unit text alone is not enough::

    >>> import pint
    >>> ureg = pint.UnitRegistry()
    >>> arrival = ureg.Quantity(20, "degC").as_record("point")
    >>> cooling = ureg.Quantity(10, "degC").as_record("delta")
    >>> print(arrival.to("degF"))
    67.99999999999998056000000000 degree_Fahrenheit (point)
    >>> print(cooling.to("degF"))
    17.99999999999999856000000000 delta_degree_Fahrenheit (delta)

The point uses the absolute affine conversion, while the change uses only the
scale conversion and is reported in a ``delta_`` unit.  The original input
unit is retained as :attr:`~pint.RecordedQuantity.original_unit`.

Roles are explicit
------------------

``MeasurementRole.POINT`` and ``MeasurementRole.DELTA`` are never inferred
from an offset being present or absent.  An unlabelled legacy value keeps the
``UNDETERMINED`` role, can still be inspected through ``raw_quantity``, and
raises :class:`~pint.UndeterminedMeasurementRoleError` if conversion is
attempted without a business decision::

    >>> unknown = ureg.Quantity(10, "degC").as_record()
    >>> unknown.role
    <MeasurementRole.UNDETERMINED: 'undetermined'>
    >>> unknown.raw_quantity
    <Quantity(10, 'degree_Celsius')>

A point at zero on an absolute scale and a measured zero change are both
valid, but remain different roles.  A zero-offset absolute unit such as
kelvin is still a point when declared as one.

Reports can mix sources
-----------------------

:class:`~pint.MaintenanceReport` assigns a role per business column.  Old
plain quantities and new recorded quantities can coexist in one report;
errors are keyed by the exact column that failed::

    >>> report = pint.MaintenanceReport(
    ...     {
    ...         "arrival": pint.ReportColumn(arrival),
    ...         "cooling": pint.ReportColumn(ureg.Quantity(10, "degC"), "delta"),
    ...     },
    ...     registry=ureg,
    ... )
    >>> result = report.to("degF")
    >>> result.ok
    True
    >>> result.field_errors
    {}

Aggregated changes keep their raw point identity through
:class:`~pint.SegmentAggregate`.  ``raw_quantities()`` returns plain
quantities tagged with their role, so a point is not mistaken for a change.

Calibration versions and drop checks
------------------------------------

A :class:`~pint.CalibrationVersion` snapshots the numbered unit definitions
used when a record was entered.  Each point is reduced to a common reference
through *its own* calibration before differences are taken::

    >>> check = pint.check_cooling_drop(start_point, end_point, reported_drop)
    >>> check.passed
    False
    >>> check.difference
    Decimal('-0.01')

No literal unit strings are rewritten to deltas and no rounded display values
are compared.  :meth:`~pint.CoolingDropCheck.receipt` formats a decision at
the requested precision without changing that decision.

Corrections are append-only
----------------------------

:class:`~pint.RecordStore` keeps every revision.  Re-labelling one field
re-evaluates only checks that depend on that field.  Earlier revisions remain
readable with their old role, original point, and captured conversion
definition::

    >>> store.correct("arrival", role="delta", reason="operator correction")
    CorrectionResult(... rechecked=frozenset({'drop_check'}), ...)
    >>> store.get("arrival", revision=0).role
    <MeasurementRole.POINT: 'point'>
