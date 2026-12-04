import pytest

from tests import models
from treebeard.exceptions import InvalidMoveToDescendant, InvalidPosition

pytestmark = pytest.mark.django_db


@pytest.fixture
def mp_tree():
    a = models.MP_TestNode.objects.add_root({"desc": "A"})
    b = models.MP_TestNode.objects.add_child(a, {"desc": "B"})
    c = models.MP_TestNode.objects.add_root({"desc": "C"})
    return a, b, c


def tree_data(model):
    return list(model.objects.values_list("pk", "path", "depth", "numchild", "desc").order_by("path"))


def test_bulk_move_uses_final_relationships(mp_tree):
    a, b, c = mp_tree
    result = models.MP_TestNode.objects.bulk_move(
        [
            (a, b, "last-child"),
            (b, c, "last-child"),
        ]
    )

    assert result.committed
    assert result.retryable is False
    assert [item.proposal for item in result] == [0, 1]
    assert [item.success for item in result] == [True, True]
    assert b.pk == models.MP_TestNode.objects.get(desc="B").pk
    assert a.pk == models.MP_TestNode.objects.get(desc="A").pk
    assert models.MP_TestNode.objects.get_children_count(models.MP_TestNode.objects.get(desc="C")) == 1
    assert models.MP_TestNode.objects.get_children_count(models.MP_TestNode.objects.get(desc="B")) == 1
    assert models.MP_TestNode.objects.get_children_count(models.MP_TestNode.objects.get(desc="A")) == 0


def test_bulk_move_accepts_parent_pairs(mp_tree):
    a, b, c = mp_tree
    result = models.MP_TestNode.objects.bulk_move([(a, b), (b, c)])
    assert result.committed
    assert models.MP_TestNode.objects.get_children(models.MP_TestNode.objects.get(desc="C")).get().desc == "B"


def test_bulk_move_rejects_real_cycle_without_changes(mp_tree):
    a, b, _ = mp_tree
    before = tree_data(models.MP_TestNode)
    result = models.MP_TestNode.objects.bulk_move([(a, b, "last-child")])

    assert not result.committed
    assert result.retryable
    assert isinstance(result.error, InvalidMoveToDescendant)
    assert tree_data(models.MP_TestNode) == before


def test_bulk_move_is_atomic_on_locate_failure(mp_tree):
    a, b, c = mp_tree
    before = tree_data(models.MP_TestNode)
    result = models.MP_TestNode.objects.bulk_move(
        [
            (a, c, "last-child"),
            (b, 999999, "last-child"),
        ]
    )

    assert not result.committed
    assert [item.status for item in result] == ["not_applied", "failed"]
    assert tree_data(models.MP_TestNode) == before


def test_bulk_move_rejects_duplicate_destination_position(mp_tree):
    a, b, c = mp_tree
    other = models.MP_TestNode.objects.add_root({"desc": "D"})
    before = tree_data(models.MP_TestNode)
    result = models.MP_TestNode.objects.bulk_move(
        [
            (a, c, "last-child"),
            (other, c, "last-child"),
        ]
    )

    assert not result.committed
    assert isinstance(result.error, InvalidPosition)
    assert tree_data(models.MP_TestNode) == before


def test_bulk_move_rejects_stale_subtree_and_preserves_data(mp_tree):
    a, _, c = mp_tree
    stale_a = models.MP_TestNode.objects.get(pk=a.pk)
    models.MP_TestNode.objects.move(a, c, "last-child")
    before = tree_data(models.MP_TestNode)

    result = models.MP_TestNode.objects.bulk_move([(stale_a, c, "last-child")])

    assert not result.committed
    assert result.retryable
    assert tree_data(models.MP_TestNode) == before


def test_bulk_move_preserves_unmentioned_data_and_descendants(mp_tree):
    a, b, c = mp_tree
    d = models.MP_TestNode.objects.add_child(b, {"desc": "D"})
    result = models.MP_TestNode.objects.bulk_move([(b, c, "last-child")])

    assert result.committed
    assert models.MP_TestNode.objects.get(pk=b.pk).desc == "B"
    assert models.MP_TestNode.objects.get(pk=d.pk).desc == "D"
    assert models.MP_TestNode.objects.get_parent(models.MP_TestNode.objects.get(pk=d.pk)).pk == b.pk


@pytest.mark.parametrize("model", [models.MP_TestNode, models.NS_TestNode, models.AL_TestNode])
def test_bulk_move_works_for_all_tree_implementations(model):
    a = model.objects.add_root({"desc": "A"})
    b = model.objects.add_child(a, {"desc": "B"})
    c = model.objects.add_root({"desc": "C"})

    result = model.objects.bulk_move([(a, b, "last-child"), (b, c, "last-child")])

    assert result.committed
    assert model.objects.get_parent(model.objects.get(desc="A")).desc == "B"
    assert model.objects.get_parent(model.objects.get(desc="B")).desc == "C"
    assert model.objects.get_children_count(model.objects.get(desc="B")) == 1


@pytest.mark.parametrize("model", [models.MP_TestNode, models.NS_TestNode, models.AL_TestNode])
def test_bulk_move_cycle_is_atomic_for_all_tree_implementations(model):
    a = model.objects.add_root({"desc": "A"})
    b = model.objects.add_child(a, {"desc": "B"})
    before = list(model.objects.values_list("pk", "desc"))

    result = model.objects.bulk_move([(a, b)])

    assert not result.committed
    assert list(model.objects.values_list("pk", "desc")) == before


def test_bulk_move_pairs_use_sorted_child_for_ordered_models():
    a = models.MP_TestNodeSorted.objects.add_root({"desc": "A", "val1": 1, "val2": 1})
    b = models.MP_TestNodeSorted.objects.add_child(a, {"desc": "B", "val1": 2, "val2": 1})
    c = models.MP_TestNodeSorted.objects.add_root({"desc": "C", "val1": 3, "val2": 1})

    result = models.MP_TestNodeSorted.objects.bulk_move([(a, b), (b, c)])

    assert result.committed
    assert models.MP_TestNodeSorted.objects.get_parent(models.MP_TestNodeSorted.objects.get(desc="A")).desc == "B"


def test_bulk_move_mapping_and_proposal_ids(mp_tree):
    a, b, c = mp_tree
    result = models.MP_TestNode.objects.bulk_move(
        {
            10: [a.pk, b.pk, "last-child"],
            20: [b.pk, c.pk, "last-child"],
        }
    )

    assert result.committed
    assert result.by_proposal_id[10].proposal == 0
    assert result.by_proposal_id[20].proposal == 1


def test_bulk_move_rolls_back_when_subtree_moves_during_execution(monkeypatch, mp_tree):
    a, b, c = mp_tree
    d = models.MP_TestNode.objects.add_root({"desc": "D"})
    before = tree_data(models.MP_TestNode)
    original_move = models.MP_TestNode.objects.move
    raced = False

    def racing_move(node, target, pos=None):
        nonlocal raced
        if not raced:
            raced = True
            original_move(c, d, "last-child")
        return original_move(node, target, pos)

    monkeypatch.setattr(models.MP_TestNode.objects, "move", racing_move)
    result = models.MP_TestNode.objects.bulk_move(
        [
            (a, c, "last-child"),
            (b, c, "first-child"),
        ]
    )

    assert not result.committed
    assert result.retryable
    assert tree_data(models.MP_TestNode) == before
