"""Tests for the versioned serialization protocol (pint.serialization)."""

from __future__ import annotations

import copy

import pytest

import pint
from pint import serialization
from pint.serialization import LoadStatus


def make_registry(line_unit_meters=None):
    ureg = pint.UnitRegistry()
    if line_unit_meters is not None:
        ureg.define(f"line_unit = {line_unit_meters} * meter")
    return ureg


@pytest.fixture
def ureg2():
    return make_registry(2)


@pytest.fixture
def ureg4():
    return make_registry(4)


class TestDump:
    def test_record_contains_snapshot(self, ureg2):
        record = serialization.dump_quantity(
            3 * ureg2.line_unit, registry_label="station-a"
        )
        assert record["format"] == serialization.FORMAT
        assert record["magnitude"] == 3
        assert record["units"] == [["line_unit", 1]]
        assert record["registry"]["label"] == "station-a"
        assert record["registry"]["identity"]
        # The exact definition at save time is reviewable data.
        assert record["definitions"]["line_unit"]["scale"] == 2
        assert record["definitions"]["line_unit"]["reference"] == [["meter", 1]]
        assert "meter" in record["definitions"]

    def test_identity_tracks_definitions(self, ureg2, ureg4):
        rec2 = serialization.dump_quantity(3 * ureg2.line_unit)
        rec4 = serialization.dump_quantity(3 * ureg4.line_unit)
        assert rec2["registry"]["identity"] != rec4["registry"]["identity"]
        same = serialization.dump_quantity(3 * ureg2.line_unit)
        assert same["registry"]["identity"] == rec2["registry"]["identity"]

    def test_quantity_method(self, ureg2):
        record = (3 * ureg2.line_unit).to_versioned_record("station-a")
        assert serialization.is_versioned_record(record)

    def test_snapshot_is_transitive(self):
        ureg = pint.UnitRegistry()
        ureg.define("alpha = 2 * meter")
        ureg.define("beta = 3 * second")
        ureg.define("gamma = 4 * kilogram")
        ureg.define("fixture = alpha * beta * gamma")
        record = serialization.dump_quantity(5 * ureg.fixture)
        names = set(record["definitions"])
        assert {"fixture", "alpha", "beta", "gamma", "meter", "second"} <= names
        assert "kilogram" in names or "gram" in names


class TestLoad:
    def test_verified_roundtrip(self, ureg2):
        record = serialization.dump_quantity(3 * ureg2.line_unit)
        receipt = serialization.load_record(record, registry=ureg2)
        assert receipt.status is LoadStatus.VERIFIED
        assert receipt.quantity == 3 * ureg2.line_unit
        assert receipt.root_magnitude == 6
        assert receipt.root_units == {"meter": 1}

    def test_preserved_when_definitions_differ(self, ureg2, ureg4):
        # Recorded as 3 line_unit with line_unit = 2 m; the loading machine
        # defines line_unit = 4 m. The business value must stay 6 m.
        record = serialization.dump_quantity(3 * ureg2.line_unit)
        receipt = serialization.load_record(record, registry=ureg4)
        assert receipt.status is LoadStatus.PRESERVED
        assert receipt.differences == ("line_unit",)
        assert receipt.root_magnitude == 6
        assert receipt.quantity == 6 * ureg4.meter
        # The original scalar stays visible for review.
        assert receipt.magnitude == 3
        assert receipt.units == (("line_unit", 1),)

    def test_reinterpret_is_explicit_and_marked(self, ureg2, ureg4):
        record = serialization.dump_quantity(3 * ureg2.line_unit)
        preserved = serialization.load_record(record, registry=ureg4)
        receipt = preserved.reinterpret(ureg4)
        assert receipt.status is LoadStatus.REINTERPRETED
        assert receipt.root_magnitude == 12
        assert receipt.quantity == 3 * ureg4.line_unit
        # Both conclusions are available for review.
        assert receipt.previous is preserved
        assert receipt.previous.root_magnitude == 6
        assert "reinterpretation" in receipt.message
        assert "not the originally recorded value" in receipt.message

    def test_no_registry_keeps_original_without_converting(self, ureg2):
        record = serialization.dump_quantity(3 * ureg2.line_unit)
        receipt = serialization.load_record(record)
        assert receipt.status is LoadStatus.PRESERVED
        assert receipt.quantity is None
        assert receipt.magnitude == 3
        assert receipt.units == (("line_unit", 1),)
        assert receipt.root_magnitude == 6

    def test_missing_dependency_keeps_reviewable_scalar(self, ureg2, ureg4):
        record = serialization.dump_quantity(3 * ureg2.line_unit)
        broken = copy.deepcopy(record)
        del broken["definitions"]["meter"]
        receipt = serialization.load_record(broken, registry=ureg4)
        assert receipt.status is LoadStatus.UNRESOLVED
        assert receipt.quantity is None
        assert receipt.missing == ("meter",)
        assert receipt.magnitude == 3
        assert receipt.units == (("line_unit", 1),)
        # Explicit migration to the new rules is still possible and shows
        # both conclusions.
        migrated = receipt.reinterpret(ureg4)
        assert migrated.status is LoadStatus.REINTERPRETED
        assert migrated.root_magnitude == 12
        assert migrated.previous is receipt
        assert migrated.previous.quantity is None

    def test_malformed_record_yields_error_receipt(self, ureg2):
        receipt = serialization.load_record({"format": "nope"}, registry=ureg2)
        assert receipt.status is LoadStatus.ERROR
        assert not receipt.ok


class TestSequences:
    def test_mixed_sequence_isolated_failures(self, ureg2, ureg4):
        rec2 = serialization.dump_quantity(3 * ureg2.line_unit)
        rec4 = serialization.dump_quantity(3 * ureg4.line_unit)
        plain = (5.0, (("kilogram", 1),))
        receipts = serialization.load_records(
            [rec2, plain, {"format": "junk"}, rec4], registry=ureg4
        )
        assert [r.status for r in receipts] == [
            LoadStatus.PRESERVED,
            LoadStatus.UNVERSIONED,
            LoadStatus.ERROR,
            LoadStatus.VERIFIED,
        ]
        # The failure did not change the other records.
        assert receipts[0].root_magnitude == 6
        assert receipts[1].quantity == 5.0 * ureg4.kilogram
        assert receipts[3].root_magnitude == 12

    def test_same_symbol_twice_keeps_its_own_version(self, ureg2, ureg4):
        # Two records carry the same unit name pinned to different
        # definition versions; neither may be overridden by the latest
        # registry of the loading application.
        rec2 = serialization.dump_quantity(3 * ureg2.line_unit)
        rec4 = serialization.dump_quantity(3 * ureg4.line_unit)
        first, second = serialization.load_records([rec2, rec4], registry=ureg4)
        assert first.identity != second.identity
        assert first.status is LoadStatus.PRESERVED
        assert first.root_magnitude == 6
        assert second.status is LoadStatus.VERIFIED
        assert second.root_magnitude == 12

    def test_compound_alias_all_components_checked(self):
        old = pint.UnitRegistry()
        old.define("alpha = 2 * meter")
        old.define("beta = 3 * second")
        old.define("gamma = 4 * kilogram")
        old.define("fixture = alpha * beta * gamma")
        new = pint.UnitRegistry()
        new.define("alpha = 2 * meter")
        new.define("beta = 3 * second")
        new.define("gamma = 40 * kilogram")  # one base conversion changed
        new.define("fixture = alpha * beta * gamma")

        record = serialization.dump_quantity(5 * old.fixture)
        receipt = serialization.load_record(record, registry=new)
        assert receipt.status is LoadStatus.PRESERVED
        # Every component actually used by the record was checked against
        # the same snapshot version; the changed base conversion is found.
        assert set(receipt.differences) == {"gamma"}
        # Root units are pint base units, so kilogram expands to 1000 gram.
        assert receipt.root_magnitude == 5 * 2 * 3 * 4000
        assert receipt.root_units == {"meter": 1, "second": 1, "gram": 1}
        migrated = receipt.reinterpret(new)
        assert migrated.root_magnitude == 5 * 2 * 3 * 40000
        assert migrated.previous.root_magnitude == 5 * 2 * 3 * 4000

    def test_unversioned_tuple_still_supported(self, ureg2):
        quantity = 24.2 * ureg2.year
        receipt = serialization.load_record(quantity.to_tuple(), registry=ureg2)
        assert receipt.status is LoadStatus.UNVERSIONED
        assert receipt.quantity == quantity

    def test_unversioned_tuple_requires_registry(self, ureg2):
        receipt = serialization.load_record((1, (("meter", 1),)))
        assert receipt.status is LoadStatus.ERROR
