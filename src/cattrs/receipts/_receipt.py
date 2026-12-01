"""Structured receipts, provenance, and the ledger/entry point."""

from __future__ import annotations

from copy import deepcopy
from itertools import count
from typing import TYPE_CHECKING, Any

from attrs import define, field

from ._errors import ReceiptIngestError, ReceiptValidationError
from ._hooks import (
    LEGACY_EXTENSION_SOURCE,
    ReceiptHookFactory,
    _expected_description,
)
from ._schema import Field, PositionError, ReceiptSchema
from ._sources import Extension, ProvenanceEntry, SourceRef

if TYPE_CHECKING:
    from cattrs import BaseConverter


@define
class LedgerEntry:
    """A single business record kept in the ledger.

    Entries are recorded before any exception propagates, so even a rejected
    input can be traced back through its business record id.
    """

    record_id: str
    table: str
    raw_snapshot: tuple[Any, ...]
    ok: bool
    errors: tuple[PositionError, ...] = ()
    receipt: StructuredReceipt | None = None


@define
class StructuredReceipt:
    """A receipt read through an explicit, version-compatible entry point.

    Known slots are exposed by their business names; everything beyond the
    declared positions is retained as ordered, readable and writable
    :class:`Extension` material carrying its position and source.
    """

    record_id: str
    schema: ReceiptSchema
    values: dict[str, Any]
    extensions: list[Extension]
    provenance: dict[str, list[ProvenanceEntry]] = field(factory=dict)
    confirmed: set[str] = field(factory=set)
    raw_snapshot: tuple[Any, ...] = ()
    _book: Any = field(default=None, eq=False, repr=False)

    def get(self, name: str) -> Any:
        """Read a known slot by name."""
        self.schema.field(name)
        return self.values[name]

    def set(self, name: str, value: Any) -> None:
        """Write a known slot, validating it against the schema."""
        target = self.schema.field(name)
        if not target.matches(value):
            raise ReceiptValidationError(
                f"Cannot write slot {name!r}",
                [
                    PositionError(
                        target.index,
                        _expected_description(target),
                        f"got {type(value).__name__}",
                    )
                ],
            )
        self.values[name] = value

    def extension_at(self, index: int) -> Extension:
        """Return the extension material stored at a physical position."""
        for extension in self.extensions:
            if extension.index == index:
                return extension
        raise KeyError(index)

    def read_extension(self, index: int) -> Any:
        """Read a copy of the extension value at ``index`` (any type)."""
        return deepcopy(self.extension_at(index).value)

    def write_extension(self, index: int, value: Any) -> None:
        """Overwrite extension material at ``index`` without moving it.

        The value is copied so retained material stays independent of
        caller-owned objects.
        """
        for position, extension in enumerate(self.extensions):
            if extension.index == index:
                self.extensions[position] = extension.with_value(value)
                return
        raise KeyError(index)

    def sources(self, name: str) -> tuple[ProvenanceEntry, ...]:
        """All verifiable sources recorded for a known slot."""
        self.schema.field(name)
        return tuple(self.provenance.get(name, ()))

    def _add_source(self, name: str, value: Any, source: SourceRef) -> None:
        entries = self.provenance.setdefault(name, [])
        for entry in entries:
            if entry.source == source and entry.value == value:
                return
        entries.append(ProvenanceEntry(value, source))

    def adopt(self, name: str, source: SourceRef) -> None:
        """Promote one recorded source to the single formal position.

        Other sources remain auditable through :meth:`sources`; later exports
        only emit the adopted value at the declared position.
        """
        for entry in self.sources(name):
            if entry.source == source:
                self.set(name, deepcopy(entry.value))
                self.confirmed.add(name)
                return
        raise KeyError((name, source))

    def register_external(self, name: str, value: Any, source: SourceRef) -> None:
        """Record an authoritative value from another document.

        A differing value never overwrites an existing source: both are kept
        as separately verifiable provenance entries.
        """
        self.schema.field(name)
        self._add_source(name, value, source)

    def export(self, schema: ReceiptSchema | None = None) -> tuple[Any, ...]:
        """Render the full receipt, preserving original positional order."""
        if schema is not None and schema is not self.schema:
            target = self._book.convert(self, schema)
            return target.export()

        length = max(
            [self.schema.length, *(extension.index + 1 for extension in self.extensions)]
        )
        result: list[Any] = [None] * length
        for field_ in self.schema.fields:
            if field_.name in self.values:
                result[field_.index] = deepcopy(self.values[field_.name])
        for extension in self.extensions:
            result[extension.index] = deepcopy(extension.value)
        return tuple(result)

    def _promote(self, target: ReceiptSchema) -> StructuredReceipt:
        values = deepcopy(self.values)
        extensions = [deepcopy(extension) for extension in self.extensions]
        provenance: dict[str, list[ProvenanceEntry]] = deepcopy(self.provenance)
        absorbed: set[int] = set()

        for field_ in target.fields:
            if field_.promote_from is None or field_.name in values:
                continue
            for extension in extensions:
                material = extension.value
                if (
                    isinstance(material, dict)
                    and field_.promote_from in material
                ):
                    promoted = material[field_.promote_from]
                    if field_.matches(promoted):
                        values[field_.name] = deepcopy(promoted)
                        provenance.setdefault(field_.name, []).append(
                            ProvenanceEntry(
                                promoted,
                                SourceRef(
                                    LEGACY_EXTENSION_SOURCE.kind,
                                    f"index {extension.index} key "
                                    f"{field_.promote_from!r}",
                                ),
                            )
                        )
                        absorbed.add(extension.index)

        extensions = [
            extension for extension in extensions if extension.index not in absorbed
        ]

        return StructuredReceipt(
            record_id=self.record_id,
            schema=target,
            values=values,
            extensions=extensions,
            provenance=provenance,
            confirmed=set(self.confirmed),
            raw_snapshot=self.raw_snapshot,
            book=self._book,
        )


class ReceiptBook:
    """The explicit version-compatible entry point for heterogeneous tuples.

    :param converter: The cattrs converter used to coerce declared slots.
    """

    def __init__(self, converter: BaseConverter) -> None:
        self._converter = converter
        self._hooks = ReceiptHookFactory(converter)
        self._schemas: dict[tuple[str, int], ReceiptSchema] = {}
        self._ledger: dict[str, LedgerEntry] = {}
        self._ids = count(1)

    def register(self, schema: ReceiptSchema) -> None:
        """Register a schema version for a table."""
        self._schemas[(schema.table, schema.version)] = schema

    def schema(self, table: str, version: int) -> ReceiptSchema:
        """Look up a registered schema."""
        return self._schemas[(table, version)]

    @property
    def ledger(self) -> dict[str, LedgerEntry]:
        """The book of all ingest attempts, including failures."""
        return self._ledger

    def record(self, record_id: str) -> LedgerEntry:
        """Fetch a ledger entry by its business record id."""
        return self._ledger[record_id]

    def ingest(
        self,
        obj: list[Any] | tuple[Any, ...],
        schema: ReceiptSchema,
        record_id: str | None = None,
    ) -> StructuredReceipt:
        """Read a receipt through the compatible entry point.

        A ledger entry is created first. The compatible hook tolerates extra
        elements; if a declared position fails, an independent strict hook is
        invoked as the fallback so the reported errors reflect real positions
        and the strict cache never receives the long input.
        """
        record_id = record_id or f"{schema.table}-{next(self._ids)}"
        raw_snapshot = tuple(deepcopy(obj))
        entry = LedgerEntry(
            record_id=record_id,
            table=schema.table,
            raw_snapshot=raw_snapshot,
            ok=False,
        )
        self._ledger[record_id] = entry

        result = self._hooks.compatible(schema)(obj)
        if result.errors:
            strict = self._hooks.strict(schema)
            try:
                strict(obj)
            except ReceiptValidationError as strict_error:
                errors = strict_error.errors
            else:  # pragma: no cover - strict must reject what compat rejected
                errors = result.errors
            entry.errors = tuple(errors)
            raise ReceiptIngestError(record_id, errors)

        receipt = StructuredReceipt(
            record_id=record_id,
            schema=schema,
            values=result.values,
            extensions=result.extensions,
            raw_snapshot=raw_snapshot,
            book=self,
        )
        entry.ok = True
        entry.receipt = receipt
        return receipt

    def convert(
        self, receipt: StructuredReceipt, target: ReceiptSchema
    ) -> StructuredReceipt:
        """Convert a receipt to another registered schema of the same table."""
        if target.table != receipt.schema.table:
            raise ValueError("Cannot convert receipts across different tables")
        self.schema(target.table, target.version)

        if target.version > receipt.schema.version:
            return receipt._promote(target)

        legacy_extensions = [
            Extension(
                index,
                deepcopy(receipt.raw_snapshot[index]),
                LEGACY_EXTENSION_SOURCE,
            )
            for index in range(target.length, len(receipt.raw_snapshot))
        ]
        return StructuredReceipt(
            record_id=receipt.record_id,
            schema=target,
            values={
                field_.name: deepcopy(receipt.values[field_.name])
                for field_ in target.fields
                if field_.name in receipt.values
            },
            extensions=legacy_extensions,
            provenance=deepcopy(receipt.provenance),
            confirmed=set(receipt.confirmed),
            raw_snapshot=receipt.raw_snapshot,
            book=self,
        )

    def upgrade(
        self, receipt: StructuredReceipt, target: ReceiptSchema
    ) -> StructuredReceipt:
        """Return the ledger's upgraded copy of a receipt."""
        upgraded = self.convert(receipt, target)
        self._ledger[receipt.record_id].receipt = upgraded
        return upgraded

    def export(
        self,
        receipt: StructuredReceipt,
        schema: ReceiptSchema | None = None,
    ) -> tuple[Any, ...]:
        """Export a receipt, optionally through another schema version."""
        return receipt.export(schema)
