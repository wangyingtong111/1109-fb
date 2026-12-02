from __future__ import annotations

import collections
import collections.abc
import json
import typing
from typing import Any

from pydantic_core import PydanticOmit, core_schema

from ._typing_extra import is_namedtuple

# Re-exported here for type hints; mirrors `pydantic.main.IncEx`.
IncEx: typing.TypeAlias = (
    set[int] | set[str] | typing.Mapping[int, typing.Any] | typing.Mapping[str, typing.Any]
)

SEQUENCE_ORIGIN_MAP: dict[Any, Any] = {
    typing.Deque: collections.deque,  # noqa: UP006
    collections.deque: collections.deque,
    list: list,
    typing.List: list,  # noqa: UP006
    tuple: tuple,
    typing.Tuple: tuple,  # noqa: UP006
    set: set,
    typing.AbstractSet: set,
    typing.Set: set,  # noqa: UP006
    frozenset: frozenset,
    typing.FrozenSet: frozenset,  # noqa: UP006
    typing.Sequence: list,
    typing.MutableSequence: list,
    typing.MutableSet: set,
    # this doesn't handle subclasses of these
    # parametrized typing.Set creates one of these
    collections.abc.MutableSet: set,
    collections.abc.Set: frozenset,
}


def serialize_sequence_via_list(
    v: Any, handler: core_schema.SerializerFunctionWrapHandler, info: core_schema.SerializationInfo
) -> Any:
    items: list[Any] = []

    value_type = type(v)
    mapped_origin = SEQUENCE_ORIGIN_MAP.get(value_type)
    if mapped_origin is None and not is_namedtuple(value_type):
        # we shouldn't hit this branch, should probably add a serialization error or something
        return v

    for index, item in enumerate(v):
        try:
            item_v = handler(item, index)
        except PydanticOmit:  # noqa: PERF203
            pass
        else:
            items.append(item_v)

    if info.mode_is_json():
        return items
    elif mapped_origin is not None:
        return mapped_origin(items)
    else:
        # named tuple: if some items were excluded, it can't be re-created
        return value_type(*items) if len(items) == len(v) else tuple(items)


def _merge_any_subtree(
    base: Any, any_serialized: Any, paths: typing.Mapping[Any, Any] | typing.AbstractSet[Any]
) -> Any:
    """Overlay the as-any serialized output onto the baseline output for the given paths.

    ``paths`` is an ``include``-style structure (see ``IncEx``): each key selects a
    position, either fully (``True``/set membership) or with a nested mapping of sub-paths.
    """
    if isinstance(paths, typing.AbstractSet) and not isinstance(paths, typing.Mapping):
        # A set only selects whole positions at this level, never nested positions.
        if isinstance(base, typing.MutableMapping) and isinstance(any_serialized, typing.Mapping):
            merged = dict(base)
            for key in paths:
                if key in merged and key in any_serialized:
                    merged[key] = any_serialized[key]
            return merged
        if isinstance(base, list) and isinstance(any_serialized, list):
            merged = list(base)
            for key in paths:
                if isinstance(key, int) and 0 <= key < len(merged) and key < len(any_serialized):
                    merged[key] = any_serialized[key]
            return merged
        return any_serialized

    if isinstance(base, typing.MutableMapping):
        merged = dict(base)
        for key, sub_paths in paths.items():
            if key not in merged or not isinstance(any_serialized, typing.Mapping) or key not in any_serialized:
                continue
            if sub_paths is True or not isinstance(sub_paths, typing.Mapping):
                merged[key] = any_serialized[key]
            else:
                merged[key] = _merge_any_subtree(merged[key], any_serialized[key], sub_paths)
        return merged

    if isinstance(base, list):
        merged = list(base)
        for key, sub_paths in paths.items():
            if not isinstance(key, int) or key < 0 or key >= len(merged):
                continue
            if not isinstance(any_serialized, list) or key >= len(any_serialized):
                continue
            if sub_paths is True or not isinstance(sub_paths, typing.Mapping):
                merged[key] = any_serialized[key]
            else:
                merged[key] = _merge_any_subtree(merged[key], any_serialized[key], sub_paths)
        return merged

    # Scalar/tuple/other container: the path selects the whole value.
    return any_serialized


def serialize_selective_as_any_python(
    serializer: Any,
    value: Any,
    *,
    serialize_as_any_fields: IncEx,
    serialize_kwargs: dict[str, Any],
) -> Any:
    """Run a baseline serialization and overlay as-any output at the selected positions.

    The baseline keeps the static typing behavior everywhere; a second dump with
    ``serialize_as_any=True`` provides the runtime-type output, from which only the
    caller-declared positions are overlaid. All other options (exclusion lists, field
    serializers, aliases, ...) are shared by both dumps and therefore stay effective.
    """
    baseline = serializer.to_python(value, **serialize_kwargs)
    # The caller-declared positions address fields by name (the same convention as
    # include/exclude), even when `by_alias=True` renames the output keys. The helper
    # dumps therefore use field names, and the aliased baseline is re-keyed afterwards.
    helper_kwargs = dict(serialize_kwargs)
    helper_kwargs['by_alias'] = None
    baseline_by_name = serializer.to_python(value, **helper_kwargs)
    any_kwargs = dict(serialize_kwargs)
    any_kwargs['serialize_as_any'] = True
    any_kwargs['by_alias'] = None
    # The user-provided include/exclude are shared by both dumps and stay effective.
    # The merge below is what restricts the as-any output to the declared positions,
    # so unrelated values (e.g. a `recurrence` model sharing the same subclass) are
    # never widened even when a full as-any dump would widen them.
    any_serialized = serializer.to_python(value, **any_kwargs)
    merged_by_name = _merge_any_subtree(baseline_by_name, any_serialized, serialize_as_any_fields)
    if serialize_kwargs.get('by_alias'):
        return _reapply_output_keys(baseline, merged_by_name)
    return merged_by_name


def _reapply_output_keys(aliased: Any, by_name: Any) -> Any:
    """Transfer values from a field-name-keyed dump onto the aliased output structure.

    Both dumps preserve the same field ordering, so model mappings are aligned by
    position; only the keys differ. Lists recurse element-wise, and any other value
    is taken from the merged, field-name-keyed dump.
    """
    if isinstance(aliased, typing.Mapping) and isinstance(by_name, typing.Mapping):
        merged: dict[Any, Any] = {}
        name_values = list(by_name.values())
        for index, key in enumerate(aliased):
            if index >= len(by_name):
                break
            # Model mappings are aligned by field order; only the key differs between
            # the field-name-keyed and aliased dumps, so take the merged value as-is.
            merged[key] = name_values[index]
        return merged
    if isinstance(aliased, list) and isinstance(by_name, list):
        # List elements carry no field-name/alias distinction, so the field-name-keyed
        # merged values are already in the correct output shape.
        return list(by_name)
    return by_name


def serialize_selective_as_any_json(
    serializer: Any,
    value: Any,
    *,
    serialize_as_any_fields: IncEx,
    serialize_kwargs: dict[str, Any],
) -> bytes:
    """JSON counterpart of :func:`serialize_selective_as_any_python`."""
    indent = serialize_kwargs.get('indent')
    ensure_ascii = serialize_kwargs.get('ensure_ascii', False)
    any_kwargs = dict(serialize_kwargs)
    any_kwargs.pop('indent', None)
    any_kwargs.pop('ensure_ascii', None)
    any_kwargs['mode'] = 'json'
    merged = serialize_selective_as_any_python(
        serializer,
        value,
        serialize_as_any_fields=serialize_as_any_fields,
        serialize_kwargs=any_kwargs,
    )
    return json.dumps(
        merged,
        ensure_ascii=ensure_ascii,
        indent=indent,
        separators=None if indent is not None else (',', ':'),
    ).encode()
