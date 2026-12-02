"""Tests for sourced (identity-preserving) bulk imports."""

import pytest
from django.db import IntegrityError

from tests import models
from treebeard.exceptions import (
    CyclicDeclaration,
    DuplicateDeclaration,
    InvalidSourcedRow,
    ParentConflict,
    UnknownParentReference,
)
from treebeard.sourced import CREATED, MATCHED

pytestmark = pytest.mark.django_db


def row(source, code, parent=None, **data):
    data.setdefault("desc", f"{source}/{code}")
    return {"source": source, "code": code, "data": data, "parent": parent}


@pytest.fixture(scope="function", params=models.SOURCED_MODELS)
def sourced_model(request):
    return request.param


@pytest.fixture(scope="function", params=[models.MP_TestSourcedNode])
def mp_sourced_model(request):
    return request.param


def business_view(receipts):
    return [(r.position, r.source, r.code, r.status, r.parent, r.path) for r in receipts]


class TestSourcedImport:
    def test_same_code_under_two_sources(self, sourced_model):
        first = sourced_model.objects.load_sourced([row("D1", "27")])
        assert [r.status for r in first] == [CREATED]

        receipts = sourced_model.objects.load_sourced(
            [
                row("D1", "27", desc="changed elsewhere"),
                row("D2", "27"),
            ]
        )
        assert [r.status for r in receipts] == [MATCHED, CREATED]
        assert receipts[0].pk == first[0].pk

        d1 = sourced_model.objects.get_sourced("D1", "27")
        d2 = sourced_model.objects.get_sourced("D2", "27")
        assert d1.pk != d2.pk
        # The matched row is reused as-is, not updated.
        assert d1.desc == "D1/27"
        assert d2.desc == "D2/27"
        assert sourced_model.objects.count() == 2

    def test_code_is_not_used_as_primary_key(self, sourced_model):
        sourced_model.objects.load_sourced([row("D1", "27")])
        node = sourced_model.objects.get_sourced("D1", "27")
        assert node.code == "27"
        assert node.pk != "27"
        assert str(node.pk) != node.code

    def test_plan_defers_records_until_confirm(self, sourced_model):
        plan = sourced_model.objects.plan_sourced([row("D1", "1")])
        assert sourced_model.objects.count() == 0

        planned = plan.receipts
        assert [r.status for r in planned] == [CREATED]
        assert planned[0].pk is None

        receipts = plan.confirm()
        node = sourced_model.objects.get_sourced("D1", "1")
        # Local defaults only materialize as real records at confirm time.
        assert node.note == "local-default"
        assert receipts[0].pk == node.pk
        assert receipts[0].status == CREATED

    def test_forward_and_cross_source_parent_references(self, sourced_model):
        sourced_model.objects.load_sourced([row("D1", "3")])
        batch = [
            row("D2", "27", parent=("D2", "9")),  # parent appears later in the batch
            row("D1", "40", parent=("D1", "3")),  # parent confirmed by a previous import
            row("D2", "9"),
        ]
        plan = sourced_model.objects.plan_sourced(batch)
        planned = plan.receipts
        # The published plan recognizes both references and the adopted identities.
        assert planned[0].parent == ("D2", "9")
        assert planned[1].parent == ("D1", "3")
        assert planned[0].path == (("D2", "9"), ("D2", "27"))
        assert planned[1].path == (("D1", "3"), ("D1", "40"))

        receipts = plan.confirm()
        assert [r.status for r in receipts] == [CREATED, CREATED, CREATED]
        child = sourced_model.objects.get_sourced("D2", "27")
        parent = sourced_model.objects.get_sourced("D2", "9")
        assert sourced_model.objects.get_parent(child).pk == parent.pk
        d1_child = sourced_model.objects.get_sourced("D1", "40")
        d1_root = sourced_model.objects.get_sourced("D1", "3")
        assert sourced_model.objects.get_parent(d1_child).pk == d1_root.pk
        assert receipts[0].path == (("D2", "9"), ("D2", "27"))

    def test_published_plan_reuses_only_confirmed_data(self, sourced_model):
        plan = sourced_model.objects.plan_sourced(
            [
                row("D1", "1"),
                row("D1", "2", parent=("D1", "1")),
            ]
        )
        assert [r.status for r in plan.receipts] == [CREATED, CREATED]

        # Another run confirms part of the batch first.
        sourced_model.objects.load_sourced([row("D1", "1")])
        receipts = plan.confirm()
        assert [r.status for r in receipts] == [MATCHED, CREATED]
        assert sourced_model.objects.count() == 2

    def test_duplicate_incompatible_parents_reports_both_positions(self, sourced_model):
        sourced_model.objects.load_sourced([row("D1", "1"), row("D1", "2")])
        with pytest.raises(DuplicateDeclaration) as excinfo:
            sourced_model.objects.load_sourced(
                [
                    row("D1", "5", parent=("D1", "1")),
                    row("D1", "5", parent=("D1", "2")),
                ]
            )
        assert excinfo.value.positions == (0, 1)
        assert excinfo.value.key == ("D1", "5")
        # Nothing was written and existing parent relations are untouched.
        assert sourced_model.objects.get_sourced("D1", "5") is None
        assert sourced_model.objects.count() == 2

    def test_duplicate_compatible_declaration_shares_one_record(self, sourced_model):
        receipts = sourced_model.objects.load_sourced(
            [
                row("D1", "5"),
                row("D1", "5"),
            ]
        )
        assert len(receipts) == 2
        assert receipts[0].pk == receipts[1].pk
        assert sourced_model.objects.count() == 1

    def test_idempotent_resubmission(self, sourced_model):
        batch = [
            row("D1", "1"),
            row("D1", "2", parent=("D1", "1")),
            row("D2", "2", parent=("D1", "1")),
        ]
        first = sourced_model.objects.load_sourced(batch)
        second = sourced_model.objects.load_sourced(batch)
        third = sourced_model.objects.load_sourced(batch)
        assert [r.status for r in second] == [MATCHED] * 3
        assert [r.pk for r in second] == [r.pk for r in first]
        # Repeated submissions of the same version return the same decisions.
        assert second == third
        assert sourced_model.objects.count() == 3

    def test_parent_drift_is_reported_not_applied(self, sourced_model):
        sourced_model.objects.load_sourced(
            [
                row("D1", "1"),
                row("D1", "2"),
                row("D1", "5", parent=("D1", "1")),
            ]
        )
        # An external change re-parents the record behind the importer's back.
        node5 = sourced_model.objects.get_sourced("D1", "5")
        node2 = sourced_model.objects.get_sourced("D1", "2")
        sourced_model.objects.move(node5, node2, pos="last-child")

        with pytest.raises(ParentConflict) as excinfo:
            sourced_model.objects.load_sourced([row("D1", "5", parent=("D1", "1"))])
        assert excinfo.value.current_parent == ("D1", "2")
        assert excinfo.value.declared_parent == ("D1", "1")
        assert excinfo.value.positions == (0,)
        # The drift is reported, never silently applied to either catalog.
        node5 = sourced_model.objects.get_sourced("D1", "5")
        assert sourced_model.objects.get_parent(node5).pk == node2.pk

    def test_failed_import_leaves_no_confirmed_receipts(self, sourced_model):
        with pytest.raises(IntegrityError):
            sourced_model.objects.load_sourced(
                [
                    row("D1", "1"),
                    row("D2", "1", desc=None),
                ]
            )
        # The other source's update left no confirmed receipt behind.
        assert sourced_model.objects.count() == 0
        assert sourced_model.objects.get_sourced("D1", "1") is None

        # Re-executing reuses only data that was actually confirmed: nothing.
        receipts = sourced_model.objects.load_sourced([row("D1", "1")])
        assert [r.status for r in receipts] == [CREATED]

    def test_unknown_parent_reference(self, sourced_model):
        with pytest.raises(UnknownParentReference) as excinfo:
            sourced_model.objects.load_sourced([row("D1", "1", parent=("D1", "99"))])
        assert excinfo.value.positions == (0,)
        assert excinfo.value.parent_key == ("D1", "99")

    def test_cyclic_declarations(self, sourced_model):
        with pytest.raises(CyclicDeclaration):
            sourced_model.objects.load_sourced(
                [
                    row("D1", "1", parent=("D1", "2")),
                    row("D1", "2", parent=("D1", "1")),
                ]
            )
        assert sourced_model.objects.count() == 0

    def test_invalid_rows(self, sourced_model):
        with pytest.raises(InvalidSourcedRow):
            sourced_model.objects.load_sourced([{"source": "D1"}])
        with pytest.raises(InvalidSourcedRow):
            sourced_model.objects.load_sourced([row("D1", "1", parent="not-a-reference")])
        with pytest.raises(InvalidSourcedRow):
            bad = row("D1", "1")
            bad["data"]["source"] = "D1"
            sourced_model.objects.load_sourced([bad])

    def test_canonical_identities(self, sourced_model):
        sourced_model.objects.load_sourced([row("D1", 27)])
        receipts = sourced_model.objects.load_sourced([row(" D1 ", "27")])
        assert [r.status for r in receipts] == [MATCHED]
        assert sourced_model.objects.count() == 1

    def test_get_sourced_missing(self, sourced_model):
        assert sourced_model.objects.get_sourced("D1", "404") is None

    def test_keep_ids_backup_entry_point_still_works(self, sourced_model):
        sourced_model.objects.load_sourced([row("D1", "1"), row("D1", "2", parent=("D1", "1"))])
        backup = sourced_model.objects.dump_bulk(keep_ids=True)
        sourced_model.objects.all().delete()
        sourced_model.objects.load_bulk(backup, None, True)
        restored = sourced_model.objects.dump_bulk(keep_ids=True)
        assert restored == backup
        node = sourced_model.objects.get_sourced("D1", "2")
        assert node.code == "2"


class TestSourcedImportBulkCreate:
    def test_fast_and_slow_paths_return_the_same_business_order(self, mp_sourced_model):
        mp_sourced_model.objects.load_sourced([row("D1", "3")])
        batch = [
            row("D2", "27", parent=("D2", "9")),
            row("D1", "40", parent=("D1", "3")),
            row("D2", "9"),
            row("D2", "28", parent=("D2", "27")),
            row("D1", "3"),
        ]
        slow = mp_sourced_model.objects.load_sourced(batch)
        slow_tree = mp_sourced_model.objects.dump_bulk(keep_ids=False)

        mp_sourced_model.objects.all().delete()
        mp_sourced_model.objects.load_sourced([row("D1", "3")])
        fast = mp_sourced_model.objects.load_sourced(batch, bulk_create=True)
        fast_tree = mp_sourced_model.objects.dump_bulk(keep_ids=False)

        assert business_view(fast) == business_view(slow)
        assert fast_tree == slow_tree

    def test_bulk_create_receipts_cover_every_row(self, mp_sourced_model):
        receipts = mp_sourced_model.objects.load_sourced(
            [
                row("D1", "1"),
                row("D1", "2", parent=("D1", "1")),
                row("D1", "3", parent=("D1", "2")),
            ],
            bulk_create=True,
        )
        assert [r.position for r in receipts] == [0, 1, 2]
        assert [r.status for r in receipts] == [CREATED] * 3
        assert receipts[2].path == (("D1", "1"), ("D1", "2"), ("D1", "3"))
        assert all(r.pk is not None for r in receipts)
