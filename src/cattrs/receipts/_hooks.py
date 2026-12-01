"""Cached structure hooks for declared receipt positions.

Two hook flavors are produced and cached independently:

* the *compatible* hook tolerates a longer input and reports declared-position
  failures without rejecting extension material;
* the *strict* hook behaves like an ordinary, exact-length tuple structure
  call and is used for the fallback after a compatible attempt fails.

The cache key always includes the table, schema version and hook mode. The
same tuple type registered for another table therefore can never borrow a
generated hook or a promotion convention from it.
"""

from __future__ import annotations

from copy import deepcopy
from typing import TYPE_CHECKING, Any

from ._errors import ReceiptValidationError
from ._schema import PositionError, ReceiptSchema
from ._sources import Extension, SourceRef

if TYPE_CHECKING:
    from cattrs import BaseConverter

LEGACY_EXTENSION_SOURCE = SourceRef("legacy_extension", "position beyond declared slots")


def _expected_description(field: Any) -> str:
    types = field.concrete_types
    names = ", ".join(getattr(t, "__name__", repr(t)) for t in types) or "None"
    return f"Optional[{names}]" if field.allows_none else names


def _coerce(field: Any, value: Any, converter: BaseConverter) -> tuple[Any, PositionError | None]:
    if field.matches(value):
        return value, None

    # Numeric strings remain the one accepted input coercion, matching the
    # historical behavior of structuring the quantity slot.
    if int in field.concrete_types and isinstance(value, str):
        try:
            return converter.structure(value, int), None
        except (TypeError, ValueError):
            pass

    reason = (
        "missing slot"
        if value is _MISSING
        else f"expected {_expected_description(field)}, got {type(value).__name__}"
    )
    return None, PositionError(field.index, _expected_description(field), reason)


class _Missing:
    """Sentinel for a slot that was not present in the raw input."""


_MISSING = _Missing()


class HookResult:
    """The output of a compatible structure attempt."""

    __slots__ = ("errors", "extensions", "values")

    def __init__(
        self,
        values: dict[str, Any],
        extensions: list[Extension],
        errors: list[PositionError],
    ) -> None:
        self.values = values
        self.extensions = extensions
        self.errors = errors


def _strict_hook(schema: ReceiptSchema, converter: BaseConverter):
    def hook(obj: Any) -> tuple[Any, ...]:
        if not isinstance(obj, (list, tuple)):
            raise ReceiptValidationError(
                "Receipt input must be a sequence",
                [PositionError(0, "sequence", f"got {type(obj).__name__}")],
            )

        errors: list[PositionError] = []
        if len(obj) > schema.length:
            errors.append(
                PositionError(
                    schema.length,
                    "end of declared tuple",
                    f"unexpected extra element at position {schema.length}",
                )
            )

        structured: list[Any] = []
        for field in schema.fields:
            raw = obj[field.index] if field.index < len(obj) else _MISSING
            value, error = _coerce(field, raw, converter)
            if error is not None:
                errors.append(error)
            structured.append(value)

        if errors:
            errors.sort(key=lambda error: error.index)
            raise ReceiptValidationError(
                f"Strict structuring of {schema.tuple_type} failed", errors
            )
        return tuple(structured)

    return hook


def _compatible_hook(schema: ReceiptSchema, converter: BaseConverter):
    def hook(obj: Any) -> HookResult:
        if not isinstance(obj, (list, tuple)):
            error = PositionError(0, "sequence", f"got {type(obj).__name__}")
            return HookResult({}, [], [error])

        values: dict[str, Any] = {}
        errors: list[PositionError] = []
        for field in schema.fields:
            if field.index < len(obj):
                value, error = _coerce(field, obj[field.index], converter)
            else:
                value, error = _coerce(field, _MISSING, converter)
            if error is not None:
                errors.append(error)
            else:
                values[field.name] = value

        extensions = [
            Extension(index, deepcopy(obj[index]), LEGACY_EXTENSION_SOURCE)
            for index in range(schema.length, len(obj))
        ]
        errors.sort(key=lambda error: error.index)
        return HookResult(values, extensions, errors)

    return hook


class ReceiptHookFactory:
    """Builds and caches receipt hooks per (table, version, mode)."""

    def __init__(self, converter: BaseConverter) -> None:
        self._converter = converter
        self._cache: dict[tuple[str, int, str], Any] = {}

    def strict(self, schema: ReceiptSchema):
        """Return the exact-length strict hook for a schema."""
        return self._get(schema, "strict", _strict_hook)

    def compatible(self, schema: ReceiptSchema):
        """Return the tolerant compatible hook for a schema."""
        return self._get(schema, "compatible", _compatible_hook)

    def cache_key(self, schema: ReceiptSchema, mode: str) -> tuple[str, int, str]:
        """The cache identity used for a schema and mode."""
        return (schema.table, schema.version, mode)

    def _get(self, schema: ReceiptSchema, mode: str, producer):
        key = self.cache_key(schema, mode)
        hook = self._cache.get(key)
        if hook is None:
            hook = producer(schema, self._converter)
            self._cache[key] = hook
        return hook
