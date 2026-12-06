import copy
import re
from contextvars import ContextVar
from typing import Any

from omegaconf import Container, DictConfig, ListConfig, Node, TupleConfig, ValueNode
from omegaconf.errors import (
    ConfigKeyError,
    ConfigTypeError,
    InterpolationKeyError,
    InterpolationResolutionError,
    InterpolationToMissingValueError,
)
from omegaconf.nodes import InterpolationResultNode

from ._key_path import split_key
from ._utils import (
    _DEFAULT_MARKER_,
    _convert_opaque_missing,
    _ensure_container,
    _get_value,
    _is_missing_literal,
    is_primitive_container,
    is_structured_config,
)
from .grammar_parser import _node_path

_eager_resolution: ContextVar[bool] = ContextVar("eager_resolution", default=False)

# Matches simple node interpolations like `${foo.bar}` or `${..foo}` (but not
# resolver interpolations like `${ns:arg}`), capturing the interpolation key.
_NODE_INTERPOLATION_PATTERN = re.compile(r"\$\{\s*(" + _node_path + r")\s*\}")


def _resolve_owned_container(cfg: Container, value: Container) -> Container:
    parent = value._get_parent_container()
    if parent is not None and parent._get_child(value._key()) is value:
        if value._get_root() is not cfg._get_root():
            value = copy.deepcopy(value)
        _resolve(value)
    return value


def _is_recursive_container(
    value: Any,
    ancestors: set[int] | None = None,
    verified: set[int] | None = None,
) -> bool:
    if not is_primitive_container(value):
        return False
    if ancestors is None:
        ancestors = set()
    if verified is None:
        verified = set()
    value_id = id(value)
    if value_id in ancestors:
        return True
    if value_id in verified:
        return False
    ancestors.add(value_id)
    try:
        if isinstance(value, (list, tuple)):
            recursive = any(
                _is_recursive_container(item, ancestors, verified) for item in value
            )
        else:
            recursive = any(
                _is_recursive_container(item, ancestors, verified)
                for item in value.values()
            )
    finally:
        ancestors.remove(value_id)
    if not recursive:
        verified.add(value_id)
    return recursive


def _resolve_container_value(cfg: Container, key: Any) -> None:
    node = cfg._get_child(key)
    assert isinstance(node, Node)
    if node._is_interpolation():
        try:
            resolved = node._dereference_node()
        except Exception as e:
            # Attach the same key/object_type context that direct node access
            # reports, so errors surfaced through OmegaConf.resolve() stay
            # diagnosable.
            cfg._format_and_raise(key=key, value=None, cause=e)
        if isinstance(resolved, Container):
            resolved = _resolve_owned_container(cfg, resolved)
        if isinstance(resolved, InterpolationResultNode):
            resolved_value = _get_value(resolved)
            if is_primitive_container(resolved_value) or is_structured_config(
                resolved_value
            ):
                producer = resolved._get_parent_container()
                assert producer is not None
                producer_key = resolved._key()
                resolved = _materialize_resolver_container(
                    producer, producer_key, resolved_value
                )
                if producer is cfg and producer_key == key:
                    return
        if isinstance(cfg, TupleConfig) and _is_missing_literal(_get_value(resolved)):
            cfg._format_and_raise(
                key=key,
                value=_get_value(resolved),
                cause=InterpolationToMissingValueError(
                    "TupleConfig interpolation resolved to a missing value"
                ),
            )
        if isinstance(resolved, Container) and isinstance(node, ValueNode):
            if isinstance(cfg, TupleConfig):
                cfg._set_item_for_resolution(key, resolved)
            else:
                cfg[key] = resolved
        else:
            node._set_value(_get_value(resolved))
        stored = cfg._get_child(key)
        if isinstance(stored, Container):
            _resolve(stored)
    else:
        _resolve(node)


def _materialize_resolver_container(cfg: Container, key: Any, value: Any) -> Container:
    if isinstance(value, Container):
        value = _resolve_owned_container(cfg, value)
    if _is_recursive_container(value):
        cfg._format_and_raise(
            key=key,
            value=value,
            cause=InterpolationResolutionError(
                "Cannot materialize a recursive resolver result"
            ),
        )
    resolved = _ensure_container(_convert_opaque_missing(value, encode=True))
    if isinstance(cfg, TupleConfig):
        cfg._set_item_for_resolution(key, resolved)
    else:
        cfg[key] = resolved
    stored = cfg._get_child(key)
    assert isinstance(stored, Container)
    _resolve(stored)
    return stored


def _resolve(cfg: Node) -> Node:
    assert isinstance(cfg, Node)
    if cfg._is_interpolation():
        resolved = cfg._dereference_node()
        resolved_value = resolved._value()
        if isinstance(resolved, InterpolationResultNode) and is_primitive_container(
            resolved_value
        ):
            if _is_recursive_container(resolved_value):
                raise InterpolationResolutionError(
                    "Cannot materialize a recursive resolver result"
                )
            resolved_value = _convert_opaque_missing(resolved_value, encode=True)
        cfg._set_value(resolved_value)

    if isinstance(cfg, DictConfig):
        for k in list(cfg.keys()):
            _resolve_container_value(cfg, k)

    elif isinstance(cfg, (ListConfig, TupleConfig)):
        for i in range(len(cfg)):
            _resolve_container_value(cfg, i)

    return cfg


def select_value(
    cfg: Container,
    key: str,
    *,
    default: Any = _DEFAULT_MARKER_,
    throw_on_resolution_failure: bool = True,
    throw_on_missing: bool = False,
    absolute_key: bool = False,
) -> Any:
    node = select_node(
        cfg=cfg,
        key=key,
        throw_on_resolution_failure=throw_on_resolution_failure,
        throw_on_missing=throw_on_missing,
        absolute_key=absolute_key,
    )

    node_not_found = node is None
    if node_not_found or node._is_missing():
        if default is not _DEFAULT_MARKER_:
            return default
        else:
            return None

    return _get_value(node)


def select_node(
    cfg: Container,
    key: str,
    *,
    throw_on_resolution_failure: bool = True,
    throw_on_missing: bool = False,
    absolute_key: bool = False,
) -> Any:
    try:
        # for non relative keys, the interpretation can be:
        # 1. relative to cfg
        # 2. relative to the config root
        # This is controlled by the absolute_key flag. By default, such keys are relative to cfg.
        if not absolute_key and not key.startswith("."):
            key = f".{key}"

        try:
            cfg, key = cfg._resolve_key_and_root(key)
        except ConfigKeyError:
            return None

        _root, _last_key, node = cfg._select_impl(
            key,
            throw_on_missing=throw_on_missing,
            throw_on_resolution_failure=throw_on_resolution_failure,
        )
    except ConfigTypeError:
        return None

    return node


def _is_escaped_interpolation(value: str, start: int) -> bool:
    backslashes = 0
    idx = start - 1
    while idx >= 0 and value[idx] == "\\":
        backslashes += 1
        idx -= 1
    return backslashes % 2 == 1


def _apply_dependency_closure(
    source: DictConfig, copy: DictConfig, keys: list[str]
) -> None:
    """
    Pin the external dependencies of a masked copy.

    ``copy`` is a detached copy of the ``keys`` subtree of ``source``.
    Interpolations in the copy that reference nodes outside the selected
    subtree are replaced with the values they resolve to in ``source`` right
    now. Interpolations that stay inside the selected subtree are preserved
    (rewritten to relative form when absolute), so they keep tracking local
    changes made to the copy.
    """
    from .omegaconf import OmegaConf

    source_root = source._get_root()
    source_key = source._get_full_key(None)
    prefix_parts: list[str] = split_key(source_key) if source_key else []
    selected = {str(key) for key in keys}
    missing = object()  # sentinel

    replacements: list[tuple[Container, Any, Any, bool]] = []

    def escape_part(part: str) -> str:
        return part.replace(".", "\\.").replace("[", "\\[").replace("]", "\\]")

    def format_path(parts: list[str]) -> str:
        return ".".join(escape_part(part) for part in parts)

    def target_parts(raw_key: str, node_parts: list[str]) -> list[str]:
        if not raw_key.startswith("."):
            return split_key(raw_key)
        dots = len(raw_key) - len(raw_key.lstrip("."))
        if dots > len(node_parts):
            raise InterpolationKeyError(
                f"masked_copy: interpolation '${{{raw_key}}}' at "
                f"'{format_path(node_parts)}' points above the config root"
            )
        return node_parts[: len(node_parts) - dots] + split_key(raw_key[dots:])

    def is_internal(parts: list[str]) -> bool:
        return (
            len(parts) > len(prefix_parts)
            and parts[: len(prefix_parts)] == prefix_parts
            and parts[len(prefix_parts)] in selected
        )

    def resolve_external(parts: list[str], raw_key: str, node_parts: list[str]) -> Any:
        path = format_path(parts)
        resolved = OmegaConf.select(
            source_root, path, default=missing, throw_on_missing=True
        )
        if resolved is missing:
            raise InterpolationKeyError(
                f"masked_copy: dependency '{path}' not found "
                f"(referenced by '${{{raw_key}}}' at '{format_path(node_parts)}')"
            )
        if isinstance(resolved, Container):
            resolved = OmegaConf.to_container(resolved, resolve=True)
        elif isinstance(resolved, Node):
            resolved = _get_value(resolved)
        return resolved

    def relative_key(parts: list[str], node_parts: list[str]) -> str:
        # Rewrite an absolute interpolation key that targets the selected
        # subtree into a relative one, so it keeps working in the detached copy.
        parent_parts = node_parts[len(prefix_parts) : -1]
        target = parts[len(prefix_parts) :]
        common = 0
        for parent_part, target_part in zip(parent_parts, target):
            if parent_part != target_part:
                break
            common += 1
        dots = len(parent_parts) - common + 1
        return "." * dots + ".".join(escape_part(part) for part in target[common:])

    def process(value: str, node_parts: list[str]) -> tuple[str, Any]:
        matches = [
            match
            for match in _NODE_INTERPOLATION_PATTERN.finditer(value)
            if not _is_escaped_interpolation(value, match.start())
        ]
        if not matches:
            return value, missing
        new_value = value
        shift = 0
        for match in matches:
            raw_key = match.group(1)
            parts = target_parts(raw_key, node_parts)
            if is_internal(parts):
                if raw_key.startswith("."):
                    continue
                replacement = "${" + relative_key(parts, node_parts) + "}"
            else:
                resolved = resolve_external(parts, raw_key, node_parts)
                if len(matches) == 1 and match.span() == (0, len(value)):
                    return value, resolved
                if is_primitive_container(resolved):
                    raise InterpolationResolutionError(
                        f"masked_copy: cannot embed container dependency "
                        f"'{format_path(parts)}' in the string at "
                        f"'{format_path(node_parts)}'"
                    )
                replacement = str(resolved)
            start, end = match.span()
            new_value = (
                new_value[: start + shift] + replacement + new_value[end + shift :]
            )
            shift += len(replacement) - (end - start)
        return new_value, missing

    def walk(container: Container, rel_parts: list[str]) -> None:
        if isinstance(container, DictConfig):
            items = [(key, container._get_node(key)) for key in container.keys()]
        else:
            items = [(idx, container._get_node(idx)) for idx in range(len(container))]
        for key, child in items:
            if child is None:
                continue
            child_parts = rel_parts + [str(key)]
            if isinstance(child, Container) and not child._is_interpolation():
                walk(child, child_parts)
                continue
            value = child._value()
            if not (isinstance(value, str) and "${" in value):
                continue
            new_value, resolved = process(value, prefix_parts + child_parts)
            if resolved is not missing:
                replacements.append((container, key, resolved, True))
            elif new_value != value:
                replacements.append((container, key, new_value, False))

    walk(copy, [])

    for parent, key, value, replace_node in replacements:
        if replace_node:
            parent[key] = value
        else:
            node = parent._get_node(key)
            assert isinstance(node, Node)
            node._set_value(value)
