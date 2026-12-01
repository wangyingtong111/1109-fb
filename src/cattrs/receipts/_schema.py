"""Versioned, positional receipt schemas.

A receipt schema describes the *known* slots of a heterogeneous tuple reported
by a branch office. Slots are addressed by their physical position so that an
older schema can safely read a longer, newer message: anything beyond the
declared slots is kept as versioned extension material rather than rejected.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Final

from attrs import define, field

#: Marker used by schemas to declare that a slot may formally hold ``None``.
OPTIONAL: Final = object()


@define(frozen=True)
class Field:
    """A single declared, positional slot.

    :param index: Zero-based physical position in the reported tuple.
    :param name: Stable business name of the slot.
    :param type_: Accepted Python type. A tuple of types means any of them.
        :data:`OPTIONAL` may be included to explicitly allow ``None``.
    """

    index: int
    name: str
    type_: Any
    promote_from: str | None = field(default=None, eq=False)

    @property
    def allows_none(self) -> bool:
        """Whether this slot explicitly accepts ``None``."""
        if self.type_ is OPTIONAL:
            return True
        if isinstance(self.type_, tuple):
            return OPTIONAL in self.type_
        return False

    @property
    def concrete_types(self) -> tuple[type, ...]:
        """The concrete types accepted by this slot, excluding ``None``."""
        if self.type_ is OPTIONAL:
            return ()
        if isinstance(self.type_, tuple):
            return tuple(t for t in self.type_ if t is not OPTIONAL)
        return (self.type_,)

    def matches(self, value: Any) -> bool:
        """Check a value against the declared slot type.

        Booleans are never accepted as integers even though ``bool`` is a
        subclass of ``int``.
        """
        if value is None:
            return self.allows_none
        if isinstance(value, bool) and int in self.concrete_types:
            return False
        return isinstance(value, self.concrete_types)


@define(eq=False)
class ReceiptSchema:
    """A versioned declaration of the known positions of a receipt tuple.

    Two schemas may describe the same tuple type for different tables; the
    table name therefore participates in every cache and promotion identity.

    :param table: The table (channel) this schema governs.
    :param version: Explicit schema version.
    :param tuple_type: The heterogeneous tuple type used by clients.
    :param fields: The declared slots, in physical order.
    """

    table: str
    version: int
    tuple_type: Any
    fields: tuple[Field, ...]

    def __init__(
        self,
        table: str,
        version: int,
        tuple_type: Any,
        fields: tuple[Field, ...],
    ) -> None:
        indices = sorted(f.index for f in fields)
        if indices != list(range(len(indices))):
            raise ValueError("ReceiptSchema fields must occupy contiguous positions")
        if len({f.name for f in fields}) != len(fields):
            raise ValueError("ReceiptSchema field names must be unique")
        self.__attrs_init__(
            table, version, tuple_type, tuple(sorted(fields, key=lambda f: f.index))
        )

    @property
    def length(self) -> int:
        """Number of declared positions."""
        return len(self.fields)

    def field_at(self, index: int) -> Field | None:
        """Return the field declared at ``index`` if any."""
        return self.fields[index] if 0 <= index < self.length else None

    def field(self, name: str) -> Field:
        """Look up a declared field by name."""
        for candidate in self.fields:
            if candidate.name == name:
                return candidate
        raise KeyError(name)

    def has_field(self, name: str) -> bool:
        """Whether a field with this name is declared."""
        return any(candidate.name == name for candidate in self.fields)


@dataclass(frozen=True)
class PositionError:
    """A validation failure at a concrete physical position.

    :param index: Zero-based position the failure refers to.
    :param expected: Human-readable expected type description.
    :param reason: Why the position was rejected.
    """

    index: int
    expected: str
    reason: str
