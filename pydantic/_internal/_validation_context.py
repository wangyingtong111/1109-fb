"""Transactional handling of user validation context inside union candidates."""

from __future__ import annotations

import copy
from collections.abc import Mapping, MutableMapping
from contextvars import ContextVar
from dataclasses import dataclass, field
from typing import Any

from pydantic_core import PydanticOmit, PydanticUseDefault, SchemaError, core_schema

_FUNCTION_SCHEMA_TYPES = {'function-before', 'function-after', 'function-plain', 'function-wrap'}


@dataclass
class _UnionContextFrame:
    context: MutableMapping[Any, Any]
    base_values: dict[Any, Any]
    base_snapshot: dict[Any, Any]
    successes: list[tuple[Any, dict[Any, Any]]] = field(default_factory=list)


_union_context_frames: ContextVar[tuple[_UnionContextFrame, ...]] = ContextVar(
    'pydantic_union_context_frames', default=()
)


def _copy_values(values: dict[Any, Any]) -> dict[Any, Any]:
    """Copy mapping values so a candidate cannot mutate objects shared with its parent."""
    try:
        return copy.deepcopy(values)
    except Exception:
        return dict(values)


def _call_handler(handler: core_schema.ValidatorFunctionWrapHandler, value: Any) -> Any:
    try:
        return handler(value)
    except SchemaError as exc:
        message = str(exc)
        if message.startswith('Uncaught Omit error'):
            raise PydanticOmit from None
        if message.startswith('Uncaught `PydanticUseDefault` exception'):
            raise PydanticUseDefault from None
        raise


def _replace_values(context: MutableMapping[Any, Any], values: dict[Any, Any]) -> None:
    context.clear()
    context.update(values)


def _values_equal(left: Any, right: Any) -> bool:
    try:
        return bool(left == right)
    except Exception:
        return left is right


def schema_uses_validation_context(schema: Any, definitions: Mapping[str, Any] | None = None) -> bool:
    """Whether a core schema contains a validator function accepting ``ValidationInfo``."""
    return _schema_uses_validation_context(schema, set(), definitions)


def _schema_uses_validation_context(
    schema: Any, seen: set[int], definitions: Mapping[str, Any] | None
) -> bool:
    if isinstance(schema, dict):
        if id(schema) in seen:
            return False
        seen.add(id(schema))

        schema_type = schema.get('type')
        if isinstance(schema_type, str) and schema_type == 'definition-ref' and definitions is not None:
            definition = definitions.get(schema.get('schema_ref'))
            if isinstance(definition, dict) and _schema_uses_validation_context(definition, seen, definitions):
                return True

        function = schema.get('function')
        if (
            isinstance(schema_type, str)
            and schema_type in _FUNCTION_SCHEMA_TYPES
            and isinstance(function, dict)
            and function.get('type') == 'with-info'
        ):
            return True

        return any(
            _schema_uses_validation_context(value, seen, definitions)
            for value in schema.values()
            if isinstance(value, (dict, list, tuple))
        )
    if isinstance(schema, (list, tuple)):
        return any(
            _schema_uses_validation_context(value, seen, definitions)
            for value in schema
            if isinstance(value, (dict, list, tuple))
        )
    return False


def _commit_winner(context: MutableMapping[Any, Any], frame: _UnionContextFrame, result: Any) -> None:
    winner = None
    for candidate_result, snapshot in frame.successes:
        if candidate_result is result:
            winner = snapshot
            break

    if winner is None:
        winner = frame.successes[-1][1] if frame.successes else frame.base_snapshot

    # Keep the original objects for values the selected candidate did not change. This avoids
    # turning unrelated, already registered context data into replacement objects.
    merged = dict(frame.base_values)
    for key in list(merged):
        if key not in winner:
            del merged[key]
    for key, value in winner.items():
        if key in frame.base_values and key in frame.base_snapshot:
            if _values_equal(frame.base_snapshot[key], value):
                continue
        merged[key] = value

    _replace_values(context, merged)


def union_context_transaction(
    value: Any,
    handler: core_schema.ValidatorFunctionWrapHandler,
    info: core_schema.ValidationInfo[Any],
) -> Any:
    """Run a union with a context frame that can commit only the selected candidate's writes."""
    context = info.context
    if not isinstance(context, MutableMapping):
        return _call_handler(handler, value)

    try:
        base_values = dict(context)
        base_snapshot = _copy_values(base_values)
    except Exception:
        return _call_handler(handler, value)

    frame = _UnionContextFrame(context=context, base_values=base_values, base_snapshot=base_snapshot)
    token = _union_context_frames.set(_union_context_frames.get() + (frame,))
    try:
        result = _call_handler(handler, value)
    except BaseException:
        _replace_values(context, base_values)
        raise
    finally:
        _union_context_frames.reset(token)

    _commit_winner(context, frame, result)
    return result


def union_choice_context(
    value: Any,
    handler: core_schema.ValidatorFunctionWrapHandler,
    info: core_schema.ValidationInfo[Any],
) -> Any:
    """Run one union candidate against a private view of the enclosing context."""
    context = info.context
    frames = _union_context_frames.get()
    if not frames or not isinstance(context, MutableMapping) or frames[-1].context is not context:
        return _call_handler(handler, value)

    frame = frames[-1]
    try:
        candidate_values = _copy_values(frame.base_snapshot)
    except Exception:
        return _call_handler(handler, value)
    _replace_values(context, candidate_values)

    try:
        result = _call_handler(handler, value)
    except BaseException:
        _replace_values(context, frame.base_values)
        raise

    frame.successes.append((result, _copy_values(dict(context))))
    return result
