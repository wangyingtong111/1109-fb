"""
Sourced bulk imports.

This module implements an identity-preserving import protocol on top of the
regular tree API. External systems (e.g. editorial departments) identify
their records with a *canonical source* and a *short code*; the same code
under two different sources refers to two different records. The pair
``(source, code)`` is the business identity of a row and is stored on the
node itself (by default in the ``source`` and ``code`` fields); it is never
used as the database primary key. Backups that already carry primary keys
keep using :meth:`treebeard.models.NodeManager.load_bulk` with
``keep_ids=True``.

Imports are two-phase:

- ``plan_sourced()`` validates and resolves a batch without writing
  anything: no records (not even ones that would only carry local default
  values) are created until the plan is confirmed.
- ``plan.confirm()`` (or the one-shot ``load_sourced()``) writes the batch
  atomically and returns one :class:`Receipt` per submitted row, in the
  order the rows were submitted.

Re-submitting the same batch is idempotent: rows that were confirmed before
are matched to their existing records and the same matching decisions are
returned again.
"""

from dataclasses import dataclass
from typing import Any

from django.db.models import Q

from treebeard.exceptions import (
    CyclicDeclaration,
    DuplicateDeclaration,
    InvalidSourcedRow,
    ParentConflict,
    UnknownParentReference,
)

#: Status of a receipt whose record was created by this run.
CREATED = "created"
#: Status of a receipt whose record already existed and was reused.
MATCHED = "matched"


def canonical_key(source, code):
    """
    Returns the canonical form of a ``(source, code)`` business identity.

    Both parts are coerced to strings and stripped of surrounding
    whitespace, so ``27`` and ``"27"`` (or ``" D1 "`` and ``"D1"``) denote
    the same identity.
    """
    return (_canon(source), _canon(code))


def _canon(value):
    if value is None:
        return None
    return str(value).strip()


@dataclass(frozen=True)
class Receipt:
    """
    The outcome of a single submitted row.

    ``position`` is the 0-based index of the row in the submission, so
    results can be traced back to the original file location. ``path`` is
    the business path of the record: the ``(source, code)`` identities from
    the root of the tree down to the record itself.
    """

    position: int
    source: str
    code: str
    status: str
    pk: Any
    parent: tuple | None
    path: tuple


class _Entry:
    """One logical (deduplicated) row of a submission."""

    __slots__ = ("positions", "key", "data", "parent_key", "parent_entry", "parent_node", "node", "status")

    def __init__(self, position, key, data, parent_key):
        self.positions = [position]
        self.key = key
        self.data = data
        self.parent_key = parent_key
        self.parent_entry = None
        self.parent_node = None
        self.node = None
        self.status = CREATED


def _parse_parent(position, parent):
    if parent is None:
        return None
    if hasattr(parent, "keys"):
        try:
            return canonical_key(parent["source"], parent["code"])
        except KeyError:
            raise InvalidSourcedRow(
                f"Row at position {position} has a parent reference without source/code",
                (position,),
            ) from None
    if isinstance(parent, (tuple, list)) and len(parent) == 2:
        return canonical_key(parent[0], parent[1])
    raise InvalidSourcedRow(
        f"Row at position {position} has an invalid parent reference {parent!r}",
        (position,),
    )


def _parse_row(position, row, source_field, code_field):
    if not hasattr(row, "keys"):
        raise InvalidSourcedRow(
            f"Row at position {position} is not a mapping: {row!r}",
            (position,),
        )
    try:
        key = canonical_key(row["source"], row["code"])
    except KeyError:
        raise InvalidSourcedRow(
            f"Row at position {position} is missing its source or code",
            (position,),
        ) from None
    if not key[0] or not key[1]:
        raise InvalidSourcedRow(
            f"Row at position {position} has an empty source or code",
            (position,),
        )
    data = dict(row.get("data") or {})
    for key_field in (source_field, code_field):
        if key_field in data:
            raise InvalidSourcedRow(
                f"Row at position {position} must not pass {key_field!r} in its data; "
                "the identity comes from the source/code of the row",
                (position,),
            )
    return _Entry(position, key, data, _parse_parent(position, row.get("parent")))


def _fetch_existing(manager, keys, source_field, code_field):
    if not keys:
        return {}
    query = Q()
    for source, code in keys:
        query |= Q(**{source_field: source, code_field: code})
    existing = {}
    for node in manager.filter(query):
        existing[canonical_key(getattr(node, source_field), getattr(node, code_field))] = node
    return existing


def _node_key(node, source_field, code_field):
    return canonical_key(getattr(node, source_field), getattr(node, code_field))


def _parent_key_of(manager, node, source_field, code_field):
    parent = manager.get_parent(node)
    if parent is None:
        return None
    return _node_key(parent, source_field, code_field)


def _check_cycles(logical):
    visiting, done = set(), set()

    def visit(entry, trail):
        visiting.add(entry.key)
        trail.append(entry)
        parent = entry.parent_entry
        if parent is not None and parent.key not in done:
            if parent.key in visiting:
                start = next(i for i, item in enumerate(trail) if item.key == parent.key)
                positions = sorted(pos for item in trail[start:] for pos in item.positions)
                raise CyclicDeclaration(positions)
            visit(parent, trail)
        trail.pop()
        visiting.discard(entry.key)
        done.add(entry.key)

    for entry in logical:
        if entry.key not in done:
            visit(entry, [])


def resolve_sourced(manager, rows, source_field, code_field):
    """
    Validates and resolves a submission without writing anything.

    Returns ``(logical_entries, row_entries)`` where ``row_entries`` maps
    every submitted row (by position) to its logical entry.
    """
    row_entries = []
    by_key = {}
    logical = []
    for position, row in enumerate(rows):
        entry = _parse_row(position, row, source_field, code_field)
        row_entries.append(entry)
        previous = by_key.get(entry.key)
        if previous is None:
            by_key[entry.key] = entry
            logical.append(entry)
        elif previous.parent_key != entry.parent_key:
            raise DuplicateDeclaration(entry.key, previous.positions + entry.positions)
        else:
            # Compatible re-declaration of the same identity: fold it into
            # the first row and let both positions share one decision.
            previous.positions.extend(entry.positions)
            row_entries[-1] = previous

    for entry in logical:
        if entry.parent_key is not None and entry.parent_key in by_key:
            entry.parent_entry = by_key[entry.parent_key]

    needed = {entry.key for entry in logical}
    needed.update(entry.parent_key for entry in logical if entry.parent_key is not None and entry.parent_entry is None)
    existing = _fetch_existing(manager, needed, source_field, code_field)

    for entry in logical:
        if entry.parent_key is not None and entry.parent_entry is None:
            entry.parent_node = existing.get(entry.parent_key)
            if entry.parent_node is None:
                raise UnknownParentReference(entry.positions[0], entry.parent_key)

    _check_cycles(logical)

    for entry in logical:
        node = existing.get(entry.key)
        if node is None:
            continue
        entry.node = node
        entry.status = MATCHED
        current_parent = _parent_key_of(manager, node, source_field, code_field)
        if current_parent != entry.parent_key:
            raise ParentConflict(entry.positions[0], entry.key, current_parent, entry.parent_key)

    return logical, row_entries


def _node_business_path(manager, node, source_field, code_field):
    path = [_node_key(ancestor, source_field, code_field) for ancestor in manager.get_ancestors(node)]
    path.append(_node_key(node, source_field, code_field))
    return tuple(path)


def build_receipts(manager, logical, row_entries, source_field, code_field):
    """Builds one :class:`Receipt` per submitted row, in submission order."""
    paths = {}

    def entry_path(entry):
        if entry.key not in paths:
            if entry.parent_entry is not None:
                base = entry_path(entry.parent_entry)
            elif entry.parent_node is not None:
                base = _node_business_path(manager, entry.parent_node, source_field, code_field)
            else:
                base = ()
            paths[entry.key] = base + (entry.key,)
        return paths[entry.key]

    for entry in logical:
        entry_path(entry)

    return [
        Receipt(
            position=position,
            source=entry.key[0],
            code=entry.key[1],
            status=entry.status,
            pk=entry.node.pk if entry.node is not None else None,
            parent=entry.parent_key,
            path=paths[entry.key],
        )
        for position, entry in enumerate(row_entries)
    ]


class SourcedImportPlan:
    """
    A validated, unpublished import plan.

    A plan performs no writes: applicable local defaults only materialize as
    real records once the plan is confirmed. The resolved references and the
    adopted business identities can be inspected through :attr:`receipts`
    before confirming (``pk`` is ``None`` for records that would be
    created).
    """

    def __init__(self, manager, rows, source_field="source", code_field="code"):
        self.manager = manager
        self.rows = list(rows)
        self.source_field = source_field
        self.code_field = code_field
        self._resolved = None

    def _resolve(self):
        if self._resolved is None:
            self._resolved = resolve_sourced(self.manager, self.rows, self.source_field, self.code_field)
        return self._resolved

    @property
    def receipts(self):
        """The planned matching decisions, one per submitted row."""
        logical, row_entries = self._resolve()
        return build_receipts(self.manager, logical, row_entries, self.source_field, self.code_field)

    def confirm(self, **kwargs):
        """
        Confirms the plan, creating the missing records atomically.

        The submission is resolved again against the current database state,
        so confirming a previously published plan reuses whatever has been
        confirmed since and reports any drift instead of applying it
        silently. Extra keyword arguments are passed to the tree backend
        (e.g. ``bulk_create=True`` and ``batch_size`` for
        :class:`~treebeard.mp_tree.MP_Node`).

        :returns: A list of :class:`Receipt`, one per submitted row.
        """
        return self.manager._confirm_sourced(self.rows, self.source_field, self.code_field, **kwargs)
