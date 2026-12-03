"""Tests for role-aware recorded quantities on top of Pint quantities."""

from __future__ import annotations

import json
from decimal import Decimal

import pytest

import pint
from pint.records import (
    CalibrationVersion,
    CheckFailure,
    MaintenanceReport,
    MeasurementRole,
    MeasurementRoleMismatchError,
    RecordedQuantity,
    RecordStore,
    ReportColumn,
    Segment,
    SegmentAggregate,
    UndeterminedMeasurementRoleError,
    check_cooling_drop,
)


def _rounded(record, digits=3):
    return round(float(record.magnitude), digits)


def test_acceptance_point_and_change_are_converted_by_role():
    ureg = pint.UnitRegistry()

    point = ureg.Quantity(20, "degC").as_record(MeasurementRole.POINT)
    change = ureg.Quantity(10, "degC").as_record("delta")

    assert _rounded(point.to("degF")) == 68
    assert _rounded(change.to("degF")) == 18

    converted_point = point.to("degF")
    converted_change = change.to("degF")
    assert converted_point.role is MeasurementRole.POINT
    assert converted_change.role is MeasurementRole.DELTA
    assert converted_change.unit.startswith("delta_")
    assert converted_change.original_unit == "degree_Celsius"


def test_plain_quantity_semantics_are_unchanged():
    ureg = pint.UnitRegistry()

    assert round(ureg.Quantity(10, "degC").to("degF").magnitude, 3) == 50
    assert round(ureg.Quantity(10, "delta_degC").to("delta_degF").magnitude, 3) == 18
    assert round(ureg.convert_point(10, "degC", "degF"), 3) == 50
    assert round(ureg.convert_delta(10, "degC", "degF"), 3) == 18
    assert round(ureg.Quantity(10, "degC").to("degF", role="point").magnitude, 3) == 50
    delta_result = ureg.Quantity(10, "degC").to("degF", role="delta")
    assert round(delta_result.magnitude, 3) == 18
    assert str(delta_result.units).startswith("delta_")


def test_reverse_readback_preserves_both_column_kinds():
    ureg = pint.UnitRegistry()
    point = ureg.Quantity(20, "degC").as_record("point", record_id="arrival")
    change = ureg.Quantity(10, "degC").as_record("delta", record_id="cooling")

    restored_point = RecordedQuantity.from_dict(
        json.loads(json.dumps(point.to_dict())), registry=ureg
    )
    restored_change = RecordedQuantity.from_dict(
        json.loads(json.dumps(change.to("degF").to_dict())), registry=ureg
    )

    assert restored_point.role is MeasurementRole.POINT
    assert restored_change.role is MeasurementRole.DELTA
    assert restored_point.original_unit == "degree_Celsius"
    assert restored_change.original_unit == "degree_Celsius"
    assert restored_change.definition_id.startswith("registry/")
    assert _rounded(restored_point.to("degF")) == 68
    assert _rounded(restored_change.to("degF")) == 18


def test_unknown_role_is_preserved_and_never_defaulted():
    ureg = pint.UnitRegistry()
    record = ureg.Quantity(10, "degC").as_record()

    assert record.role is MeasurementRole.UNDETERMINED
    assert _rounded(record.raw_quantity.to("degC")) == 10
    with pytest.raises(UndeterminedMeasurementRoleError):
        record.to("degF")

    restored = RecordedQuantity.from_dict(
        json.loads(json.dumps(record.to_dict())), registry=ureg
    )
    assert restored.role is MeasurementRole.UNDETERMINED
    assert restored.original_unit == "degree_Celsius"
    with pytest.raises(UndeterminedMeasurementRoleError):
        restored.to("degF")


def test_zero_offset_point_and_zero_change_are_valid_and_distinct():
    ureg = pint.UnitRegistry()

    zero_point = ureg.Quantity(0, "degC").as_record("point")
    zero_change = ureg.Quantity(0, "degC").as_record("delta")
    kelvin_point = ureg.Quantity(0, "kelvin").as_record("point")

    assert _rounded(zero_point.to("kelvin")) == 273.15
    assert _rounded(zero_change.to("kelvin")) == 0
    assert _rounded(kelvin_point.to("degC")) == -273.15
    assert zero_change.to("kelvin").role is MeasurementRole.DELTA

    with pytest.raises(pint.MeasurementUnitRoleConflictError):
        zero_point.to("delta_degC")


def test_change_is_never_directly_compared_with_a_point():
    ureg = pint.UnitRegistry()
    point = ureg.Quantity(20, "degC").as_record("point")
    change = ureg.Quantity(10, "degC").as_record("delta")

    with pytest.raises(MeasurementRoleMismatchError):
        change < point
    with pytest.raises(MeasurementRoleMismatchError):
        point == change

    assert ureg.Quantity(10, "degC").as_record("delta") < ureg.Quantity(
        11, "degC"
    ).as_record("delta")


def test_report_mixes_old_and_new_sources_and_localizes_failure():
    ureg = pint.UnitRegistry()
    report = MaintenanceReport(
        {
            "arrival": ReportColumn(
                ureg.Quantity(20, "degC").as_record("point")
            ),
            "cooling": ReportColumn(ureg.Quantity(10, "degC"), "delta"),
        },
        registry=ureg,
    )
    result = report.to("degF")

    assert result.ok
    assert _rounded(result["arrival"]) == 68
    assert _rounded(result["cooling"]) == 18

    broken = MaintenanceReport(
        {
            "arrival": ReportColumn(ureg.Quantity(20, "degC"), "point"),
            "cooling": ReportColumn(ureg.Quantity(10, "m"), "delta"),
        },
        registry=ureg,
    )
    broken_result = broken.to("degF")
    assert not broken_result.ok
    assert set(broken_result.values) == {"arrival"}
    assert set(broken_result.field_errors) == {"cooling"}
    assert _rounded(broken_result["arrival"]) == 68


def test_segment_aggregate_keeps_point_identity_in_raw_view():
    ureg = pint.UnitRegistry()
    aggregate = SegmentAggregate(
        [
            Segment(
                "a",
                ureg.Quantity(20, "degC").as_record("point"),
                ureg.Quantity(2, "degC").as_record("delta"),
            ),
            Segment(
                "b",
                ureg.Quantity(18, "degC").as_record("point"),
                ureg.Quantity(3, "degC").as_record("delta"),
            ),
        ]
    )
    total = aggregate.total_change("degF")

    assert total.role is MeasurementRole.DELTA
    assert total.unit.startswith("delta_")
    assert _rounded(total) == 9

    views = aggregate.raw_quantities()
    point_views = aggregate.by_role()[MeasurementRole.POINT]
    assert len(point_views) == 2
    assert all(view.role is MeasurementRole.POINT for view in point_views)
    assert all(str(view.quantity.units) == "degree_Celsius" for view in views)


def test_end_point_check_uses_each_records_own_calibration():
    standard = pint.UnitRegistry()
    other = pint.UnitRegistry()
    other.define("degC = kelvin; offset: 273.1600 = degC")

    cal_standard = CalibrationVersion.from_registry("cal-1", standard)
    cal_other = CalibrationVersion.from_registry("cal-2", other)

    start = RecordedQuantity(
        20, "degC", "point", calibration=cal_standard, record_id="start"
    )
    end = RecordedQuantity(
        10, "degC", "point", calibration=cal_other, record_id="end"
    )
    reported = RecordedQuantity(
        10, "degC", "delta", calibration=cal_other, record_id="reported"
    )

    check = check_cooling_drop(start, end, reported, registry=other)

    assert start.definition_id.startswith("cal-1/")
    assert end.definition_id.startswith("cal-2/")
    assert _rounded(check.derived) == 9.99
    assert not check.passed
    # A naive literal subtraction (20 - 10) would have claimed a 10 degree drop.
    assert check.difference != 0

    same_definition = check_cooling_drop(
        start,
        RecordedQuantity(10, "degC", "point", calibration=cal_standard),
        reported,
        registry=other,
    )
    assert same_definition.passed


def test_correction_only_rechecks_dependents_and_old_revision_is_readable():
    ureg = pint.UnitRegistry()
    cal = CalibrationVersion.from_registry("cal-1", ureg)
    start = RecordedQuantity(20, "degC", "point", calibration=cal)
    end = RecordedQuantity(10, "degC", "point", calibration=cal)
    reported = RecordedQuantity(10, "degC", "delta", calibration=cal)

    store = RecordStore(ureg)
    store.add("start", start)
    store.add("end", end)
    store.add("reported", reported)

    calls = {"drop": 0, "unrelated": 0}

    def evaluate_drop(records):
        calls["drop"] += 1
        return check_cooling_drop(
            records["start"], records["end"], records["reported"], registry=ureg
        )

    def evaluate_unrelated(records):
        calls["unrelated"] += 1
        return records["reported"].role

    store.register_check("drop", ("start", "end", "reported"), evaluate_drop)
    store.register_check("unrelated", ("reported",), evaluate_unrelated)

    assert store.evaluate("drop").passed
    before_unrelated = store.evaluate("unrelated")
    assert calls == {"drop": 1, "unrelated": 1}

    correction = store.correct("start", role="delta", reason="human correction")

    assert correction.rechecked == frozenset({"drop"})
    assert correction.unaffected == frozenset({"unrelated"})
    assert calls == {"drop": 2, "unrelated": 1}
    assert store.evaluate("unrelated") is before_unrelated
    assert isinstance(correction.results["drop"], CheckFailure)

    old = store.get("start", revision=0)
    assert old.role is MeasurementRole.POINT
    assert old.original_unit == "degC"
    assert old.definition_id.startswith("cal-1/")
    assert _rounded(old.to("degF", registry=ureg)) == 68
    assert store.get("start").role is MeasurementRole.DELTA


def test_receipts_at_different_precision_keep_the_same_decision():
    standard = pint.UnitRegistry()
    other = pint.UnitRegistry()
    other.define("degC = kelvin; offset: 273.1500005 = degC")

    cal_standard = CalibrationVersion.from_registry("cal-1", standard)
    cal_other = CalibrationVersion.from_registry("cal-2", other)

    check = check_cooling_drop(
        RecordedQuantity(20, "degC", "point", calibration=cal_standard),
        RecordedQuantity(10, "degC", "point", calibration=cal_other),
        RecordedQuantity(10, "degC", "delta", calibration=cal_other),
        tolerance=Decimal("0.000001"),
        registry=other,
    )

    assert check.passed
    receipts = [check.receipt(precision) for precision in (2, 6, 12)]
    assert {receipt.passed for receipt in receipts} == {True}
    assert {receipt.status for receipt in receipts} == {"pass"}
    assert len({receipt.difference_text for receipt in receipts}) == 3
