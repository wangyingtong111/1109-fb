"""Tests for NodeManager.dissolve()"""

import pytest
from django.db.models import ProtectedError

from tests.models import (
    AL_TestNode,
    MP_TestNode,
    MP_TestNodeProtectedDep,
    MP_TestNodeSorted,
    MP_TestNodeUuid,
    NS_TestNode,
)
from treebeard.dissolve import DissolveRecord, PromotedItem
from treebeard.exceptions import InvalidKeep, InvalidPosition

MODELS = [MP_TestNode, NS_TestNode, AL_TestNode]


def build_chapter(model):
    """
    Builds: R +-- A
              +-- X +-- Y +-- Y1
              |     +-- Z
              +-- B
    """
    root = model.objects.add_root({"desc": "R"})
    node_a = model.objects.add_child(root, {"desc": "A"})
    node_x = model.objects.add_child(root, {"desc": "X"})
    node_b = model.objects.add_child(root, {"desc": "B"})
    node_y = model.objects.add_child(node_x, {"desc": "Y"})
    node_z = model.objects.add_child(node_x, {"desc": "Z"})
    node_y1 = model.objects.add_child(node_y, {"desc": "Y1"})
    return root, node_a, node_x, node_b, node_y, node_z, node_y1


def children_descs(model, node):
    # re-fetch: tree fields of the in-memory object may be stale
    node = model.objects.get(pk=node.pk)
    return [child.desc for child in model.objects.get_children(node)]


@pytest.mark.django_db
@pytest.mark.parametrize("model", MODELS)
class TestDissolve:
    def test_promotes_keep_and_deletes_rest(self, model):
        root, node_a, node_x, node_b, node_y, node_z, node_y1 = build_chapter(model)

        outcome = model.objects.dissolve(node_x, keep=[node_y.pk])

        assert children_descs(model, root) == ["A", "Y", "B"]
        # Y keeps its identity and its own subtree
        assert model.objects.filter(pk=node_y.pk).exists()
        assert children_descs(model, model.objects.get(pk=node_y.pk)) == ["Y1"]
        # the chapter and the discarded clause are really gone
        assert not model.objects.filter(pk__in=[node_x.pk, node_z.pk]).exists()

        assert outcome.applied is True
        assert outcome.replayed is False
        assert outcome.node_pk == node_x.pk
        assert outcome.parent_pk == root.pk
        assert outcome.node_position == 2
        assert outcome.promoted == [PromotedItem(pk=node_y.pk, position=2)]
        assert outcome.deleted == [node_x.pk, node_z.pk]
        assert outcome.siblings_before == [node_a.pk, node_x.pk, node_b.pk]
        assert outcome.siblings_after == [node_a.pk, node_y.pk, node_b.pk]

    def test_delete_still_removes_whole_branch(self, model):
        root, _, node_x, _, node_y, node_z, node_y1 = build_chapter(model)

        model.objects.filter(pk=node_x.pk).delete()

        assert children_descs(model, root) == ["A", "B"]
        assert not model.objects.filter(pk__in=[node_x.pk, node_y.pk, node_z.pk, node_y1.pk]).exists()

    def test_nested_keep_moves_with_its_ancestor(self, model):
        root, node_a, node_x, node_b, node_y, node_z, node_y1 = build_chapter(model)

        outcome = model.objects.dissolve(node_x, keep=[node_y.pk, node_y1.pk])

        # Y1 is not promoted as a separate sibling: it moves along with Y
        assert outcome.promoted == [PromotedItem(pk=node_y.pk, position=2)]
        assert outcome.deleted == [node_x.pk, node_z.pk]
        assert children_descs(model, root) == ["A", "Y", "B"]
        assert children_descs(model, model.objects.get(pk=node_y.pk)) == ["Y1"]

    def test_multiple_keeps_follow_original_relative_order(self, model):
        root = model.objects.add_root({"desc": "R"})
        model.objects.add_child(root, {"desc": "A"})
        node_x = model.objects.add_child(root, {"desc": "X"})
        model.objects.add_child(root, {"desc": "B"})
        node_p = model.objects.add_child(node_x, {"desc": "P"})
        node_q = model.objects.add_child(node_p, {"desc": "Q"})
        node_s = model.objects.add_child(node_x, {"desc": "S"})

        # the argument order does not matter, the in-chapter order does
        outcome = model.objects.dissolve(node_x, keep=[node_s.pk, node_q.pk])

        assert [item.pk for item in outcome.promoted] == [node_q.pk, node_s.pk]
        assert [item.position for item in outcome.promoted] == [2, 3]
        assert children_descs(model, root) == ["A", "Q", "S", "B"]
        assert outcome.deleted == [node_x.pk, node_p.pk]

    def test_keep_covering_another_keep_is_not_moved_twice(self, model):
        root = model.objects.add_root({"desc": "R"})
        node_x = model.objects.add_child(root, {"desc": "X"})
        node_p = model.objects.add_child(node_x, {"desc": "P"})
        node_q = model.objects.add_child(node_p, {"desc": "Q"})
        node_s = model.objects.add_child(node_x, {"desc": "S"})

        outcome = model.objects.dissolve(node_x, keep=[node_p.pk, node_q.pk, node_s.pk])

        assert [item.pk for item in outcome.promoted] == [node_p.pk, node_s.pk]
        assert children_descs(model, root) == ["P", "S"]
        assert children_descs(model, model.objects.get(pk=node_p.pk)) == ["Q"]

    def test_empty_keep_deletes_everything(self, model):
        root, _, node_x, _, node_y, node_z, node_y1 = build_chapter(model)

        outcome = model.objects.dissolve(node_x)

        assert children_descs(model, root) == ["A", "B"]
        assert outcome.promoted == []
        assert outcome.deleted == [node_x.pk, node_y.pk, node_y1.pk, node_z.pk]

    def test_dissolve_root_node(self, model):
        node_x = model.objects.add_root({"desc": "X"})
        node_y = model.objects.add_child(node_x, {"desc": "Y"})
        model.objects.add_child(node_x, {"desc": "Z"})
        other_root = model.objects.add_root({"desc": "R2"})

        outcome = model.objects.dissolve(node_x, keep=[node_y.pk])

        assert outcome.parent_pk is None
        assert outcome.node_position == 1
        assert [root.desc for root in model.objects.get_root_nodes()] == ["Y", "R2"]
        assert outcome.siblings_after == [node_y.pk, other_root.pk]

    def test_dry_run_preview_changes_nothing(self, model):
        root, node_a, node_x, node_b, node_y, node_z, _ = build_chapter(model)

        outcome = model.objects.dissolve(node_x, keep=[node_y.pk], request_id="REQ-PREVIEW", dry_run=True)

        assert outcome.applied is False
        assert outcome.replayed is False
        assert outcome.node_position == 2
        assert outcome.promoted == [PromotedItem(pk=node_y.pk, position=2)]
        assert outcome.deleted == [node_x.pk, node_z.pk]
        assert outcome.siblings_before == [node_a.pk, node_x.pk, node_b.pk]
        assert outcome.siblings_after == [node_a.pk, node_y.pk, node_b.pk]
        assert children_descs(model, root) == ["A", "X", "B"]
        assert not DissolveRecord.objects.filter(request_id="REQ-PREVIEW").exists()

    def test_preview_after_apply_replays_stored_preview(self, model):
        root, node_a, node_x, node_b, node_y, node_z, _ = build_chapter(model)
        preview = model.objects.dissolve(node_x, keep=[node_y.pk], request_id="REQ-1", dry_run=True)

        applied = model.objects.dissolve(node_x, keep=[node_y.pk], request_id="REQ-1")
        assert applied.applied is True
        assert applied.replayed is False
        # the confirmed preview matches the applied outcome
        assert preview.promoted == applied.promoted
        assert preview.deleted == applied.deleted
        assert preview.siblings_after == applied.siblings_after

        # a later preview of the same request replays the stored decision
        replay = model.objects.dissolve(node_x, keep=[node_y.pk], request_id="REQ-1", dry_run=True)
        assert replay.replayed is True
        assert replay.applied is True
        assert replay.node_pk == node_x.pk
        assert replay.promoted == applied.promoted
        assert replay.deleted == applied.deleted
        # the parent survived, so the kept order can still be reviewed
        assert children_descs(model, root) == ["A", "Y", "B"]
        fresh_root = model.objects.get(pk=root.pk)
        assert replay.siblings_after == [node.pk for node in model.objects.get_children(fresh_root)]

    def test_repeated_request_returns_original_decision(self, model):
        root, _, node_x, _, node_y, _, _ = build_chapter(model)

        first = model.objects.dissolve(node_x, keep=[node_y.pk], request_id="REQ-2")
        second = model.objects.dissolve(node_x, keep=[node_y.pk], request_id="REQ-2")

        assert second.replayed is True
        assert second.node_pk == first.node_pk
        assert second.promoted == first.promoted
        assert second.deleted == first.deleted
        assert children_descs(model, root) == ["A", "Y", "B"]
        assert DissolveRecord.objects.filter(request_id="REQ-2").count() == 1

    def test_sibling_changes_between_preview_and_apply(self, model):
        root, node_a, node_x, node_b, node_y, _, _ = build_chapter(model)
        preview = model.objects.dissolve(node_x, keep=[node_y.pk], dry_run=True)
        assert preview.node_position == 2

        # another update removes the preceding sibling before we apply
        model.objects.filter(pk=node_a.pk).delete()
        outcome = model.objects.dissolve(node_x, keep=[node_y.pk])

        assert outcome.node_position == 1
        assert outcome.promoted == [PromotedItem(pk=node_y.pk, position=1)]
        assert outcome.siblings_after == [node_y.pk, node_b.pk]
        assert children_descs(model, root) == ["Y", "B"]

    def test_keep_must_be_descendants(self, model):
        root, _, node_x, _, node_y, _, _ = build_chapter(model)

        with pytest.raises(InvalidKeep):
            model.objects.dissolve(node_x, keep=[node_x.pk])
        with pytest.raises(InvalidKeep):
            model.objects.dissolve(node_x, keep=[root.pk])
        with pytest.raises(InvalidKeep):
            model.objects.dissolve(node_x, keep=[node_y.pk, root.pk])
        # nothing was applied
        assert children_descs(model, root) == ["A", "X", "B"]

    def test_keep_accepts_node_instances(self, model):
        root, _, node_x, _, node_y, _, _ = build_chapter(model)

        model.objects.dissolve(node_x, keep=[node_y])

        assert children_descs(model, root) == ["A", "Y", "B"]


@pytest.mark.django_db
class TestDissolveRollback:
    def test_protected_discard_rolls_back_everything(self):
        root, node_a, node_x, node_b, node_y, node_z, node_y1 = build_chapter(MP_TestNode)
        MP_TestNodeProtectedDep.objects.create(node=node_z)

        with pytest.raises(ProtectedError):
            MP_TestNode.objects.dissolve(node_x, keep=[node_y.pk], request_id="REQ-PROT")

        # no half-applied state: planned moves were rolled back too
        assert children_descs(MP_TestNode, root) == ["A", "X", "B"]
        assert children_descs(MP_TestNode, MP_TestNode.objects.get(pk=node_x.pk)) == ["Y", "Z"]
        assert children_descs(MP_TestNode, MP_TestNode.objects.get(pk=node_y.pk)) == ["Y1"]
        # the request provably did not take effect
        assert not DissolveRecord.objects.filter(request_id="REQ-PROT").exists()

        # once the business rule is satisfied the same request can be applied
        MP_TestNodeProtectedDep.objects.all().delete()
        outcome = MP_TestNode.objects.dissolve(node_x, keep=[node_y.pk], request_id="REQ-PROT")
        assert outcome.applied is True
        assert outcome.replayed is False
        assert children_descs(MP_TestNode, root) == ["A", "Y", "B"]

    def test_protected_keep_can_still_be_promoted(self):
        root, _, node_x, _, node_y, _, _ = build_chapter(MP_TestNode)
        MP_TestNodeProtectedDep.objects.create(node=node_y)

        outcome = MP_TestNode.objects.dissolve(node_x, keep=[node_y.pk])

        assert children_descs(MP_TestNode, root) == ["A", "Y", "B"]
        assert MP_TestNodeProtectedDep.objects.filter(node_id=node_y.pk).exists()


@pytest.mark.django_db
class TestDissolveMisc:
    def test_sorted_models_are_rejected(self):
        root = MP_TestNodeSorted.objects.add_root({"desc": "R", "val1": 1, "val2": 1})
        node_x = MP_TestNodeSorted.objects.add_child(root, {"desc": "X", "val1": 1, "val2": 2})

        with pytest.raises(InvalidPosition):
            MP_TestNodeSorted.objects.dissolve(node_x)

    def test_uuid_primary_keys_survive_replay(self):
        root, _, node_x, _, node_y, node_z, _ = build_chapter(MP_TestNodeUuid)

        applied = MP_TestNodeUuid.objects.dissolve(node_x, keep=[node_y.pk], request_id="REQ-UUID")
        replay = MP_TestNodeUuid.objects.dissolve(node_x, keep=[node_y.pk], request_id="REQ-UUID")

        assert replay.replayed is True
        assert replay.node_pk == node_x.pk
        assert replay.promoted == applied.promoted
        assert replay.deleted == [node_x.pk, node_z.pk]
        assert replay.siblings_after == applied.siblings_after

    def test_request_id_bound_to_one_model(self):
        _, _, node_x, _, node_y, _, _ = build_chapter(MP_TestNode)
        MP_TestNode.objects.dissolve(node_x, keep=[node_y.pk], request_id="REQ-X")

        _, _, ns_x, _, ns_y, _, _ = build_chapter(NS_TestNode)
        with pytest.raises(ValueError):
            NS_TestNode.objects.dissolve(ns_x, keep=[ns_y.pk], request_id="REQ-X")
