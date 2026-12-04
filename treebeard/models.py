"""Models and base API"""

import operator
import warnings
from collections.abc import Mapping
from contextlib import suppress
from functools import reduce

from django.core import checks
from django.db import models, transaction
from django.db.models import ObjectDoesNotExist
from django.db.models import Q
from django.utils.functional import cached_property

from treebeard.batch import BatchMoveResult, BatchMoveResultItem
from treebeard.deprecation import RemovedInTreebeard8Warning, get_moved_manager_classmethod, get_moved_manager_method
from treebeard.exceptions import (
    BatchMoveConflict,
    BatchMoveError as BatchMoveError,
    BatchMoveLocateError,
    InvalidMoveToDescendant,
    InvalidPosition,
    MissingNodeOrderBy,
)
from treebeard.utils import prepare_dumpdata_for_loading, save_m2m


class _BatchMoveRejected(Exception):
    def __init__(self, error, proposals=()):
        super().__init__(str(error))
        self.error = error
        self.proposals = tuple(proposals)


BulkMoveResult = BatchMoveResult


class Node(models.Model):
    """Node class"""

    # Subclasses must override this to provide the name of a field
    # that identifies the model.
    TREEBEARD_IDENTIFYING_FIELD = None
    # Fields that hold the node's position in the tree. Set by each tree class; don't override
    _TREE_FIELDS = ()
    # Fields to be excluded from MoveNodeForm. Subclasses default to their _TREE_FIELDS
    MOVENODE_FORM_EXCLUDED_FIELDS = ()
    _cached_attributes = ()

    def get_depth(self):  # pragma: no cover
        """:returns: the depth (level) of the node"""
        raise NotImplementedError

    def is_root(self):
        """:returns: True if the node is a root node (else, returns False)"""
        raise NotImplementedError

    def is_leaf(self):
        """:returns: True if the node is a leaf node (else, returns False)"""
        return not self.__class__.objects.get_children(self).exists()

    def is_sibling_of(self, node):
        """
        :returns: ``True`` if the node is a sibling of the supplied node, otherwise ``False``
        """
        return self.__class__.objects.get_siblings(self).filter(pk=node.pk).exists()

    def is_child_of(self, node):
        """
        :returns: ``True`` if the node is a child of the supplied node, otherwise ``False``
        """
        return self.__class__.objects.get_children(node).filter(pk=self.pk).exists()

    def is_descendant_of(self, node):  # pragma: no cover
        """
        :returns: ``True`` if the node is a descendant of the supplied node, otherwise ``False``
        """
        raise NotImplementedError

    @classmethod
    def add_root(cls, **kwargs):
        warnings.warn(
            f"Using {cls.__name__}.add_root() is deprecated. Use {cls.__name__}.objects.add_root() instead.",
            RemovedInTreebeard8Warning,
            stacklevel=2,
        )
        instance = kwargs.pop("instance", None)
        return cls.objects.add_root(create_kwargs=kwargs, instance=instance)

    def add_child(self, **kwargs):
        cls = self.__class__
        warnings.warn(
            f"Using {cls.__name__}.add_child() is deprecated. Use {cls.__name__}.objects.add_child(target) instead.",
            RemovedInTreebeard8Warning,
            stacklevel=2,
        )
        instance = kwargs.pop("instance", None)
        return self.__class__.objects.add_child(self, create_kwargs=kwargs, instance=instance)

    def add_sibling(self, pos=None, **kwargs):  # pragma: no cover
        cls = self.__class__
        warnings.warn(
            f"Using {cls.__name__}.add_sibling() is deprecated. Use {cls.__name__}.objects.add_sibling() instead.",
            RemovedInTreebeard8Warning,
            stacklevel=2,
        )
        instance = kwargs.pop("instance", None)
        return self.__class__.objects.add_sibling(self, pos, create_kwargs=kwargs, instance=instance)

    def move(self, target, pos=None):  # pragma: no cover
        cls = self.__class__
        warnings.warn(
            f"Using {cls.__name__}.move() is deprecated. Use {cls.__name__}.objects.move() instead.",
            RemovedInTreebeard8Warning,
            stacklevel=2,
        )
        return cls.objects.move(self, target, pos)

    def delete(self, *args, **kwargs):
        """Removes a node and all it's descendants."""
        # Call the queryset delete method, which handles deletion of descendants
        return self.__class__.objects.filter(pk=self.pk).delete(*args, **kwargs)

    delete.alters_data = True
    delete.queryset_only = True

    def _clear_cached_attributes(self):
        for attr in self._cached_attributes:
            with suppress(AttributeError):
                delattr(self, attr)

    def refresh_from_db(self, *args, **kwargs):
        super().refresh_from_db(*args, **kwargs)
        self._clear_cached_attributes()

    @classmethod
    def check(cls, **kwargs):
        errors = super().check(**kwargs)
        manager_cls = cls._default_manager.__class__
        # Raise an error if the default manager for the model doesn't subclass Treebeard's manager
        if not issubclass(manager_cls, cls._DEFAULT_TREEBEARD_MANAGER):
            errors.append(
                checks.Error(
                    f"{manager_cls.__module__}.{manager_cls.__name__} does not subclass "
                    f"{cls._DEFAULT_TREEBEARD_MANAGER.__module__}.{cls._DEFAULT_TREEBEARD_MANAGER.__name__}.",
                    obj=manager_cls,
                    id="treebeard.E001",
                )
            )
        return errors

    class Meta:
        """Abstract model."""

        abstract = True


# Deprecated class methods that have moved to the model manager. Will be removed in Treebeard 8
def _inject_moved_method_back_compat():
    moved_classmethods = [
        "load_bulk",
        "dump_bulk",
        "get_root_nodes",
        "get_first_root_node",
        "get_last_root_node",
        "find_problems",
        "fix_tree",
        "get_tree",
        "get_descendants_group_count",
        "get_annotated_list_qs",
        "get_annotated_list",
    ]

    for method in moved_classmethods:
        setattr(Node, method, get_moved_manager_classmethod(method))

    moved_methods = [
        "get_children",
        "get_children_count",
        "get_siblings",
        "get_descendants",
        "get_descendant_count",
        "get_first_child",
        "get_last_child",
        "get_first_sibling",
        "get_last_sibling",
        "get_prev_sibling",
        "get_next_sibling",
        "get_root",
        "get_parent",
        "get_ancestors",
    ]

    for method in moved_methods:
        setattr(Node, method, get_moved_manager_method(method))


_inject_moved_method_back_compat()


class NodeManager(models.Manager):
    @cached_property
    def tree_model(self):
        """
        Determine what class we should use for the
        nodes returned by its tree methods (such as get_children).

        Usually this will be trivially the same as the initial model class,
        but there are special cases when model inheritance is in use:

        * If the model extends another via multi-table inheritance, we need to
        use whichever ancestor originally implemented the tree behaviour (i.e.
        the one which defines the fields used by Treebeard). We can't use the
        subclass, because it's not guaranteed that the other nodes reachable
        from the current one will be instances of the same subclass.

        * If the model is a proxy model, the returned nodes should also use
        the proxy class.
        """
        cls = self.model
        base_class = cls._meta.get_field(cls.TREEBEARD_IDENTIFYING_FIELD).model
        if cls._meta.proxy_for_model == base_class:
            return cls

        return base_class

    def get_tree(self, parent=None, max_depth: int | None = None):  # pragma: no cover
        """
        :returns:

            A queryset of nodes ordered as DFS, including the parent. If
            no parent is given, the entire tree is returned.

            If max_depth is set then the tree is limited to the specified depth, relative
            to the parent (or the root if no parent is specified).
        """
        raise NotImplementedError

    def add_root(self, create_kwargs=None, *, instance=None):  # pragma: no cover
        """
        Adds a root node to the tree. The new root node will be the new
        rightmost root node. If you want to insert a root node at a specific
        position, use :meth:`add_sibling` in an already existing root node
        instead.

        :param `create_kwargs`: dictionary of values to set on the model object.
        :param instance: Instead of passing `create_kwargs`, you can
            pass an already-constructed (but not yet saved) model instance to
            be inserted into the tree.

        :returns: the created node object. It will be save()d by this method.

        :raise NodeAlreadySaved: when the passed ``instance`` already exists
            in the database
        """
        raise NotImplementedError

    def add_child(self, target, create_kwargs=None, *, instance=None):  # pragma: no cover
        """
        Adds a child to the node. The new node will be the new rightmost
        child. If you want to insert a node at a specific position,
        use the :meth:`add_sibling` method of an already existing
        child node instead.

        :param `create_kwargs`: dictionary of values to set on the model object.
        :param instance: Instead of passing object creation data, you can
            pass an already-constructed (but not yet saved) model instance to
            be inserted into the tree.

        :returns: The created node object. It will be save()d by this method.

        :raise NodeAlreadySaved: when the passed ``instance`` already exists
            in the database
        """
        raise NotImplementedError

    def add_sibling(self, target, pos=None, create_kwargs=None, *, instance=None):  # pragma: no cover
        """
        Adds a new node as a sibling to the current node object.

        :param pos:
            The position, relative to the current node object, where the
            new node will be inserted, can be one of:

            - ``first-sibling``: the new node will be the new leftmost sibling
            - ``left``: the new node will take the node's place, which will be
              moved to the right 1 position
            - ``right``: the new node will be inserted at the right of the node
            - ``last-sibling``: the new node will be the new rightmost sibling
            - ``sorted-sibling``: the new node will be at the right position
              according to the value of node_order_by

        :param `create_kwargs`: dictionary of values to set on the model object.
        :param instance: Instead of passing object creation data, you can
            pass an already-constructed (but not yet saved) model instance to
            be inserted into the tree.

        :returns:

            The created node object. It will be saved by this method.

        :raise InvalidPosition: when passing an invalid ``pos`` parm
        :raise InvalidPosition: when :attr:`node_order_by` is enabled and the
           ``pos`` parm wasn't ``sorted-sibling``
        :raise MissingNodeOrderBy: when passing ``sorted-sibling`` as ``pos``
           and the :attr:`node_order_by` attribute is missing
        :raise NodeAlreadySaved: when the passed ``instance`` already exists
            in the database
        """
        raise NotImplementedError

    def move(self, node, target, pos=None):  # pragma: no cover
        """
        Moves a node and all it's descendants to a new position relative to another node.

        :param node:

            The node to move.

        :param target:

            The node that will be used as a relative child/sibling when moving

        :param pos:

            The position, relative to the target node, where the
            current node object will be moved to, can be one of:

            - ``first-child``: the node will be the new leftmost child of the
              ``target`` node
            - ``last-child``: the node will be the new rightmost child of the
              ``target`` node
            - ``sorted-child``: the new node will be moved as a child of the
              ``target`` node according to the value of :attr:`node_order_by`
            - ``first-sibling``: the node will be the new leftmost sibling of
              the ``target`` node
            - ``left``: the node will take the ``target`` node's place, which
              will be moved to the right 1 position
            - ``right``: the node will be moved to the right of the ``target``
              node
            - ``last-sibling``: the node will be the new rightmost sibling of
              the ``target`` node
            - ``sorted-sibling``: the new node will be moved as a sibling of
              the ``target`` node according to the value of
              :attr:`node_order_by`

            .. note::

               If no ``pos`` is given the library will use ``last-sibling``,
               or ``sorted-sibling`` if :attr:`node_order_by` is enabled.

        :returns: None

        :raise InvalidPosition: when passing an invalid ``pos`` parm
        :raise InvalidPosition: when :attr:`node_order_by` is enabled and the
           ``pos`` parm wasn't ``sorted-sibling`` or ``sorted-child``
        :raise InvalidMoveToDescendant: when trying to move a node to one of
           it's own descendants
        :raise PathOverflow: when the library can't make room for the
           node's new position
        :raise MissingNodeOrderBy: when passing ``sorted-sibling`` or
           ``sorted-child`` as ``pos`` and the :attr:`node_order_by`
           attribute is missing
        """
        raise NotImplementedError

    def bulk_move(self, moves, *, raise_on_error=False):
        """
        Moves several nodes as one atomic operation.

        Each proposal accepts the same positioning values as :meth:`move`.
        Proposals can be supplied as ``(node, target)`` pairs, which move the
        node under the target as its last child, or as ``(node, target, pos)``
        triples. Dictionaries with ``node``/``target`` (and optionally ``pos``)
        keys and objects with the same attributes are also accepted. A
        ``(proposal_id, node, target, pos)`` tuple preserves an external
        proposal identifier in the receipt.

        Nodes and targets may be model instances, primary keys, or a mapping
        containing the model's identifying field. Submissions are validated
        against their final relationships, not against the order in which the
        proposals happen to be listed. Consequently, a proposal that would
        temporarily point a node back at an ancestor is valid when a later
        proposal moves that ancestor elsewhere.

        The entire batch is atomic. If any proposal fails, no proposal is left
        applied, and the returned receipt can be inspected and retried.
        Attributes and descendant nodes that are not part of a proposal are
        left untouched; only the moved node's tree position is changed.

        :returns: A :class:`~treebeard.batch.BatchMoveResult`, ordered by the
            submitted proposals. The receipt includes the original proposal
            index and any supplied proposal identifier.
        """
        try:
            proposals = self._batch_unpack(moves)
        except Exception as error:
            result = BatchMoveResult(
                [BatchMoveResultItem(0, status="failed", error=error)],
                error=error,
                retryable=True,
                rolled_back=True,
            )
            if raise_on_error:
                raise error
            return result

        if not proposals:
            return BatchMoveResult(committed=True)

        try:
            with transaction.atomic(using=self.db):
                self._batch_prepare(proposals)

                nodes = {}
                for proposal in proposals:
                    if proposal["error"] is not None:
                        continue
                    nodes[proposal["node"].pk] = proposal["node"]
                    nodes[proposal["target"].pk] = proposal["target"]

                # Lock every row referenced by the batch while relationships
                # are checked and applied. This keeps the preflight snapshot
                # valid on databases that support row locking.
                if nodes:
                    for node in self.tree_model.objects.select_for_update().filter(pk__in=nodes).order_by("pk"):
                        nodes[node.pk] = node

                self._batch_validate(proposals, nodes)
                self._batch_execute(proposals, nodes)
        except _BatchMoveRejected as rejected:
            result = self._batch_receipt(proposals, rejected.error, rejected.proposals)
            if raise_on_error:
                raise rejected.error
            return result
        except Exception as error:
            result = self._batch_receipt(proposals, error, range(len(proposals)))
            if raise_on_error:
                raise error
            return result

        items = []
        for proposal in proposals:
            item = BatchMoveResultItem(
                proposal["proposal"],
                node=proposal["node"],
                target=proposal["target"],
                pos=proposal["pos"],
                proposal_id=proposal["proposal_id"],
            )
            item.mark_applied()
            items.append(item)

        # Keep caller-owned objects in sync without saving any non-tree field.
        refreshable = [
            proposal[key]
            for proposal in proposals
            for key in ("node", "target")
            if isinstance(proposal.get(key), Node)
        ]
        if refreshable:
            self._refresh_tree_fields(*refreshable)

        return BatchMoveResult(items, committed=True)

    move_many = bulk_move
    batch_move = bulk_move
    move_bulk = bulk_move
    move_nodes = bulk_move
    move_batch = bulk_move
    bulk_move_nodes = bulk_move
    bulk_moves = bulk_move
    move_multiple = bulk_move

    def _batch_unpack(self, moves):
        """Normalize supported proposal containers into dictionaries."""
        source_keys = ("node", "source", "from_node", "child", "node_id", "source_id", "pk", "id")
        target_keys = (
            "target",
            "parent",
            "destination",
            "to",
            "new_parent",
            "target_id",
            "parent_id",
            "new_parent_id",
            "destination_id",
        )
        position_keys = ("pos", "position", "where", "placement")
        missing = object()

        if isinstance(moves, Mapping):
            if any(key in moves for key in source_keys) and any(key in moves for key in target_keys):
                raw_moves = [moves]
            else:
                raw_moves = []
                for node_ref, value in moves.items():
                    if isinstance(value, (tuple, list)) and len(value) == 3:
                        raw_moves.append((node_ref, *value))
                    elif isinstance(value, (tuple, list)) and len(value) == 2:
                        raw_moves.append((node_ref, value[0], value[1]))
                    elif isinstance(value, Mapping) and any(key in value for key in target_keys):
                        raw_moves.append({"node": node_ref, **value})
                    else:
                        raw_moves.append((node_ref, value))
        else:
            raw_moves = list(moves)

        proposals = []
        for index, raw in enumerate(raw_moves):
            proposal_id = index
            node_ref = target_ref = None
            pos = missing
            default_child = False

            if isinstance(raw, Mapping):
                node_ref = next((raw[key] for key in source_keys if key in raw), missing)
                target_ref = next((raw[key] for key in target_keys if key in raw), missing)
                pos = next((raw[key] for key in position_keys if key in raw), missing)
                has_explicit_node = any(key in raw for key in source_keys if key != "id")
                proposal_id = raw.get(
                    "proposal_id",
                    raw.get("number", raw.get("operation_id", raw.get("id", index) if has_explicit_node else index)),
                )
                default_child = pos is missing
            elif isinstance(raw, (tuple, list)):
                if len(raw) == 2:
                    node_ref, target_ref = raw
                    default_child = True
                elif len(raw) == 3:
                    node_ref, target_ref, pos = raw
                elif len(raw) == 4:
                    proposal_id, node_ref, target_ref, pos = raw
                else:
                    raise ValueError("A move proposal must have 2, 3, or 4 items.")
            else:
                node_ref = getattr(raw, "node", getattr(raw, "source", getattr(raw, "node_id", missing)))
                target_ref = getattr(
                    raw,
                    "target",
                    getattr(raw, "parent", getattr(raw, "target_id", getattr(raw, "parent_id", missing))),
                )
                pos = getattr(raw, "pos", getattr(raw, "position", missing))
                proposal_id = getattr(
                    raw,
                    "proposal_id",
                    getattr(raw, "number", getattr(raw, "operation_id", index)),
                )
                default_child = pos is missing

            if node_ref is missing or target_ref is missing:
                raise ValueError("A move proposal must identify both a node and a target.")

            if default_child:
                pos = "sorted-child" if self.model.node_order_by else "last-child"

            proposals.append(
                {
                    "proposal": index,
                    "proposal_id": proposal_id,
                    "node_ref": node_ref,
                    "target_ref": target_ref,
                    "pos": pos,
                    "explicit_pos": not default_child and pos is not None,
                    "error": None,
                    "node": None,
                    "target": None,
                }
            )
        return proposals

    def _batch_locate(self, reference, *, for_update=False):
        """Locate one referenced node and return a fresh model instance."""
        queryset = self.tree_model.objects.select_for_update() if for_update else self.tree_model.objects

        if isinstance(reference, Node):
            if reference.pk is None:
                raise BatchMoveLocateError("Cannot locate an unsaved node.")
            return queryset.get(pk=reference.pk)

        if isinstance(reference, Mapping):
            if "pk" in reference or "id" in reference:
                return queryset.get(pk=reference.get("pk", reference.get("id")))

            filters = {}
            for field in self.tree_model._meta.concrete_fields:
                if field.name in reference and field.name not in ("pk", "id"):
                    filters[field.name] = reference[field.name]
            if not filters:
                raise BatchMoveLocateError("The node locator does not contain any usable fields.")
            return queryset.get(**filters)

        if isinstance(reference, (tuple, list)) and len(reference) == 2:
            if "tree_id" in {field.name for field in self.tree_model._meta.concrete_fields}:
                return queryset.get(tree_id=reference[0], lft=reference[1])

        try:
            return queryset.get(pk=reference)
        except (TypeError, ValueError, ObjectDoesNotExist):
            field_name = self.tree_model.TREEBEARD_IDENTIFYING_FIELD
            if field_name and field_name != "pk":
                try:
                    return queryset.get(**{field_name: reference})
                except (TypeError, ValueError, ObjectDoesNotExist):
                    pass
            raise BatchMoveLocateError(f"Could not locate node {reference!r}.") from None

    @staticmethod
    def _batch_loaded_tree_value(node, field):
        if field == "parent":
            return node.__dict__.get("parent_id", node.parent_id)
        return node.__dict__.get(field)

    def _batch_is_stale(self, reference, fresh):
        """Return True when a supplied instance no longer matches its database row."""
        if not isinstance(reference, Node) or reference.pk != fresh.pk:
            return False
        for field in self.tree_model._TREE_FIELDS:
            if field not in reference.__dict__:
                continue
            value = self._batch_loaded_tree_value(reference, field)
            fresh_value = self._batch_loaded_tree_value(fresh, field)
            if value != fresh_value:
                return True
        return False

    def _batch_prepare(self, proposals):
        """Resolve references and validate positions without changing rows."""
        for proposal in proposals:
            try:
                proposal["node"] = self._batch_locate(proposal["node_ref"])
                proposal["target"] = self._batch_locate(proposal["target_ref"])
                if self._batch_is_stale(proposal["node_ref"], proposal["node"]) or self._batch_is_stale(
                    proposal["target_ref"], proposal["target"]
                ):
                    raise BatchMoveConflict(
                        "A referenced subtree moved after it was loaded; reload the proposal and retry."
                    )
                proposal["pos"] = self._prepare_pos_var_for_move(proposal["pos"])
            except ObjectDoesNotExist:
                proposal["error"] = BatchMoveLocateError(
                    f"Could not locate a node referenced by proposal {proposal['proposal']}."
                )
            except Exception as error:
                proposal["error"] = error

        errors = [proposal for proposal in proposals if proposal["error"] is not None]
        if errors:
            raise _BatchMoveRejected(errors[0]["error"], [proposal["proposal"] for proposal in errors])

    def _batch_parent_pk(self, node, parent_cache):
        """Return the node's current parent primary key."""
        self._refresh_tree_fields(node)
        parent = self.get_parent(node, update=True)
        parent_pk = None if parent is None else parent.pk
        parent_cache[node.pk] = parent_pk
        return parent_pk

    def _batch_validate(self, proposals, nodes):
        action_map = {}
        duplicate_sources = []
        for proposal in proposals:
            if proposal["node"].pk in action_map:
                duplicate_sources.extend((action_map[proposal["node"].pk]["proposal"], proposal["proposal"]))
            else:
                action_map[proposal["node"].pk] = proposal
        if duplicate_sources:
            raise _BatchMoveRejected(
                InvalidPosition("Multiple proposals move the same node."),
                sorted(set(duplicate_sources)),
            )

        parent_cache = {}
        final_parent = {}
        resolving = set()

        def current_parent(pk):
            if pk not in nodes:
                nodes[pk] = self._batch_locate(pk)
            if pk not in parent_cache:
                self._batch_parent_pk(nodes[pk], parent_cache)
            return parent_cache[pk]

        def resolve_parent(pk):
            if pk in action_map:
                return resolve_action(action_map[pk])
            return current_parent(pk)

        def resolve_action(proposal):
            source_pk = proposal["node"].pk
            if source_pk in final_parent:
                return final_parent[source_pk]
            if source_pk in resolving:
                raise _BatchMoveRejected(
                    InvalidMoveToDescendant("Can't move node to a descendant."),
                    [proposal["proposal"]],
                )
            resolving.add(source_pk)
            pos = proposal["pos"]
            if pos in ("first-child", "last-child", "sorted-child"):
                parent_pk = proposal["target"].pk
            elif proposal["target"].pk == source_pk:
                parent_pk = current_parent(source_pk)
            else:
                parent_pk = resolve_parent(proposal["target"].pk)
            resolving.remove(source_pk)
            final_parent[source_pk] = parent_pk
            return parent_pk

        for proposal in proposals:
            resolve_action(proposal)

        # Validate cycles against the final relationships, following both
        # overridden and unchanged ancestors.
        for proposal in proposals:
            seen = set()
            current = proposal["node"].pk
            while current is not None:
                if current in seen:
                    raise _BatchMoveRejected(
                        InvalidMoveToDescendant("Can't move node to a descendant."),
                        [proposal["proposal"]],
                    )
                seen.add(current)
                current = final_parent[current] if current in final_parent else current_parent(current)

        slots = {}
        for proposal in proposals:
            if not proposal["explicit_pos"]:
                continue
            pos = proposal["pos"]
            source_pk = proposal["node"].pk
            parent_pk = final_parent[source_pk]
            if pos in ("first-child", "first-sibling"):
                slot = ("parent", parent_pk, "first")
            elif pos in ("last-child", "last-sibling"):
                slot = ("parent", parent_pk, "last")
            elif pos in ("left", "right"):
                slot = ("relative", proposal["target"].pk, pos)
            else:
                continue
            slots.setdefault(slot, []).append(proposal["proposal"])

        conflicts = [index for indexes in slots.values() if len(indexes) > 1 for index in indexes]
        if conflicts:
            raise _BatchMoveRejected(
                InvalidPosition("Multiple proposals target the same position."),
                sorted(set(conflicts)),
            )

        for proposal in proposals:
            proposal["_final_parent"] = final_parent[proposal["node"].pk]

    def _batch_execute(self, proposals, nodes):
        """Execute proposals with parents first and verify the preflight snapshot."""
        final_parent = {proposal["node"].pk: proposal["_final_parent"] for proposal in proposals}
        actions = {proposal["node"].pk: proposal for proposal in proposals}
        dependencies = {proposal["node"].pk: set() for proposal in proposals}

        for proposal in proposals:
            source_pk = proposal["node"].pk
            if final_parent[source_pk] in actions:
                dependencies[source_pk].add(final_parent[source_pk])
            target_pk = proposal["target"].pk
            if target_pk in actions and target_pk != source_pk:
                dependencies[source_pk].add(target_pk)

        pending = {proposal["node"].pk: proposal for proposal in proposals}
        ordered = []
        while pending:
            ready = [
                proposal
                for proposal in pending.values()
                if not (dependencies[proposal["node"].pk] & pending.keys())
            ]
            if not ready:
                # Sibling moves can legitimately refer to one another. The
                # final relationship graph is already known to be acyclic, so
                # preserve proposal order for this remaining group.
                ready = list(pending.values())
            ready.sort(key=lambda proposal: proposal["proposal"])
            for proposal in ready:
                ordered.append(proposal)
                pending.pop(proposal["node"].pk, None)

        expected_parent = {}
        for node in nodes.values():
            expected_parent[node.pk] = self._batch_parent_pk(node, {})

        for proposal in ordered:
            source = nodes.get(proposal["node"].pk)
            target = nodes.get(proposal["target"].pk)
            try:
                if source is None:
                    source = proposal["node"] = self._batch_locate(proposal["node"].pk, for_update=True)
                else:
                    source = proposal["node"] = self.tree_model.objects.select_for_update().get(pk=source.pk)
                if target is None:
                    target = proposal["target"] = self._batch_locate(proposal["target"].pk, for_update=True)
                else:
                    target = proposal["target"] = self.tree_model.objects.select_for_update().get(pk=target.pk)

                source_parent = self._batch_parent_pk(source, {})
                target_parent = self._batch_parent_pk(target, {})
                if expected_parent.get(source.pk, source_parent) != source_parent:
                    raise BatchMoveConflict("The subtree moved while the batch was being prepared; retry the batch.")
                if expected_parent.get(target.pk, target_parent) != target_parent:
                    raise BatchMoveConflict("The target moved while the batch was being prepared; retry the batch.")

                self.move(source, target, proposal["pos"])
                expected_parent[source.pk] = final_parent[source.pk]

                # Verify that neither our move nor anything that happened
                # concurrently moved a row out from under the preflight
                # snapshot. A mismatch rolls the whole batch back.
                for node_pk, node in nodes.items():
                    actual_parent = self._batch_parent_pk(node, {})
                    if expected_parent[node_pk] != actual_parent:
                        raise BatchMoveConflict(
                            "The subtree moved while the batch was being applied; retry the batch."
                        )
            except Exception as error:
                raise _BatchMoveRejected(error, [proposal["proposal"]]) from error

        for proposal in proposals:
            if self._batch_parent_pk(proposal["node"], {}) != final_parent[proposal["node"].pk]:
                raise _BatchMoveRejected(
                    BatchMoveConflict("The final tree does not match the submitted relationships; retry the batch."),
                    [proposal["proposal"]],
                )

    def _batch_receipt(self, proposals, error, failed):
        failed = set(failed)
        items = []
        for proposal in proposals:
            item = BatchMoveResultItem(
                proposal["proposal"],
                node=proposal.get("node"),
                target=proposal.get("target"),
                pos=proposal.get("pos"),
                proposal_id=proposal.get("proposal_id", proposal["proposal"]),
                error=error if proposal["proposal"] in failed else None,
            )
            if proposal["proposal"] in failed:
                item.mark_failed(error)
            else:
                item.mark_not_applied()
            items.append(item)
        return BatchMoveResult(
            items,
            error=error,
            retryable=True,
            rolled_back=True,
        )

    def get_root_nodes(self):  # pragma: no cover
        """:returns: A queryset containing the root nodes in the tree."""
        raise NotImplementedError

    def get_first_root_node(self):
        """
        :returns:

            The first root node in the tree or ``None`` if it is empty.
        """
        return self.get_root_nodes().first()

    def get_last_root_node(self):
        """
        :returns:

            The last root node in the tree or ``None`` if it is empty.
        """
        return self.get_root_nodes().last()

    def get_descendants_group_count(self, parent=None):
        """
        Helper for a very common case: get a group of siblings and the number
        of *descendants* (not only children) in every sibling.

        :param parent:

            The parent of the siblings to return. If no parent is given, the
            root nodes will be returned.

        :returns:

            A `list` (**NOT** a Queryset) of node objects with an extra
            attribute: `descendants_count`.
        """
        if parent is None:
            qset = self.get_root_nodes()
        else:
            qset = self.get_children(parent)
        nodes = list(qset)
        for node in nodes:
            node.descendants_count = self.get_descendant_count(node)
        return nodes

    def get_annotated_list_qs(self, qs):
        """
        Efficiently generates an annotated list from a queryset.

        The queryset MUST be ordered by path, otherwise it will yield
        incorrect results. The queryset must also represent the entirety of
        a branch of a tree: excluded objects will not be fetched and will
        result in gaps in the tree.
        """
        result, info = [], {}
        start_depth, prev_depth = (None, None)
        for node in qs:
            depth = node.get_depth()
            if start_depth is None:
                start_depth = depth
            open = depth and (prev_depth is None or depth > prev_depth)
            if prev_depth is not None and depth < prev_depth:
                info["close"] = list(range(0, prev_depth - depth))
            info = {"open": open, "close": [], "level": depth - start_depth}
            result.append(
                (
                    node,
                    info,
                )
            )
            prev_depth = depth
        if start_depth and start_depth > 0:
            info["close"] = list(range(0, prev_depth - start_depth + 1))
        return result

    def get_annotated_list(self, parent=None, max_depth=None):
        """
        Gets an annotated list from a tree branch.

        :param parent:

            The node whose descendants will be annotated. The node itself
            will be included in the list. If not given, the entire tree
            will be annotated.

        :param max_depth:

            Optionally limit to specified depth
        """
        qs = self.get_tree(parent)
        if max_depth:
            qs = qs.filter(depth__lte=max_depth)
        return self.get_annotated_list_qs(qs)

    @transaction.atomic
    def load_bulk(self, bulk_data, parent=None, keep_ids=False):
        """
        Loads a list/dictionary structure to the tree.

        :param bulk_data:

            The data that will be loaded, the structure is a list of
            dictionaries with 2 keys:

            - ``data``: will store arguments that will be passed for object
              creation, and

            - ``children``: a list of dictionaries, each one has it's own
              ``data`` and ``children`` keys (a recursive structure)


        :param parent:

            The node that will receive the structure as children, if not
            specified the first level of the structure will be loaded as root
            nodes

        :param keep_ids:

            If enabled, loads the nodes with the same primary keys that are
            given in the structure. Will error if there are nodes without
            primary key info or if the primary keys are already used.

        :returns: A list of the added node PKs.
        """

        # tree, iterative preorder
        added = []
        bulk_data = prepare_dumpdata_for_loading(self.model, data=bulk_data, keep_ids=keep_ids)
        # stack of nodes to analyze
        stack = [(parent, deserialized_obj) for deserialized_obj in bulk_data[::-1]]

        while stack:
            parent, deserialized_obj = stack.pop()
            node_obj = deserialized_obj.object = (
                self.add_child(parent, instance=deserialized_obj.object)
                if parent
                else self.add_root(instance=deserialized_obj.object)
            )
            save_m2m(node_obj, deserialized_obj)
            added.append(node_obj.pk)
            # extending the stack with the current node as the parent of the new nodes
            stack.extend([(node_obj, child) for child in deserialized_obj.children[::-1]])
        return added

    def dump_bulk(self, parent=None, keep_ids=True):  # pragma: no cover
        """
        Dumps a tree branch to a python data structure.

        :param parent:

            The node whose descendants will be dumped. The node itself will be
            included in the dump. If not given, the entire tree will be dumped.

        :param keep_ids:

            Stores the pk value (primary key) of every node. Enabled by
            default.

        :returns: A python data structure, described with detail in
                  :meth:`load_bulk`
        """
        raise NotImplementedError

    def get_children(self, node):  # pragma: no cover
        """:returns: A queryset of all the node's children"""
        raise NotImplementedError

    def get_children_count(self, node):
        """:returns: The number of the node's children"""
        return self.get_children(node).count()

    def get_siblings(self, node):  # pragma: no cover
        """
        :returns:

            A queryset of all the node's siblings, including the node
            itself.
        """
        raise NotImplementedError

    def get_descendants(self, node, include_self=False, max_depth: int | None = None):
        """
        :returns:

            A queryset of all the node's descendants, doesn't
            include the node itself if include_self is False.

            If max_depth is set then the tree is limited to the specified depth relative
            to the node.
        """
        raise NotImplementedError

    def get_descendant_count(self, node, max_depth: int | None = None):
        """:returns: the number of descendants of a node

        If max_depth is set then the count is limited to the specified depth relative
        to the node.
        """
        return self.get_descendants(node, max_depth=max_depth).count()

    def get_first_child(self, node):
        """
        :returns:

            The node's leftmost child, or None if it has no children.
        """
        return self.get_children(node).first()

    def get_last_child(self, node):
        """
        :returns:

            The node's rightmost child, or None if it has no children.
        """
        return self.get_children(node).last()

    def get_first_sibling(self, node):
        """
        :returns:

            The node's leftmost sibling. Can return the node itself if
            it was the leftmost sibling.
        """
        return self.get_siblings(node).first()

    def get_last_sibling(self, node):
        """
        :returns:

            The rightmost node's sibling, can return the node itself if
            it was the rightmost sibling.
        """
        return self.get_siblings(node).last()

    def get_prev_sibling(self, node):
        """
        :returns:

            The node's previous sibling, or None if it was the leftmost
            sibling.
        """
        ids = list(self.get_siblings(node).values_list("pk", flat=True))
        idx = ids.index(node.pk)
        if idx > 0:
            return self.get_siblings(node).get(pk=ids[idx - 1])

    def get_next_sibling(self, node):
        """
        :returns:

            The next node's sibling, or None if it was the rightmost
            sibling.
        """
        ids = list(self.get_siblings(node).values_list("pk", flat=True))
        idx = ids.index(node.pk)
        if idx < len(ids) - 1:
            return self.get_siblings(node).get(pk=ids[idx + 1])

    def get_root(self, node):  # pragma: no cover
        """:returns: the root node for supplied node object."""
        raise NotImplementedError

    def get_parent(self, node, update=False):  # pragma: no cover
        """
        :returns: the parent node of the supplied node object.
            Caches the result in the object itself to help in loops.

        :param update: Updates the cached value.
        """
        raise NotImplementedError

    def get_ancestors(self, node):  # pragma: no cover
        """
        :returns:

            A queryset containing the node's ancestors,
            starting by the root node and descending to the parent.
            (some subclasses may return a list)
        """
        raise NotImplementedError

    def _refresh_tree_fields(self, *nodes):
        """
        Reload the tree fields of in-memory nodes from the database.

        Other fields are left untouched, so unsaved changes to them are kept.
        """
        # Sorted AL models have no sib_order field
        fields = [
            field.name for field in self.tree_model._meta.concrete_fields if field.name in self.tree_model._TREE_FIELDS
        ]
        for node in nodes:
            node.refresh_from_db(fields=fields)

    def _prepare_pos_var(self, pos, method_name, valid_pos, valid_sorted_pos):
        if pos is None:
            if self.model.node_order_by:
                pos = "sorted-sibling"
            else:
                pos = "last-sibling"
        if pos not in valid_pos:
            raise InvalidPosition(f"Invalid relative position: {pos}")
        if self.model.node_order_by and pos not in valid_sorted_pos:
            raise InvalidPosition(
                f"Must use {' or '.join(valid_sorted_pos)} in {method_name} when node_order_by is enabled"
            )
        if pos in valid_sorted_pos and not self.model.node_order_by:
            raise MissingNodeOrderBy("Missing node_order_by attribute.")
        return pos

    _valid_pos_for_add_sibling = ("first-sibling", "left", "right", "last-sibling", "sorted-sibling")
    _valid_pos_for_sorted_add_sibling = ("sorted-sibling",)

    def _prepare_pos_var_for_add_sibling(self, pos):
        return self._prepare_pos_var(
            pos, "add_sibling", self._valid_pos_for_add_sibling, self._valid_pos_for_sorted_add_sibling
        )

    _valid_pos_for_move = _valid_pos_for_add_sibling + ("first-child", "last-child", "sorted-child")
    _valid_pos_for_sorted_move = _valid_pos_for_sorted_add_sibling + ("sorted-child",)

    def _prepare_pos_var_for_move(self, pos):
        return self._prepare_pos_var(pos, "move", self._valid_pos_for_move, self._valid_pos_for_sorted_move)

    def get_sorted_pos_queryset(self, siblings, newobj):
        """
        :returns:

            A queryset of the nodes that must be moved to the right.
            Called only for Node models with :attr:`node_order_by`

        This function is based on _insertion_target_filters from django-mptt
        (MIT licensed) by Jonathan Buchanan:
        https://github.com/django-mptt/django-mptt/blob/0.3.0/mptt/signals.py

        See LICENSE-THIRD-PARTY
        """

        fields, filters = [], []
        for field in self.model.node_order_by:
            comparator = "gt"
            if field.startswith("-"):
                field = field[1:]
                comparator = "lt"

            value = getattr(newobj, field)
            if value is None:
                warnings.warn(
                    f"Received a null value for field '{field}', which is used "
                    f"by '{self.model.__name__}.node_order_by'. "
                    "This field will be ignored when sorting the object.",
                    category=RuntimeWarning,
                )
                continue

            filters.append(Q(*[Q(**{f: v}) for f, v in fields] + [Q(**{f"{field}__{comparator}": value})]))
            fields.append((field, value))

        if not filters:
            return siblings

        return siblings.filter(reduce(operator.or_, filters))
