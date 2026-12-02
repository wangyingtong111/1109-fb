"""Submission presence metadata and path-aware sparse merging.

A processed field's ``data`` is the result of its converter and filters. It
answers *which value the field ended up with*, but it cannot answer
*whether this field took part in the current request*. The two questions
are deliberately kept separate here:

- Presence facts come from the real request keys. A key that was submitted
  with an empty string is still present, and the raw value list is retained
  even when a filter turns the processed value into an empty value.
- A structured container (a :class:`~wtforms.fields.FormField` or a
  :class:`~wtforms.fields.FieldList` entry) can be explicitly submitted as a
  unit through a ``<container-name>-touched`` marker. A checkbox inside such
  a touched group that the browser omitted because it was unchecked is then
  an explicit ``False`` with a modification mark, whereas the same omitted
  key in a group that was never opened means "keep the stored value".

The report walks the bound field tree and correlates every original wire
path (for example ``materials-1-delegate-allow``) with its business path
(``("materials", 1, "delegate", "allow")``) and processed value. The merge
helpers only write leaf records that participated in the round, so groups
that did not participate preserve the source object.
"""

from __future__ import annotations

import copy
from dataclasses import dataclass
from typing import Any

__all__ = (
    "Change",
    "ChangeSet",
    "PresenceIndex",
    "PresenceRecord",
    "PresenceReport",
    "build_presence_report",
    "merge_presence",
)

#: Suffix of the conventional "this structured group was submitted" marker.
#: The marker key is the container's wire prefix followed by this suffix,
#: e.g. ``block-touched`` for a ``block`` FormField.
TOUCHED_SUFFIX = "touched"
_MARKER_BOUNDARY = "-_;:/. "

_BOOLEAN_FIELD_TYPES = {"BooleanField", "SubmitField"}


class _Missing:
    """Sentinel for a path segment that does not exist on the source."""

    def __repr__(self) -> str:
        return "<missing>"


MISSING = _Missing()


class PresenceIndex:
    """Raw-key participation facts for one processing round.

    The index is built from the resolved ``formdata`` passed to the root
    form. It only observes keys; it never changes processing order or
    values.
    """

    __slots__ = ("keys", "touched_prefixes")

    def __init__(self, keys: Any = (), touched_prefixes: Any = ()) -> None:
        self.keys = frozenset(keys)
        #: Wire prefixes (including the separator) of explicitly touched
        #: containers, e.g. ``frozenset({"block-", "materials-1-delegate-"})``.
        self.touched_prefixes = frozenset(touched_prefixes)

    @classmethod
    def from_formdata(cls, formdata: Any) -> PresenceIndex:
        keys: list[str] = []
        touched_prefixes: set[str] = set()
        if formdata is not None:
            for key in formdata:
                if not isinstance(key, str) or not key:
                    continue
                keys.append(key)
                if key.endswith(TOUCHED_SUFFIX) and len(key) > len(TOUCHED_SUFFIX):
                    boundary = key[-len(TOUCHED_SUFFIX) - 1]
                    if boundary in _MARKER_BOUNDARY:
                        touched_prefixes.add(key[: -len(TOUCHED_SUFFIX)])
        return cls(keys, touched_prefixes)

    def has_key(self, name: str) -> bool:
        return name in self.keys

    def touched_prefix_for(self, name: str) -> str | None:
        """Return the deepest touched container prefix covering ``name``."""
        for prefix in sorted(self.touched_prefixes, key=len, reverse=True):
            if name.startswith(prefix):
                return prefix
        return None

    def has_under_prefix(self, prefix: str) -> bool:
        return any(key == prefix[:-1] or key.startswith(prefix) for key in self.keys)


@dataclass
class PresenceRecord:
    """Existence and value facts for one node of the bound field tree."""

    #: Business path from the root form, using attribute names and list
    #: indices, e.g. ``("materials", 1, "delegate", "allow")``.
    path: tuple[Any, ...]
    #: Full wire name used in the request, e.g.
    #: ``materials-1-delegate-allow``.
    name: str
    #: ``"field"`` for a leaf control, ``"form"`` for a FormField group and
    #: ``"list"`` for a FieldList.
    kind: str = "field"
    #: The node is governed by this round's submission (its own key was
    #: sent, or it is covered by an explicit touched group).
    present: bool = False
    #: The node's own wire key was present in the raw request.
    key_present: bool = False
    #: The node is covered by a ``*-touched`` group marker.
    group_touched: bool = False
    #: The wire prefix of the touched ancestor that covers this node.
    touched_prefix: str | None = None
    #: A boolean control omitted by the client inside a touched group; its
    #: processed ``False`` is an explicit cancel rather than an omission.
    explicit_unchecked: bool = False
    #: Raw values from the real request, captured before filters/converters.
    #: ``None`` when the round had no formdata.
    raw_data: tuple[str, ...] | None = None
    #: Processed (converted and filtered) value corresponding to ``path``.
    data: Any = None
    #: Bound field class name, useful for diagnostics and replay.
    field_type: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "path": list(self.path),
            "name": self.name,
            "kind": self.kind,
            "present": self.present,
            "key_present": self.key_present,
            "group_touched": self.group_touched,
            "touched_prefix": self.touched_prefix,
            "explicit_unchecked": self.explicit_unchecked,
            "raw_data": list(self.raw_data) if self.raw_data is not None else None,
            "data": self.data,
            "field_type": self.field_type,
        }

    @classmethod
    def from_dict(cls, payload: dict[str, Any]) -> PresenceRecord:
        raw_data = payload.get("raw_data")
        return cls(
            path=tuple(payload.get("path", ())),
            name=payload["name"],
            kind=payload.get("kind", "field"),
            present=payload.get("present", False),
            key_present=payload.get("key_present", False),
            group_touched=payload.get("group_touched", False),
            touched_prefix=payload.get("touched_prefix"),
            explicit_unchecked=payload.get("explicit_unchecked", False),
            raw_data=tuple(raw_data) if raw_data is not None else None,
            data=payload.get("data"),
            field_type=payload.get("field_type"),
        )


class PresenceReport:
    """Ordered :class:`PresenceRecord` tree for one processed form."""

    def __init__(self, records: list[PresenceRecord] | None = None) -> None:
        self.records: list[PresenceRecord] = list(records or [])
        self._by_path: dict[tuple[Any, ...], PresenceRecord] = {
            record.path: record for record in self.records
        }
        self._by_name: dict[str, PresenceRecord] = {
            record.name: record for record in self.records
        }

    def __iter__(self):
        return iter(self.records)

    def __len__(self) -> int:
        return len(self.records)

    def __contains__(self, key: Any) -> bool:
        return self.get(key) is not None

    def get(self, key: Any) -> PresenceRecord | None:
        """Look up by business path tuple or full wire name."""
        if isinstance(key, str):
            return self._by_name.get(key)
        return self._by_path.get(tuple(key))

    def by_name(self, name: str) -> PresenceRecord | None:
        return self._by_name.get(name)

    @property
    def fields(self) -> list[PresenceRecord]:
        """Leaf control records in traversal order."""
        return [record for record in self.records if record.kind == "field"]

    @property
    def present_fields(self) -> list[PresenceRecord]:
        """Leaf records that participated in this round."""
        return [record for record in self.fields if record.present]

    @property
    def paths(self) -> list[tuple[Any, ...]]:
        return [record.path for record in self.fields]

    @property
    def present_paths(self) -> list[tuple[Any, ...]]:
        return [record.path for record in self.present_fields]

    def to_dict(self) -> dict[str, Any]:
        """Serialise the interpretation of this round for review/replay."""
        return {"version": 1, "records": [record.to_dict() for record in self.records]}

    @classmethod
    def from_dict(cls, payload: dict[str, Any]) -> PresenceReport:
        records = [
            PresenceRecord.from_dict(item)
            for item in payload.get("records", [])
        ]
        return cls(records)


@dataclass
class Change:
    """One path that the round's merge would modify on the source object."""

    path: tuple[Any, ...]
    name: str
    old: Any
    new: Any
    reason: str
    raw_data: tuple[str, ...] | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "path": list(self.path),
            "name": self.name,
            "old": self.old,
            "new": self.new,
            "reason": self.reason,
            "raw_data": list(self.raw_data) if self.raw_data is not None else None,
        }


class ChangeSet:
    """The round's modification manifest, in field traversal order."""

    def __init__(self, changes: list[Change] | None = None) -> None:
        self.changes: list[Change] = list(changes or [])

    def __iter__(self):
        return iter(self.changes)

    def __len__(self) -> int:
        return len(self.changes)

    def __contains__(self, path: Any) -> bool:
        target = tuple(path)
        return any(change.path == target for change in self.changes)

    @property
    def paths(self) -> list[tuple[Any, ...]]:
        return [change.path for change in self.changes]

    @property
    def names(self) -> list[str]:
        return [change.name for change in self.changes]

    def to_dict(self) -> list[dict[str, Any]]:
        return [change.to_dict() for change in self.changes]


def _field_separator(field: Any) -> str:
    separator = getattr(field, "separator", None)
    if separator is None:
        separator = getattr(field, "_separator", "-")
    return separator or "-"


def _walk_form(form: Any, path: tuple[Any, ...], records: list[PresenceRecord]) -> None:
    for attr_name, field in form._fields.items():
        _walk_field(field, path + (attr_name,), records)


def _walk_field(
    field: Any, path: tuple[Any, ...], records: list[PresenceRecord]
) -> None:
    nested_form = getattr(field, "form", None)
    if nested_form is not None and hasattr(nested_form, "_fields"):
        records.append(_container_record(field, path, "form"))
        _walk_form(nested_form, path, records)
        return

    entries = getattr(field, "entries", None)
    if entries is not None and hasattr(field, "unbound_field"):
        records.append(_container_record(field, path, "list"))
        for index, entry in enumerate(entries):
            _walk_field(entry, path + (index,), records)
        return

    records.append(_leaf_record(field, path))


def _container_record(field: Any, path: tuple[Any, ...], kind: str) -> PresenceRecord:
    name = field.name
    child_prefix = name + _field_separator(field)
    index = getattr(getattr(field, "_form", None), "_presence_index", None)
    touched_prefixes = getattr(index, "touched_prefixes", frozenset())
    group_touched = child_prefix in touched_prefixes
    key_present = False
    if index is not None:
        key_present = index.has_under_prefix(child_prefix)
    try:
        data = field.data
    except Exception:  # pragma: no cover - defensive against custom fields
        data = None
    return PresenceRecord(
        path=path,
        name=name,
        kind=kind,
        present=group_touched or key_present,
        key_present=key_present,
        group_touched=group_touched,
        touched_prefix=child_prefix if group_touched else None,
        data=data,
        field_type=type(field).__name__,
    )


def _leaf_record(field: Any, path: tuple[Any, ...]) -> PresenceRecord:
    raw_data = getattr(field, "raw_data", None)
    raw_tuple = tuple(raw_data) if raw_data is not None else None
    key_present = bool(getattr(field, "key_present", False))
    group_touched = bool(getattr(field, "group_touched", False))
    present = bool(getattr(field, "present", False))
    data = getattr(field, "data", None)
    field_type = type(field).__name__
    explicit_unchecked = (
        field_type in _BOOLEAN_FIELD_TYPES
        and not key_present
        and group_touched
        and data is False
    )
    return PresenceRecord(
        path=path,
        name=field.name,
        kind="field",
        present=present,
        key_present=key_present,
        group_touched=group_touched,
        touched_prefix=getattr(field, "touched_prefix", None),
        explicit_unchecked=explicit_unchecked,
        raw_data=raw_tuple,
        data=data,
        field_type=field_type,
    )


def build_presence_report(form: Any) -> PresenceReport:
    """Build the :class:`PresenceReport` for a processed root form."""
    records: list[PresenceRecord] = []
    _walk_form(form, (), records)
    return PresenceReport(records)


def _read_path(source: Any, path: tuple[Any, ...]) -> Any:
    current = source
    for segment in path:
        if isinstance(current, dict):
            current = current.get(segment, MISSING)
        elif isinstance(current, (list, tuple)) and isinstance(segment, int):
            current = current[segment] if 0 <= segment < len(current) else MISSING
        else:
            current = getattr(current, segment, MISSING)
        if current is MISSING:
            return MISSING
    return current


def _write_segment(parent: Any, segment: Any, value: Any) -> None:
    if isinstance(parent, dict):
        parent[segment] = value
    elif isinstance(parent, list) and isinstance(segment, int):
        while len(parent) <= segment:
            parent.append(None)
        parent[segment] = value
    else:
        setattr(parent, segment, value)


def _set_path(root: Any, path: tuple[Any, ...], value: Any) -> None:
    segment, *rest = path
    if not rest:
        _write_segment(root, segment, value)
        return
    child = _read_path(root, (segment,))
    if child is MISSING or child is None:
        child = [] if isinstance(rest[0], int) else {}
        _write_segment(root, segment, child)
    _set_path(child, tuple(rest), value)


def _classify_reason(record: PresenceRecord, new: Any) -> str:
    if record.field_type in _BOOLEAN_FIELD_TYPES and new is False and record.present:
        return "explicit_clear"
    if (
        record.key_present
        and record.raw_data
        and isinstance(record.raw_data[0], str)
        and record.raw_data[0] == ""
    ):
        return "explicit_empty"
    return "submitted"


def merge_presence(
    source: Any, report: PresenceReport
) -> tuple[Any, ChangeSet]:
    """Merge only the round-participating leaf paths of ``report``.

    Dict/list sources are deep-copied so the stored object is not mutated;
    other sources are updated in place through attribute/setitem access.
    Returns ``(merged_source, change_set)``. Paths that were not present in
    the round are never written, so their source values are preserved.
    """
    if isinstance(source, (dict, list)):
        merged = copy.deepcopy(source)
    else:
        merged = source

    changes: list[Change] = []
    for record in report.records:
        if record.kind != "field" or not record.present:
            continue
        old = _read_path(merged, record.path)
        new = record.data
        _set_path(merged, record.path, new)
        if old != new:
            changes.append(
                Change(
                    path=record.path,
                    name=record.name,
                    old=None if old is MISSING else old,
                    new=new,
                    reason=_classify_reason(record, new),
                    raw_data=record.raw_data,
                )
            )
    return merged, ChangeSet(changes)
