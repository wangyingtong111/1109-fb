from __future__ import annotations

import pytest

from pint import NoCommonUnitError, UnitRegistry


def test_group_selects_common_unit_and_keeps_originals():
    ureg = UnitRegistry()
    first = ureg.Quantity(12, "mm")
    second = ureg.Quantity(14, "mm")

    selected = ureg.select_units(
        [first, second],
        [["mm", "cm"], ["cm"]],
        preferred_units=["m", "cm"],
    )

    assert selected.unit == ureg.Unit("cm")
    assert selected.units == (ureg.Unit("cm"), ureg.Unit("cm"))
    assert [round(value.magnitude, 9) for value in selected.quantities] == [1.2, 1.4]
    assert selected.original_quantities == (first, second)


def test_no_common_unit_names_two_blocking_constraints():
    ureg = UnitRegistry()
    values = [
        ureg.Quantity(12, "mm"),
        ureg.Quantity(14, "mm"),
        ureg.Quantity(16, "mm"),
    ]

    with pytest.raises(NoCommonUnitError) as exc_info:
        ureg.select_units(
            values,
            [["mm", "cm"], ["cm"], ["mm"]],
        )

    error = exc_info.value
    assert error.group == "all"
    assert error.keys == (0, 1, 2)
    assert len(error.conflicting_constraints) == 2
    assert "centimeter" in str(error)
    assert "millimeter" in str(error)


def test_global_preference_never_overrides_a_field_allowlist():
    ureg = UnitRegistry()
    value = ureg.Quantity(1, "m")

    selected = ureg.select_units(
        [value],
        [["cm", "mm"]],
        preferred_units=["m"],
    )

    assert selected.unit == ureg.Unit("cm")
    assert selected.quantities[0].magnitude == pytest.approx(100)


def test_local_selections_do_not_change_registry_conversions():
    ureg = UnitRegistry()
    value = ureg.Quantity(1, "m")
    expected = value.to("cm")

    millimetres = ureg.select_units([value], [["mm"]])
    centimetres = ureg.select_units([value], [["cm"]])

    assert millimetres.unit == ureg.Unit("mm")
    assert centimetres.unit == ureg.Unit("cm")
    assert value.to("cm") == expected
    assert "default_preferred_units" not in ureg.__dict__


def test_precision_rejects_a_candidate_that_cannot_be_checked():
    ureg = UnitRegistry()
    value = ureg.Quantity(12, "mm")

    selected = ureg.select_units(
        [value],
        [["cm", "mm"]],
        preferred_units=["cm"],
        precision=0,
    )

    assert selected.unit == ureg.Unit("mm")
    assert selected[0].displayed.magnitude == 12
    assert selected[0].exact

    with pytest.raises(NoCommonUnitError):
        ureg.select_units([value], [["cm"]], precision=0)


def test_sufficient_precision_keeps_declared_representation():
    ureg = UnitRegistry()
    value = ureg.Quantity(12, "mm")

    selected = ureg.select_units(
        [value],
        [["cm", "mm"]],
        preferred_units=["cm"],
        precision=1,
    )

    assert selected.unit == ureg.Unit("cm")
    assert selected[0].displayed.magnitude == pytest.approx(1.2)
    assert selected.report() == ["0: 12 mm -> 1.2 centimeter"]


def test_only_explicitly_shared_group_must_use_one_unit():
    ureg = UnitRegistry()
    values = {
        "A": ureg.Quantity(12, "mm"),
        "B": ureg.Quantity(14, "mm"),
        "C": ureg.Quantity(20, "mm"),
    }
    allowed = {
        "A": ["mm", "cm"],
        "B": ["cm"],
        "C": ["mm"],
    }

    selected = ureg.select_units(
        values,
        allowed,
        preferred_units=["cm"],
        groups={"dimensions": ["A", "B"]},
    )

    assert selected.units_by_key == {
        "A": ureg.Unit("cm"),
        "B": ureg.Unit("cm"),
        "C": ureg.Unit("mm"),
    }
    assert selected.group_units["dimensions"] == ureg.Unit("cm")
    assert selected.group_units["C"] == ureg.Unit("mm")


def test_overlapping_groups_share_one_consistent_selection():
    ureg = UnitRegistry()
    values = {
        "A": ureg.Quantity(12, "mm"),
        "B": ureg.Quantity(14, "mm"),
        "C": ureg.Quantity(16, "mm"),
    }
    allowed = {
        "A": ["mm", "cm"],
        "B": ["cm", "mm"],
        "C": ["cm", "mm"],
    }

    selected = ureg.select_units(
        values,
        allowed,
        preferred_units=["m", "cm"],
        precision={"A": 1, "B": 2, "C": 1},
        groups={"parent": ["A", "B"], "secondary": ["B", "C"]},
    )

    assert selected.unit == ureg.Unit("cm")
    assert selected.group_units["parent"] == selected.group_units["secondary"]
    assert [round(value.magnitude, 9) for value in selected.quantities] == [
        1.2,
        1.4,
        1.6,
    ]


def test_overlapping_groups_report_two_constraints_when_unsatisfiable():
    ureg = UnitRegistry()
    values = {
        "A": ureg.Quantity(12, "mm"),
        "B": ureg.Quantity(14, "mm"),
        "C": ureg.Quantity(16, "mm"),
    }
    allowed = {
        "A": ["cm", "mm"],
        "B": ["cm"],
        "C": ["cm"],
    }

    with pytest.raises(NoCommonUnitError) as exc_info:
        ureg.select_units(
            values,
            allowed,
            preferred_units=["cm"],
            precision={"A": 1, "B": 0, "C": 1},
            groups={"parent": ["A", "B"], "secondary": ["B", "C"]},
        )

    assert len(exc_info.value.conflicting_constraints) == 2
    assert "parent, secondary" in str(exc_info.value)
    assert "round" in str(exc_info.value)


def test_fixed_fields_are_not_renormalized():
    ureg = UnitRegistry()
    value = ureg.Quantity(12, "mm")

    selected = ureg.select_units(
        [value],
        [["cm"]],
        fixed_units={0: "mm"},
    )

    assert selected.unit == ureg.Unit("mm")
    assert selected.quantities[0] == value
    assert selected.original_quantities[0] == value


def test_fixed_unit_must_still_be_allowed_by_other_group_members():
    ureg = UnitRegistry()
    ureg.select_units(
        [ureg.Quantity(12, "mm"), ureg.Quantity(14, "mm")],
        [["mm", "cm"], ["cm", "mm"]],
        fixed_units={0: "mm"},
    )

    with pytest.raises(NoCommonUnitError) as exc_info:
        ureg.select_units(
            [ureg.Quantity(12, "mm"), ureg.Quantity(14, "mm")],
            [["cm"], ["cm", "mm"]],
            fixed_units={1: "mm"},
        )

    assert "excludes its previously selected unit" in str(exc_info.value)
