"""Source-aware omission and replay of context-dependent default fields.

An ``attrs.Factory`` with ``takes_self=True`` can derive a field's value from
the rest of the same record -- for example a title built from the record's
language.  Under ``omit_if_default`` such a value is reconstructable from the
record's other fields, so the concise export leaves the sibling fields and
the reader rebuilds the derived value in the same context.

Two records may compare equal while a field has different sources: one value
was produced by the context provider, while the other was explicitly supplied
by the caller and merely happens to share the literal.  The generated
structure hooks therefore record the external keys explicitly present in the
input mapping, and the generated unstructure hooks consult that record when
deciding whether a context-dependent default is omitted.  Explicit
declarations are always emitted; a provider-derived value is omitted without
evaluating the (possibly side-effecting) provider again during output.

Omitted fields are described by a :class:`ProvenanceReport` attached to the
concise mapping as a :class:`ProvenanceDict` (in-memory replay).  For a
serialized export (for example JSON), :func:`provenance_wire` embeds the same
report under :data:`PROVENANCE_KEY`; the generated structure hooks consume
that envelope automatically, so an old concise payload can be replayed after
the provider's current mapping has changed and still restore the value captured
at export time, together with its source description.
"""

from __future__ import annotations

import contextlib
import weakref
from collections.abc import Callable, Collection, Mapping
from functools import wraps
from typing import Any, FrozenSet

from attrs import Attribute, frozen

from ._consts import AttributeOverride, neutral

#: Reserved wire key carrying the provenance envelope in a serialized payload.
PROVENANCE_KEY = "_cattrs_provenance"

_REPORT_ATTR = "_cattrs_provenance_report"

#: Explicitly supplied attribute names per structured instance, keyed by
#: ``id(instance)``.  Cleaned up through ``weakref.finalize``.  Mutable
#: ``@attrs.define`` instances are unhashable (equality is generated), so a
#: ``WeakKeyDictionary`` cannot be used.
_explicit_fields: dict[int, FrozenSet[str]] = {}


@frozen
class ProvenanceEntry:
    """One omitted context-dependent field and how to rebuild its value."""

    #: The attrs attribute name.
    field: str

    #: The external dictionary key used in the payload (after rename/alias).
    key: str

    #: The field value captured on the record at export time.
    value: Any

    #: A human-readable description of the reconstruction source.
    source: str

    #: Scalar sibling values available in the record context at export time.
    context: dict[str, Any]

    def to_wire(self) -> dict[str, Any]:
        """Serialize the entry into a JSON-friendly plain mapping."""
        return {
            "field": self.field,
            "key": self.key,
            "value": self.value,
            "source": self.source,
            "context": self.context,
        }

    @classmethod
    def from_wire(cls, data: Mapping[str, Any]) -> ProvenanceEntry:
        """Rebuild an entry from its wire representation."""
        context = data.get("context", {})
        return cls(
            field=str(data["field"]),
            key=str(data["key"]),
            value=data.get("value"),
            source=str(data.get("source", "")),
            context=dict(context) if isinstance(context, Mapping) else {},
        )


@frozen
class ProvenanceReport:
    """The provenance of all context-dependent fields omitted from a payload."""

    entries: tuple[ProvenanceEntry, ...] = ()

    def to_wire(self) -> dict[str, Any]:
        """Serialize the report into the reserved provenance envelope."""
        return {
            "format": "cattrs-provenance/1",
            "entries": [entry.to_wire() for entry in self.entries],
        }

    @classmethod
    def from_wire(cls, data: Mapping[str, Any]) -> ProvenanceReport:
        """Rebuild a report from the reserved envelope mapping."""
        raw_entries = data.get("entries", ())
        entries = tuple(
            ProvenanceEntry.from_wire(entry)
            for entry in raw_entries
            if isinstance(entry, Mapping)
        )
        return cls(entries)

    def explain(self) -> list[str]:
        """Return human-readable source explanations for every entry."""
        return [
            f"{entry.key!r} ({entry.field}) is reconstructed from this record "
            f"via {entry.source}; the exported value was {entry.value!r} "
            f"with context {entry.context!r}."
            for entry in self.entries
        ]

    def for_key(self, key: str) -> ProvenanceEntry | None:
        """Return the entry stored under the given external key, if any."""
        return next((entry for entry in self.entries if entry.key == key), None)


class ProvenanceDict(dict):
    """A concise business mapping carrying an out-of-band provenance report.

    The report is stored in a slot rather than as a mapping item, so this
    compares equal to a plain ``dict`` holding the business fields and is
    serialized by the standard library as that plain mapping.  Use
    :func:`provenance_wire` to produce a payload that also carries the report
    across a serialization boundary.
    """

    __slots__ = (_REPORT_ATTR,)

    def __init__(
        self, *args: Any, provenance: ProvenanceReport | None = None, **kwargs: Any
    ) -> None:
        super().__init__(*args, **kwargs)
        self._cattrs_provenance_report = provenance or ProvenanceReport()


def mark_explicit(instance: Any, names: Collection[str]) -> None:
    """Record the attribute names explicitly supplied while structuring."""
    key = id(instance)
    _explicit_fields[key] = frozenset(names)
    # Instances without weak-reference support keep the small entry for the
    # lifetime of the process.
    with contextlib.suppress(TypeError):
        weakref.finalize(instance, _explicit_fields.pop, key, None)


def explicit_fields(instance: Any) -> FrozenSet[str] | None:
    """Return the explicitly supplied attribute names, or ``None`` if untracked."""
    return _explicit_fields.get(id(instance))


def contextual_field_kept(
    instance: Any, attribute_name: str, value: Any, factory: Callable[[Any], Any]
) -> bool:
    """Decide whether a ``takes_self`` factory field is emitted on output.

    For instances produced by a provenance-aware structure hook the recorded
    source is authoritative: an explicitly supplied field is kept even when
    its value equals the derived default, while a field left to the provider
    is omitted and the provider is not evaluated again.  Instances without
    provenance (for example objects built directly by application code) fall
    back to the historical value-equality convention, calling the context
    provider with the actual record.
    """
    recorded = explicit_fields(instance)
    if recorded is not None:
        return attribute_name in recorded
    return value != factory(instance)


def capture_context(instance: Any, names: Collection[str]) -> dict[str, Any]:
    """Collect the scalar sibling values a context provider may have read."""
    context: dict[str, Any] = {}
    for name in names:
        try:
            value = getattr(instance, name)
        except AttributeError:
            continue
        if isinstance(value, (str, int, float, bool, type(None))):
            context[name] = value
    return context


def make_entry(
    field: str,
    key: str,
    value: Any,
    source: str,
    context: Mapping[str, Any] | None = None,
) -> ProvenanceEntry:
    """Build a :class:`ProvenanceEntry` for an omitted contextual field."""
    return ProvenanceEntry(field, key, value, source, dict(context or {}))


def attach_provenance(
    result: dict[str, Any], entries: Collection[ProvenanceEntry]
) -> dict[str, Any]:
    """Attach collected entries to a concise result mapping."""
    if not entries:
        return result
    return ProvenanceDict(result, provenance=ProvenanceReport(tuple(entries)))


def provenance_report(payload: Any) -> ProvenanceReport | None:
    """Return the report carried by an unstructured payload, if any.

    Recognizes both the in-memory :class:`ProvenanceDict` carrier and the
    serialized :data:`PROVENANCE_KEY` envelope in a plain mapping.
    """
    report = getattr(payload, _REPORT_ATTR, None)
    if isinstance(report, ProvenanceReport):
        return report
    if isinstance(payload, Mapping):
        wire = payload.get(PROVENANCE_KEY)
        if isinstance(wire, Mapping):
            try:
                return ProvenanceReport.from_wire(wire)
            except (KeyError, TypeError, ValueError):
                return None
    return None


def provenance_wire(payload: Mapping[str, Any]) -> dict[str, Any]:
    """Produce a plain, JSON-serializable mapping with the provenance envelope.

    Business fields are preserved; when ``payload`` carries a provenance
    report it is embedded under :data:`PROVENANCE_KEY`.  A mapping that already
    contains the envelope is returned with the envelope preserved.
    """
    report = provenance_report(payload)
    wire = {key: value for key, value in payload.items() if key != PROVENANCE_KEY}
    if report is not None and report.entries:
        wire[PROVENANCE_KEY] = report.to_wire()
    return wire


def provenance_explain(payload: Any) -> list[str]:
    """Return human-readable source explanations for a payload's provenance."""
    report = provenance_report(payload)
    return report.explain() if report is not None else []


def normalize_mapping(
    o: Any,
) -> tuple[Any, frozenset[Any] | None, ProvenanceReport | None]:
    """Normalize a structure input for provenance-aware structuring.

    Returns the mapping to pass to the generated hook (with captured values
    injected for omitted contextual fields and the wire marker removed), the
    set of original external keys (for explicit-source recording), and the
    parsed report.  Non-mapping inputs are returned unchanged.
    """
    if not isinstance(o, Mapping):
        return o, None, None

    report = provenance_report(o)
    explicit_keys = frozenset(o.keys())
    source: Any = o
    if report is not None and report.entries:
        source = dict(o)
        source.pop(PROVENANCE_KEY, None)
        for entry in report.entries:
            # ``setdefault`` keeps a value explicitly present in the payload.
            source.setdefault(entry.key, entry.value)
    return source, explicit_keys, report


def wrap_structure_hook(
    hook: Callable[..., Any],
    attributes: Collection[Attribute],
    overrides: Mapping[str, AttributeOverride],
    use_alias: bool,
) -> Callable[..., Any]:
    """Wrap a generated attrs structure hook with source provenance.

    The wrapper normalizes provenance-bearing inputs and records which
    attribute names were explicitly present in the structured mapping, so the
    matching unstructure hook can distinguish explicit declarations from
    provider-derived defaults.
    """
    key_to_attribute: dict[str, str] = {}
    for attribute in attributes:
        override = overrides.get(attribute.name, neutral)
        if override.omit:
            continue
        if override.rename is not None:
            external_key = override.rename
        elif use_alias:
            external_key = attribute.alias
        else:
            external_key = attribute.name
        key_to_attribute[external_key] = attribute.name

    @wraps(hook)
    def provenance_structure_hook(
        o: Any, cl: Any = None, *args: Any, **kwargs: Any
    ) -> Any:
        source, explicit_keys, _report = normalize_mapping(o)
        if cl is not None:
            instance = hook(source, cl, *args, **kwargs)
        else:
            instance = hook(source, *args, **kwargs)
        if explicit_keys is not None:
            attribute_names = {
                attribute_name
                for external_key, attribute_name in key_to_attribute.items()
                if external_key in explicit_keys
            }
            mark_explicit(instance, attribute_names)
        return instance

    provenance_structure_hook.overrides = getattr(  # type: ignore[attr-defined]
        hook, "overrides", overrides
    )
    return provenance_structure_hook
