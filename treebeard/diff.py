"""
Stable diffing of tree exports.

The tree dumps produced by ``dump_bulk`` (see
:meth:`~treebeard.models.NodeManager.dump_bulk`) describe a tree with the
materialized paths / nested-sets values that Treebeard uses internally.
Comparing two snapshots through those paths is fragile: inserting a single
sibling at the front of a list shifts the stored position of every following
node, so a naive path based comparison reports a string of spurious "moves"
and "deletions" even when most of the catalogue did not change.

The functions here identify nodes through a permanent business id declared on
every node (for example a clause number that survives re-numbering and
renaming). The raw dumps are not modified; the diff reads them and derives a
change report that distinguishes attribute edits, parent changes, genuine
sibling reorderings (as opposed to being pushed by an insertion/deletion next
to the node), additions and real removals.

Descendants of a moved node are not reported as independently moving: they
"carry" the move of their ancestor and are exposed separately so a reviewer
can explain which clauses only followed an ancestor.

When the available evidence does not uniquely determine what happened (for
example two parallel revisions produce an ambiguous sibling ordering) the
report is marked as needing review instead of guessing the smallest possible
edit.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Optional

from treebeard.exceptions import DuplicatePermanentId

__all__ = [
    "ChangeKind",
    "Position",
    "NodeChange",
    "TreeDiff",
    "flatten_dump",
    "diff_dumps",
]

# Parent id of root nodes and sentinel for nodes missing a permanent id.
ROOT_PARENT = None
NO_ID = object()


class ChangeKind(str, Enum):
    """The kind of change recorded for a single permanent id."""

    ADDED = "added"
    REMOVED = "removed"
    ATTRIBUTES = "attributes"
    PARENT_CHANGED = "parent_changed"
    REORDERED = "reordered"
    # The node itself did not move; an ancestor moved and carried it along.
    CARRIED = "carried"
    # The node sits under a root that only exists on one side of the diff.
    UNCOMPARABLE = "uncomparable"


@dataclass(frozen=True)
class Position:
    """
    Where a node sits relative to its permanent-id siblings.

    ``previous`` / ``next`` are the permanent ids of the keyed siblings that
    immediately surround the node, so a reviewer can locate a newly inserted
    node without relying on positional indexes that shift on every edit.
    """

    parent: Any
    index: int
    previous: Any
    next: Any

    def to_dict(self) -> dict[str, Any]:
        return {
            "parent": self.parent,
            "index": self.index,
            "previous": self.previous,
            "next": self.next,
        }


@dataclass
class NodeChange:
    """A single entry of a :class:`TreeDiff` report."""

    id: Any
    kinds: list[ChangeKind] = field(default_factory=list)
    old_position: Optional[Position] = None
    new_position: Optional[Position] = None
    changed_fields: dict[str, dict[str, Any]] = field(default_factory=dict)
    # Permanent id of the ancestor whose move carried this node, if any.
    carried_by: Any = None
    # Set when the evidence is ambiguous and a human must confirm the entry.
    needs_review: bool = False
    # Human readable reasons explaining needs_review / the entry.
    reasons: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "kinds": [kind.value for kind in self.kinds],
            "old_position": self.old_position.to_dict() if self.old_position else None,
            "new_position": self.new_position.to_dict() if self.new_position else None,
            "changed_fields": self.changed_fields,
            "carried_by": self.carried_by,
            "needs_review": self.needs_review,
            "reasons": list(self.reasons),
        }


@dataclass
class TreeDiff:
    """
    The result of diffing two dumps.

    The report is keyed by the business-declared permanent id, so the view
    layer can locate every entry by the original clause number.
    """

    id_field: str
    changes: list[NodeChange]
    # Permanent ids that the diff was able to match on both sides.
    comparable_ids: list[Any]
    # Nodes without a permanent id; only structural presence can be checked.
    unkeyed: list[dict[str, Any]]
    # Roots that only exist on one side; their subtrees cannot be compared.
    unmatched_roots: list[dict[str, Any]]
    needs_review: bool
    warnings: list[str]
    # Snapshot path of every keyed node on each side, keyed by permanent id.
    paths: dict[str, dict[Any, list[Any]]]

    def by_id(self) -> dict[Any, NodeChange]:
        """Return the change entries indexed by permanent id."""
        return {change.id: change for change in self.changes}

    def changed_ids(self) -> list[Any]:
        """Permanent ids that have at least one concrete change."""
        return [change.id for change in self.changes if change.kinds]

    def to_dict(self) -> dict[str, Any]:
        return {
            "id_field": self.id_field,
            "needs_review": self.needs_review,
            "comparable_ids": list(self.comparable_ids),
            "warnings": list(self.warnings),
            "changes": [change.to_dict() for change in self.changes],
            "unkeyed": [dict(item) for item in self.unkeyed],
            "unmatched_roots": [dict(item) for item in self.unmatched_roots],
            "paths": {side: dict(paths) for side, paths in self.paths.items()},
        }


@dataclass
class _FlatNode:
    id: Any
    data: dict[str, Any]
    parent: Any
    index: int
    path: tuple
    has_id: bool


def _node_id(entry: dict[str, Any], id_field: str) -> tuple[bool, Any]:
    """Extract the permanent id, looking in ``data`` then at entry level."""
    data = entry.get("data", {})
    if id_field in data and data[id_field] not in (None, ""):
        return True, data[id_field]
    if id_field in entry and entry[id_field] not in (None, ""):
        return True, entry[id_field]
    return False, NO_ID


def _render_path(path: tuple) -> str:
    return "/".join(str(part) for part in path)


def flatten_dump(
    dump: list[dict[str, Any]],
    id_field: str,
    side: str,
    parent: Any = ROOT_PARENT,
    ancestry: tuple = (),
) -> list[_FlatNode]:
    """
    Flatten a nested ``dump_bulk`` export into ordered, indexed nodes.

    The original dump is left untouched. ``side`` only names the dump in
    error messages (``"old"`` / ``"new"``).
    """
    flat: list[_FlatNode] = []
    for index, entry in enumerate(dump):
        has_id, node_id = _node_id(entry, id_field)
        path = ancestry + ((node_id if has_id else f"#{index}"),)
        flat.append(
            _FlatNode(
                id=node_id,
                data=dict(entry.get("data", {})),
                parent=parent,
                index=index,
                path=path,
                has_id=has_id,
            )
        )
        children = entry.get("children")
        if children:
            flat.extend(
                flatten_dump(
                    children,
                    id_field,
                    side,
                    parent=node_id,
                    ancestry=path,
                )
            )
    _check_duplicates(flat, side)
    return flat


def _check_duplicates(flat: list[_FlatNode], side: str) -> None:
    seen: dict[Any, tuple] = {}
    for node in flat:
        if not node.has_id:
            continue
        if node.id in seen:
            raise DuplicatePermanentId(
                node.id,
                side,
                [_render_path(seen[node.id]), _render_path(node.path)],
            )
        seen[node.id] = node.path


def _index(nodes: list[_FlatNode]) -> dict[Any, _FlatNode]:
    return {node.id: node for node in nodes if node.has_id}


def _keyed_siblings(nodes: list[_FlatNode], parent: Any) -> list[Any]:
    """Permanent ids of the keyed children of ``parent``, in stored order."""
    return [node.id for node in nodes if node.parent == parent and node.has_id]


def _position(nodes: list[_FlatNode], node: _FlatNode) -> Position:
    siblings = [sibling for sibling in nodes if sibling.parent == node.parent]
    previous = next(
        (sibling.id for sibling in reversed(siblings[: node.index]) if sibling.has_id),
        None,
    )
    next_id = next(
        (sibling.id for sibling in siblings[node.index + 1 :] if sibling.has_id),
        None,
    )
    parent_id = node.parent if node.parent is not NO_ID else None
    return Position(parent=parent_id, index=node.index, previous=previous, next=next_id)


def _lcs_length(left: list[Any], right: list[Any]) -> list[list[int]]:
    """Classic prefix LCS length table between two key sequences."""
    rows = len(left)
    cols = len(right)
    table = [[0] * (cols + 1) for _ in range(rows + 1)]
    for i in range(1, rows + 1):
        for j in range(1, cols + 1):
            if left[i - 1] == right[j - 1]:
                table[i][j] = table[i - 1][j - 1] + 1
            else:
                table[i][j] = max(table[i - 1][j], table[i][j - 1])
    return table


def _lcs_ways(left: list[Any], right: list[Any], table: list[list[int]]) -> int:
    """Number of distinct LCS that realize the length stored in ``table``."""
    rows = len(left)
    cols = len(right)
    ways = [[0] * (cols + 1) for _ in range(rows + 1)]
    for i in range(rows + 1):
        ways[i][0] = 1
    for j in range(cols + 1):
        ways[0][j] = 1
    for i in range(1, rows + 1):
        for j in range(1, cols + 1):
            if left[i - 1] == right[j - 1]:
                ways[i][j] = ways[i - 1][j - 1]
            elif table[i - 1][j] > table[i][j - 1]:
                ways[i][j] = ways[i - 1][j]
            elif table[i - 1][j] < table[i][j - 1]:
                ways[i][j] = ways[i][j - 1]
            else:
                ways[i][j] = ways[i - 1][j] + ways[i][j - 1]
    return ways[rows][cols]


def _lcs_classify(
    old: list[Any], new: list[Any]
) -> tuple[set[Any], set[Any], set[Any]]:
    """
    Classify the keys shared by two sibling sequences.

    Returns ``(stationary, ambiguous, moved)``:

    - stationary keys lie on every longest common subsequence, so their
      relative order is unchanged and they were only pushed by an
      insertion/deletion beside them;
    - ambiguous keys lie on some, but not every, LCS, meaning the edit that
      explains the reorder is not unique and a reviewer must decide.

    ``moved`` keys are on no LCS, so they genuinely changed their relative
    order. Sequences are reduced to their shared keys first.
    """
    shared = [key for key in old if key in set(new)]
    if len(shared) < 2:
        return set(shared), set(), set()

    shared_new = [key for key in new if key in set(shared)]
    table = _lcs_length(shared, shared_new)
    total_ways = _lcs_ways(shared, shared_new, table)
    lcs_len = table[len(shared)][len(shared_new)]

    stationary: set[Any] = set()
    ambiguous: set[Any] = set()
    moved: set[Any] = set()
    for old_pos, key in enumerate(shared):
        new_pos = shared_new.index(key)
        prefix_len = table[old_pos][new_pos]
        suffix = _lcs_length(shared[old_pos + 1 :], shared_new[new_pos + 1 :])
        suffix_len = suffix[-1][-1]
        if prefix_len + 1 + suffix_len != lcs_len:
            moved.add(key)
            continue
        prefix_ways = (
            _lcs_ways(shared[:old_pos], shared_new[:new_pos], table)
            if prefix_len
            else 1
        )
        suffix_ways = (
            _lcs_ways(
                shared[old_pos + 1 :],
                shared_new[new_pos + 1 :],
                suffix,
            )
            if suffix_len
            else 1
        )
        participating = prefix_ways * suffix_ways
        if participating == total_ways:
            stationary.add(key)
        else:
            ambiguous.add(key)
    return stationary, ambiguous, moved


def _snapshot_paths(nodes: list[_FlatNode]) -> dict[Any, list[Any]]:
    return {
        node.id: [part for part in node.path]
        for node in nodes
        if node.has_id
    }


def _unkeyed_report(nodes: list[_FlatNode], side: str) -> list[dict[str, Any]]:
    return [
        {
            "side": side,
            "path": [part for part in node.path],
            "parent": node.parent if node.parent is not NO_ID else None,
            "index": node.index,
        }
        for node in nodes
        if not node.has_id
    ]


def _descendant_ids(node_id: Any, nodes: list[_FlatNode]) -> set[Any]:
    """Keyed descendants of ``node_id`` following stored parent links."""
    children_map: dict[Any, list[Any]] = {}
    for node in nodes:
        if node.has_id and node.parent is not NO_ID:
            children_map.setdefault(node.parent, []).append(node.id)
    result: set[Any] = set()
    stack = list(children_map.get(node_id, []))
    while stack:
        current = stack.pop()
        if current in result:
            continue
        result.add(current)
        stack.extend(children_map.get(current, []))
    return result


def _changed_fields(old: _FlatNode, new: _FlatNode, id_field: str) -> dict[str, dict[str, Any]]:
    changed: dict[str, dict[str, Any]] = {}
    keys = set(old.data) | set(new.data)
    for key in sorted(keys):
        if key == id_field:
            continue
        old_value = old.data.get(key)
        new_value = new.data.get(key)
        if old_value != new_value:
            changed[key] = {"old": old_value, "new": new_value}
    return changed


def diff_dumps(
    old_dump: list[dict[str, Any]],
    new_dump: list[dict[str, Any]],
    id_field: str = "ref",
) -> TreeDiff:
    """
    Compare two nested ``dump_bulk`` exports and return a stable
    :class:`TreeDiff` keyed by the business-declared permanent id.

    :param old_dump: the earlier tree export.
    :param new_dump: the later tree export.
    :param id_field: name of the permanent id attribute, read from each
        node's ``data`` mapping (or the entry itself as a fallback).
    :raises DuplicatePermanentId: if a permanent id occurs more than once
        within either dump. The diff is refused because node identity is
        ambiguous.
    """
    old_nodes = flatten_dump(old_dump, id_field, "old")
    new_nodes = flatten_dump(new_dump, id_field, "new")

    old_by_id = _index(old_nodes)
    new_by_id = _index(new_nodes)
    old_ids = set(old_by_id)
    new_ids = set(new_by_id)
    common = old_ids & new_ids
    added_ids = new_ids - old_ids
    removed_ids = old_ids - new_ids

    warnings: list[str] = []
    unkeyed = _unkeyed_report(old_nodes, "old") + _unkeyed_report(new_nodes, "new")
    if unkeyed:
        warnings.append(
            f"{len(unkeyed)} node(s) have no {id_field!r}; only keyed nodes can be "
            "matched across dumps, unkeyed nodes are listed but limited to presence checks."
        )

    old_roots = [node.id for node in old_nodes if node.parent == ROOT_PARENT and node.has_id]
    new_roots = [node.id for node in new_nodes if node.parent == ROOT_PARENT and node.has_id]
    unmatched_roots: list[dict[str, Any]] = []
    uncomparable: set[Any] = set()
    for root_id in old_roots:
        if root_id not in new_ids:
            unmatched_roots.append({"side": "old", "id": root_id})
            uncomparable.add(root_id)
            uncomparable.update(_descendant_ids(root_id, old_nodes))
    for root_id in new_roots:
        if root_id not in old_ids:
            unmatched_roots.append({"side": "new", "id": root_id})
            uncomparable.add(root_id)
            uncomparable.update(_descendant_ids(root_id, new_nodes))
    if unmatched_roots:
        warnings.append(
            "The dumps do not share the same root set; nodes under the listed "
            "unmatched roots cannot be compared directly."
        )

    changes: list[NodeChange] = []
    review_flags: list[str] = []

    # First pass: explicit parent changes, so carried descendants are known.
    moved_roots: set[Any] = set()
    for node_id in sorted(common, key=str):
        if node_id in uncomparable:
            continue
        old_node = old_by_id[node_id]
        new_node = new_by_id[node_id]
        if old_node.parent == new_node.parent:
            continue
        if not old_node.has_id or not new_node.has_id:
            continue
        moved_roots.add(node_id)
        reasons = []
        needs_review = False
        parent_unkeyed = old_node.parent is NO_ID or new_node.parent is NO_ID
        old_parent = old_node.parent if old_node.parent is not NO_ID else None
        new_parent = new_node.parent if new_node.parent is not NO_ID else None
        if parent_unkeyed or old_parent not in common or new_parent not in common:
            needs_review = True
            reasons.append(
                "Parent is unkeyed or only present on one side, the move intent cannot be confirmed."
            )
            review_flags.append(str(node_id))
        changes.append(
            NodeChange(
                id=node_id,
                kinds=[ChangeKind.PARENT_CHANGED],
                old_position=_position(old_nodes, old_node),
                new_position=_position(new_nodes, new_node),
                needs_review=needs_review,
                reasons=reasons,
            )
        )

    # Second pass: carried descendants (only moved because an ancestor moved).
    change_by_id = {change.id: change for change in changes}
    for moved_id in sorted(moved_roots, key=str):
        old_subtree = _descendant_ids(moved_id, old_nodes)
        new_subtree = _descendant_ids(moved_id, new_nodes)
        for descendant in sorted(old_subtree & new_subtree, key=str):
            if descendant in moved_roots:
                continue
            old_node = old_by_id[descendant]
            new_node = new_by_id[descendant]
            entry = change_by_id.get(descendant)
            carried = NodeChange(
                id=descendant,
                kinds=[ChangeKind.CARRIED],
                old_position=_position(old_nodes, old_node),
                new_position=_position(new_nodes, new_node),
                carried_by=moved_id,
            )
            if entry is None:
                changes.append(carried)
                change_by_id[descendant] = carried
            else:
                entry.kinds.append(ChangeKind.CARRIED)
                entry.carried_by = moved_id

    # Third pass: attribute changes for nodes that remained under the same parent.
    for node_id in sorted(common, key=str):
        if node_id in uncomparable:
            continue
        old_node = old_by_id[node_id]
        new_node = new_by_id[node_id]
        edited = _changed_fields(old_node, new_node, id_field)
        if not edited:
            continue
        entry = change_by_id.get(node_id)
        if entry is None:
            entry = NodeChange(
                id=node_id,
                old_position=_position(old_nodes, old_node),
                new_position=_position(new_nodes, new_node),
            )
            changes.append(entry)
            change_by_id[node_id] = entry
        entry.kinds.append(ChangeKind.ATTRIBUTES)
        entry.changed_fields = edited

    # Fourth pass: genuine sibling reordering vs index displacement.
    parents = sorted(
        {
            node.parent
            for node in old_nodes + new_nodes
            if node.has_id and node.parent is not NO_ID
        },
        key=str,
    )
    parents.append(ROOT_PARENT)
    for parent in parents:
        old_siblings = _keyed_siblings(old_nodes, parent)
        new_siblings = _keyed_siblings(new_nodes, parent)
        if old_siblings == new_siblings:
            continue
        stationary, ambiguous, moved = _lcs_classify(old_siblings, new_siblings)
        reordered = (ambiguous | moved) - moved_roots
        for node_id in sorted(reordered, key=str):
            if node_id not in common or node_id in uncomparable:
                continue
            entry = change_by_id.get(node_id)
            old_node = old_by_id[node_id]
            new_node = new_by_id[node_id]
            if entry is None:
                entry = NodeChange(
                    id=node_id,
                    old_position=_position(old_nodes, old_node),
                    new_position=_position(new_nodes, new_node),
                )
                changes.append(entry)
                change_by_id[node_id] = entry
            entry.kinds.append(ChangeKind.REORDERED)
            if node_id in ambiguous:
                entry.needs_review = True
                entry.reasons.append(
                    "Sibling order can be explained by more than one edit; "
                    "history declares one move but does not establish this revision's intent."
                )
                review_flags.append(str(node_id))

    # Fifth pass: additions, removals and uncomparable subtrees.
    for node_id in sorted(uncomparable & common, key=str):
        old_node = old_by_id.get(node_id)
        new_node = new_by_id.get(node_id)
        entry = change_by_id.get(node_id)
        if entry is not None:
            entry.kinds = [ChangeKind.UNCOMPARABLE]
        else:
            entry = NodeChange(
                id=node_id,
                kinds=[ChangeKind.UNCOMPARABLE],
                old_position=_position(old_nodes, old_node) if old_node else None,
                new_position=_position(new_nodes, new_node) if new_node else None,
            )
            changes.append(entry)
            change_by_id[node_id] = entry
        entry.needs_review = True
        entry.reasons.append("Located under a root that only exists on one side of the comparison.")
        review_flags.append(str(node_id))

    for node_id in sorted(added_ids, key=str):
        new_node = new_by_id[node_id]
        entry = NodeChange(
            id=node_id,
            kinds=[ChangeKind.ADDED],
            new_position=_position(new_nodes, new_node),
        )
        if node_id in uncomparable:
            entry.kinds = [ChangeKind.UNCOMPARABLE]
            entry.reasons.append("Only present under a root that has no counterpart in the old dump.")
        changes.append(entry)
        change_by_id[node_id] = entry

    for node_id in sorted(removed_ids, key=str):
        old_node = old_by_id[node_id]
        entry = NodeChange(
            id=node_id,
            kinds=[ChangeKind.REMOVED],
            old_position=_position(old_nodes, old_node),
        )
        if node_id in uncomparable:
            entry.kinds = [ChangeKind.UNCOMPARABLE]
            entry.reasons.append("Only present under a root that has no counterpart in the new dump.")
        changes.append(entry)
        change_by_id[node_id] = entry

    changes.sort(key=lambda change: str(change.id))
    needs_review = bool(review_flags) or bool(unmatched_roots) or bool(unkeyed)

    return TreeDiff(
        id_field=id_field,
        changes=changes,
        comparable_ids=sorted(common, key=str),
        unkeyed=unkeyed,
        unmatched_roots=unmatched_roots,
        needs_review=needs_review,
        warnings=warnings,
        paths={"old": _snapshot_paths(old_nodes), "new": _snapshot_paths(new_nodes)},
    )
