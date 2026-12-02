import pytest

from tests import models


@pytest.fixture(params=[models.AL_TestNode, models.MP_TestNode, models.NS_TestNode])
def coverage_model(request):
    return request.param


def build_tree(model):
    manager = model.objects
    a = manager.add_root(create_kwargs={"desc": "A"})
    b = manager.add_child(a, create_kwargs={"desc": "B"})
    manager.add_child(b, create_kwargs={"desc": "C"})
    d = manager.add_child(b, create_kwargs={"desc": "D"})
    manager.add_child(d, create_kwargs={"desc": "E"})
    return a, b, d


def disposition_policy(node):
    return {"B": "closed", "D": "reopen"}.get(node.desc, "inherit")


def labels(nodes):
    return [node.desc for node in nodes]


@pytest.mark.django_db
def test_effective_members_explain_inherited_closure(coverage_model):
    a, _, _ = build_tree(coverage_model)
    a = coverage_model.objects.get(pk=a.pk)

    assert labels(coverage_model.objects.get_descendants(a)) == ["B", "C", "D", "E"]
    assert labels(coverage_model.objects.get_descendants(a, policy=disposition_policy)) == ["D", "E"]
    assert coverage_model.objects.get_descendant_count(a) == 4
    assert coverage_model.objects.get_effective_descendant_count(a, policy=disposition_policy) == 2

    summary = coverage_model.objects.get_descendant_summary(a, policy=disposition_policy)
    reasons = {entry["node"].desc: entry for entry in summary["entries"]}
    assert reasons["B"]["reason"] == "explicit_closed"
    assert reasons["C"]["reason"] == "inherited_closed"
    assert reasons["C"]["source"].desc == "B"
    assert reasons["D"]["reason"] == "reopen"
    assert reasons["E"]["reason"] == "inherited_reopen"
    assert reasons["E"]["source"].desc == "D"


@pytest.mark.django_db
def test_effective_group_counts_do_not_merge_adjacent_roots(coverage_model):
    a, _, d = build_tree(coverage_model)
    x = coverage_model.objects.add_root(create_kwargs={"desc": "X"})
    coverage_model.objects.add_child(x, create_kwargs={"desc": "X1"})

    group = coverage_model.objects.get_effective_descendants_group_count(policy=disposition_policy)
    by_label = {node.desc: node for node in group}
    assert by_label["A"].effective_descendants_count == 2
    assert by_label["A"].physical_descendants_count == 4
    assert labels(by_label["A"].effective_members) == ["D", "E"]
    assert labels(by_label["A"].effective_inherited_closed_nodes) == ["C"]
    assert by_label["X"].effective_descendants_count == 1

    shallow = coverage_model.objects.get_effective_descendants_group_count(
        max_depth=1,
        policy=disposition_policy,
    )
    shallow_by_label = {node.desc: node for node in shallow}
    assert shallow_by_label["A"].effective_descendants_count == 0
    assert shallow_by_label["X"].effective_descendants_count == 1

    total = coverage_model.objects.get_effective_scope_summary(policy=disposition_policy)
    assert total["count"] == sum(root["count"] for root in total["roots"])


@pytest.mark.django_db
def test_effective_count_rechecks_after_move(coverage_model):
    a, b, _ = build_tree(coverage_model)
    other = coverage_model.objects.add_root(create_kwargs={"desc": "R"})

    assert coverage_model.objects.get_effective_descendant_count(a, policy=disposition_policy) == 2
    coverage_model.objects.move(b, other, "last-child")

    assert coverage_model.objects.get_effective_descendant_count(a, policy=disposition_policy) == 0
    assert coverage_model.objects.get_effective_descendant_count(other, policy=disposition_policy) == 2


@pytest.mark.django_db
def test_nearer_close_overrides_farther_reopen(coverage_model):
    manager = coverage_model.objects
    a = manager.add_root(create_kwargs={"desc": "A"})
    b = manager.add_child(a, create_kwargs={"desc": "B"})
    c = manager.add_child(b, create_kwargs={"desc": "C"})
    manager.add_child(c, create_kwargs={"desc": "D"})

    def policy(node):
        return {"B": "reopen", "C": "closed"}.get(node.desc, "inherit")

    summary = manager.get_descendant_summary(a, policy=policy)
    assert summary["count"] == 1
    assert labels(summary["members"]) == ["B"]
    reasons = {entry["node"].desc: entry["reason"] for entry in summary["entries"]}
    assert reasons["C"] == "explicit_closed"
    assert reasons["D"] == "inherited_closed"
