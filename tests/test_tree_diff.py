"""Tests for the stable, permanent-id based tree diff in :mod:`treebeard.diff`."""

import pytest

from treebeard.diff import ChangeKind, diff_dumps, flatten_dump
from treebeard.exceptions import DuplicatePermanentId


def node(ref, name=None, children=None):
    data = {"ref": ref, "name": name if name is not None else ref}
    entry = {"data": data}
    if children:
        entry["children"] = children
    return entry


def tree(*children):
    return [node("R", "R", list(children))]


def kinds(diff):
    return {change.id: [kind.value for kind in change.kinds] for change in diff.changes}


def base_tree():
    # R with A then B, where B has a child S
    return tree(
        node("A"),
        node("B", children=[node("S")]),
    )


class TestStableInsertion:
    def test_front_insert_only_reports_the_new_node(self):
        new = tree(
            node("X"),
            node("A"),
            node("B", children=[node("S")]),
        )
        diff = diff_dumps(base_tree(), new)
        assert diff.changed_ids() == ["X"]
        assert kinds(diff)["X"] == ["added"]

    def test_inserted_node_keeps_relative_position(self):
        new = tree(
            node("X"),
            node("A"),
            node("B", children=[node("S")]),
        )
        diff = diff_dumps(base_tree(), new)
        position = diff.by_id()["X"].new_position
        assert position.parent == "R"
        assert position.previous is None
        assert position.next == "A"

    def test_existing_nodes_are_not_seen_as_moved_or_deleted(self):
        new = tree(
            node("X"),
            node("A"),
            node("B", children=[node("S")]),
        )
        diff = diff_dumps(base_tree(), new)
        for unchanged in ("A", "B", "S", "R"):
            assert unchanged not in diff.changed_ids()
            assert unchanged in diff.comparable_ids

    def test_insert_between_siblings_uses_neighbours(self):
        new = tree(
            node("A"),
            node("X"),
            node("B", children=[node("S")]),
        )
        diff = diff_dumps(base_tree(), new)
        position = diff.by_id()["X"].new_position
        assert position.previous == "A"
        assert position.next == "B"
        assert diff.changed_ids() == ["X"]


class TestSubtreeMove:
    def test_moving_b_reports_parent_change_only_for_b(self):
        new = tree(node("A", children=[node("B", children=[node("S")])]))
        diff = diff_dumps(base_tree(), new)
        report = diff.by_id()
        assert report["B"].kinds == [ChangeKind.PARENT_CHANGED]
        assert report["B"].old_position.parent == "R"
        assert report["B"].new_position.parent == "A"

    def test_child_s_is_carried_not_independently_moved(self):
        new = tree(node("A", children=[node("B", children=[node("S")])]))
        diff = diff_dumps(base_tree(), new)
        report = diff.by_id()
        assert report["S"].kinds == [ChangeKind.CARRIED]
        assert report["S"].carried_by == "B"
        assert ChangeKind.PARENT_CHANGED not in report["S"].kinds


class TestAttributes:
    def test_rename_with_stable_id_is_an_attribute_change(self):
        new = tree(
            node("A"),
            node("B", name="B-new", children=[node("S")]),
        )
        diff = diff_dumps(base_tree(), new)
        report = diff.by_id()
        assert report["B"].kinds == [ChangeKind.ATTRIBUTES]
        assert report["B"].changed_fields == {"name": {"old": "B", "new": "B-new"}}
        assert "B" in diff.comparable_ids

    def test_no_change_reports_nothing(self):
        diff = diff_dumps(base_tree(), base_tree())
        assert diff.changed_ids() == []


class TestReordering:
    def test_swapped_siblings_are_reordered_and_flagged(self):
        new = tree(
            node("B", children=[node("S")]),
            node("A"),
        )
        diff = diff_dumps(base_tree(), new)
        report = diff.by_id()
        assert ChangeKind.REORDERED in report["A"].kinds
        assert ChangeKind.REORDERED in report["B"].kinds
        assert report["A"].needs_review

    def test_index_shift_from_insertion_is_not_a_reorder(self):
        new = tree(
            node("X"),
            node("A"),
            node("B", children=[node("S")]),
        )
        diff = diff_dumps(base_tree(), new)
        for change in diff.changes:
            assert ChangeKind.REORDERED not in change.kinds

    def test_unambiguous_move_keeps_stationary_siblings_clean(self):
        # A B C D -> A C D B: B clearly moved; A stays stationary
        old = tree(node("A"), node("B"), node("C"), node("D"))
        new = tree(node("A"), node("C"), node("D"), node("B"))
        diff = diff_dumps(old, new)
        report = diff.by_id()
        assert "A" not in diff.changed_ids()
        assert ChangeKind.REORDERED in report["B"].kinds

    def test_parallel_ambiguous_revision_needs_review(self):
        # B is moved to the front while X is inserted where B used to be.
        old = tree(node("A"), node("B"), node("C"))
        new = tree(node("B"), node("X"), node("A"), node("C"))
        diff = diff_dumps(old, new)
        report = diff.by_id()
        assert report["X"].kinds == [ChangeKind.ADDED]
        assert any(
            ChangeKind.REORDERED in entry.kinds and entry.needs_review
            for entry in report.values()
        )
        assert diff.needs_review


class TestRemoval:
    def test_genuine_removal(self):
        new = tree(node("B", children=[node("S")]))
        diff = diff_dumps(base_tree(), new)
        report = diff.by_id()
        assert report["A"].kinds == [ChangeKind.REMOVED]
        assert report["A"].old_position.parent == "R"


class TestConflicts:
    def test_duplicate_id_in_old_dump_is_refused(self):
        broken = tree(node("A"), node("A"))
        with pytest.raises(DuplicatePermanentId) as exc:
            diff_dumps(broken, base_tree())
        assert exc.value.permanent_id == "A"
        assert exc.value.side == "old"

    def test_duplicate_id_in_new_dump_is_refused(self):
        broken = tree(node("A"), node("A"))
        with pytest.raises(DuplicatePermanentId) as exc:
            diff_dumps(base_tree(), broken)
        assert exc.value.side == "new"

    def test_duplicate_ids_in_different_branches_still_conflict(self):
        broken = tree(
            node("A", children=[node("Z")]),
            node("B", children=[node("Z")]),
        )
        with pytest.raises(DuplicatePermanentId):
            diff_dumps(broken, base_tree())


class TestMissingPermanentIds:
    def test_unkeyed_nodes_are_listed_with_limited_checks(self):
        old = tree(node("A"), {"data": {"name": "ghost"}})
        new = tree(node("A", name="A2"))
        diff = diff_dumps(old, new)
        assert diff.needs_review
        assert len(diff.unkeyed) == 1
        assert diff.unkeyed[0]["side"] == "old"
        assert any("ref" in warning for warning in diff.warnings)
        # Keyed nodes can still be diffed normally.
        assert diff.by_id()["A"].kinds == [ChangeKind.ATTRIBUTES]

    def test_custom_id_field(self):
        old = [{"data": {"clause": "R"}, "children": [{"data": {"clause": "A"}}]}]
        new = [
            {
                "data": {"clause": "R"},
                "children": [{"data": {"clause": "X"}}, {"data": {"clause": "A"}}],
            }
        ]
        diff = diff_dumps(old, new, id_field="clause")
        assert diff.id_field == "clause"
        assert diff.changed_ids() == ["X"]

    def test_keyed_node_under_unkeyed_parent_flags_review(self):
        old = [{"data": {"ref": "R"}, "children": [{"data": {"name": "p", "ref": None}, "children": [node("A")]}]}]
        new = [{"data": {"ref": "R"}, "children": [{"data": {"name": "p2", "ref": None}, "children": [node("A")]}]}]
        diff = diff_dumps(old, new)
        assert diff.needs_review
        assert any(item["side"] == "old" for item in diff.unkeyed)
        # The keyed child is still matched; nothing is falsely removed.
        assert "A" not in diff.changed_ids()


class TestRootMismatch:
    def test_different_roots_mark_subtrees_uncomparable(self):
        old = [node("R1", children=[node("A")])]
        new = [node("R2", children=[node("A")])]
        diff = diff_dumps(old, new)
        assert {item["id"] for item in diff.unmatched_roots} == {"R1", "R2"}
        report = diff.by_id()
        assert report["A"].kinds == [ChangeKind.UNCOMPARABLE]
        assert report["R1"].kinds == [ChangeKind.UNCOMPARABLE]
        assert report["R2"].kinds == [ChangeKind.UNCOMPARABLE]
        assert diff.needs_review

    def test_shared_root_still_compares_other_branches(self):
        old = [node("R1", children=[node("A")]), node("R2", children=[node("B")])]
        new = [
            node("R1", children=[node("A"), node("X")]),
            node("R3", children=[node("C")]),
        ]
        diff = diff_dumps(old, new)
        report = diff.by_id()
        assert report["X"].kinds == [ChangeKind.ADDED]
        assert report["B"].kinds == [ChangeKind.UNCOMPARABLE]
        assert report["R3"].kinds == [ChangeKind.UNCOMPARABLE]
        assert "A" not in diff.changed_ids()


class TestSnapshotPaths:
    def test_original_snapshot_paths_remain_queryable(self):
        new = tree(node("A", children=[node("B", children=[node("S")])]))
        diff = diff_dumps(base_tree(), new)
        assert diff.paths["old"]["S"] == ["R", "B", "S"]
        assert diff.paths["new"]["S"] == ["R", "A", "B", "S"]

    def test_flatten_does_not_mutate_input(self):
        original = base_tree()
        snapshot = repr(original)
        flatten_dump(original, "ref", "old")
        assert repr(original) == snapshot


class TestSerialization:
    def test_to_dict_is_json_friendly(self):
        diff = diff_dumps(base_tree(), tree(node("X"), node("A"), node("B", children=[node("S")])))
        payload = diff.to_dict()
        assert payload["changes"][0]["kinds"] == ["added"]
        assert "paths" in payload and "old" in payload["paths"]
