"""Dissolve a node, promoting selected descendants into its place.

This module implements the "remove a chapter but keep effective clauses"
operation: selected descendants of a node are promoted to the node's
position among its siblings, while the node itself and every remaining
descendant are deleted. The regular ``delete()`` API is untouched and
keeps removing the whole branch; callers explicitly opt into the new
behaviour through :meth:`treebeard.models.NodeManager.dissolve`.
"""

from dataclasses import dataclass, field
from typing import Any

from django.db import models

from treebeard.exceptions import InvalidKeep


@dataclass
class PromotedItem:
    """A kept descendant promoted to the dissolved node's sibling level."""

    pk: Any
    #: 1-based position among the siblings after the dissolve
    position: int


@dataclass
class DissolveOutcome:
    """
    The modification order produced by a dissolve operation.

    The same structure is returned by previews (``dry_run=True``), by the
    operation that applies the changes and by replays of an already
    completed request, so a confirmed preview stays reviewable afterwards.
    """

    #: Business request id this outcome belongs to (if any)
    request_id: str | None
    #: ``app_label.ModelName`` of the dissolved node
    model: str
    #: Primary key of the dissolved node
    node_pk: Any
    #: Primary key of the dissolved node's parent (``None`` for root nodes)
    parent_pk: Any
    #: 1-based position the dissolved node held among its siblings
    node_position: int
    #: Kept nodes, in their new sibling order (:class:`PromotedItem`)
    promoted: list = field(default_factory=list)
    #: Primary keys actually deleted (the node itself first, then every
    #: discarded descendant in depth-first order)
    deleted: list = field(default_factory=list)
    #: Ordered primary keys of the sibling group before the dissolve
    siblings_before: list = field(default_factory=list)
    #: Ordered primary keys of the sibling group after the dissolve
    siblings_after: list = field(default_factory=list)
    #: Whether the changes were written to the database
    applied: bool = False
    #: Whether this outcome was replayed from a stored modification order
    #: instead of being computed and applied by the current call
    replayed: bool = False

    def to_json(self):
        """Returns a JSON-serializable copy of this outcome."""

        def pk_to_json(value):
            return None if value is None else str(value)

        return {
            "request_id": self.request_id,
            "model": self.model,
            "node_pk": pk_to_json(self.node_pk),
            "parent_pk": pk_to_json(self.parent_pk),
            "node_position": self.node_position,
            "promoted": [{"pk": pk_to_json(item.pk), "position": item.position} for item in self.promoted],
            "deleted": [pk_to_json(pk) for pk in self.deleted],
            "siblings_before": [pk_to_json(pk) for pk in self.siblings_before],
            "siblings_after": [pk_to_json(pk) for pk in self.siblings_after],
            "applied": self.applied,
        }

    @classmethod
    def from_json(cls, model, data, replayed=False):
        """Rebuilds an outcome from its stored JSON representation."""

        pk_field = model._meta.pk

        def pk_from_json(value):
            return None if value is None else pk_field.to_python(value)

        return cls(
            request_id=data["request_id"],
            model=data["model"],
            node_pk=pk_from_json(data["node_pk"]),
            parent_pk=pk_from_json(data["parent_pk"]),
            node_position=data["node_position"],
            promoted=[
                PromotedItem(pk=pk_from_json(item["pk"]), position=item["position"]) for item in data["promoted"]
            ],
            deleted=[pk_from_json(pk) for pk in data["deleted"]],
            siblings_before=[pk_from_json(pk) for pk in data["siblings_before"]],
            siblings_after=[pk_from_json(pk) for pk in data["siblings_after"]],
            applied=data["applied"],
            replayed=replayed,
        )


class DissolveRecord(models.Model):
    """
    Persistent modification order left by an applied dissolve operation.

    The record is created in the same transaction as the tree changes, so
    its existence proves that the request actually took effect: if the
    transaction is rolled back (for example because a discarded node is
    protected by business rules) no record survives either.
    """

    request_id = models.CharField(max_length=255, unique=True)
    node_model = models.CharField(max_length=255)
    outcome = models.JSONField()
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ("-created_at",)

    def __str__(self):
        return f"DissolveRecord({self.request_id})"


def build_dissolve_outcome(manager, node, keep, request_id=None, applied=False):
    """
    Computes the :class:`DissolveOutcome` for dissolving ``node`` while
    promoting the descendants listed in ``keep``.

    Kept nodes that are themselves descendants of another kept node are
    not promoted separately: they move along with their kept ancestor.
    The remaining kept nodes are planned in their original relative order
    inside the dissolved branch (depth-first).
    """
    model = manager.model
    pk_field = model._meta.pk

    keep_pks = []
    for item in keep:
        pk = pk_field.to_python(getattr(item, "pk", item))
        if pk not in keep_pks:
            keep_pks.append(pk)

    subtree = list(manager.get_tree(node))
    subtree_pks = {item.pk for item in subtree}
    if node.pk in keep_pks:
        raise InvalidKeep("The dissolved node cannot be part of the keep list.")
    unknown = [pk for pk in keep_pks if pk not in subtree_pks]
    if unknown:
        raise InvalidKeep(f"Keep list entries are not descendants of node {node.pk}: {unknown}")
    keep_set = set(keep_pks)

    promoted = []
    deleted = []
    skip_depth = None
    for item in subtree:
        if item.pk == node.pk:
            deleted.append(item.pk)
            continue
        depth = item.get_depth()
        if skip_depth is not None and depth > skip_depth:
            # Descendant of a kept node: it moves along with its ancestor
            continue
        skip_depth = None
        if item.pk in keep_set:
            promoted.append(item)
            skip_depth = depth
        else:
            deleted.append(item.pk)

    siblings = list(manager.get_siblings(node))
    siblings_before = [sibling.pk for sibling in siblings]
    node_index = siblings_before.index(node.pk)
    node_position = node_index + 1
    parent = manager.get_parent(node)

    promoted_items = [
        PromotedItem(pk=item.pk, position=node_position + index) for index, item in enumerate(promoted)
    ]
    siblings_after = (
        siblings_before[:node_index] + [item.pk for item in promoted] + siblings_before[node_index + 1 :]
    )

    return DissolveOutcome(
        request_id=request_id,
        model=model._meta.label,
        node_pk=node.pk,
        parent_pk=parent.pk if parent is not None else None,
        node_position=node_position,
        promoted=promoted_items,
        deleted=deleted,
        siblings_before=siblings_before,
        siblings_after=siblings_after,
        applied=applied,
    )
