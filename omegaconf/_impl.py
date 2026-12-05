import copy
from contextvars import ContextVar
from typing import Any

from omegaconf import Container, DictConfig, ListConfig, Node, TupleConfig, ValueNode
from omegaconf.base import Box, UnionNode
from omegaconf.errors import (
    ConfigKeyError,
    ConfigTypeError,
    InterpolationResolutionError,
    InterpolationToMissingValueError,
)
from omegaconf.nodes import InterpolationResultNode

from ._utils import (
    _DEFAULT_MARKER_,
    _convert_opaque_missing,
    _ensure_container,
    _get_value,
    _is_missing_literal,
    is_primitive_container,
    is_structured_config,
)

_eager_resolution: ContextVar[bool] = ContextVar("eager_resolution", default=False)


def _commit_resolved(original: Node, resolved: Node) -> None:
    """
    Install the values computed in ``resolved`` into ``original`` in-place.

    ``resolved`` is the fully-resolved working copy that corresponds node for
    node to ``original``. The node identities of ``original`` (and of every
    container it contains) are preserved, so references handed out before the
    transaction keep pointing at the same objects once the new values are
    committed.
    """
    if isinstance(original, UnionNode):
        original_content = original.__dict__["_content"]
        resolved_content = resolved.__dict__["_content"]
        if isinstance(original_content, Node) and isinstance(resolved_content, Node):
            _commit_resolved(original_content, resolved_content)
        else:
            original.__dict__["_content"] = resolved_content
        return

    if not isinstance(original, Container):
        original._set_value(resolved._value())
        return

    original_content = original.__dict__["_content"]
    resolved_content = resolved.__dict__["_content"]
    if not isinstance(original_content, (dict, list)) or not isinstance(
        resolved_content, (dict, list)
    ):
        # The whole container was itself an interpolation that resolved to a
        # plain value, None, or a missing literal.
        original._set_value(resolved._value())
        return

    if isinstance(original, DictConfig):
        assert isinstance(original_content, dict)
        assert isinstance(resolved_content, dict)
        for removed_key in list(original_content.keys()):
            if removed_key not in resolved_content:
                del original_content[removed_key]
        keys = list(resolved_content.keys())
    else:
        assert isinstance(original, (ListConfig, TupleConfig))
        assert isinstance(original_content, list)
        assert isinstance(resolved_content, list)
        if isinstance(original, ListConfig):
            # Lists can gain or lose elements while tuples keep a fixed length.
            del original_content[len(resolved_content) :]
            while len(original_content) < len(resolved_content):
                original_content.append(None)
        keys = list(range(len(resolved_content)))

    for key in keys:
        old_child = original_content[key]
        new_child = resolved_content[key]
        assert isinstance(new_child, Node)

        if old_child is not None and type(old_child) is type(new_child):
            if isinstance(old_child, Box):
                _commit_resolved(old_child, new_child)
            else:
                old_child._set_value(new_child._value())
                old_child._invalidate_flags_cache()
            continue

        # The node changed shape (e.g. an interpolation node promoted to a
        # container), or a new key/index appeared: install the working node via
        # normal assignment so typing and parent links are rebuilt.
        new_child.__dict__["_parent"] = None
        if isinstance(original, TupleConfig):
            original._set_item_for_resolution(key, new_child)
        else:
            original[key] = new_child
        stored = original._get_child(key)
        if isinstance(stored, Box) and stored is not new_child:
            # Assignment may wrap the provided node (e.g. typed containers);
            # keep committing into the node actually stored.
            _commit_resolved(stored, new_child)


def _resolve_atomic(cfg: Container) -> None:
    working = copy.deepcopy(cfg)

    token = _eager_resolution.set(True)
    try:
        # Resolution happens entirely on the working copy, so a failure here
        # leaves the original config (tree and resolver cache) untouched.
        _resolve(working)

        # The commit itself can fail (e.g. a read-only node). Keep a private
        # snapshot of the original tree so a failed commit is fully undone and
        # the original config is never left half-updated.
        rollback_copy = copy.deepcopy(cfg)
        try:
            _commit_resolved(cfg, working)
        except Exception:
            # Restoring the original tree must bypass the read-only checks that
            # may have just rejected the commit; the saved flags are restored.
            readonly_states = _disable_readonly(cfg)
            _commit_resolved(cfg, rollback_copy)
            _restore_readonly(readonly_states)
            raise
        cfg._metadata.resolver_cache = working._metadata.resolver_cache
    finally:
        _eager_resolution.reset(token)


def _disable_readonly(node: Node) -> list[tuple[Node, bool | None]]:
    """Force every node writable, recording the flags to restore later."""
    states: list[tuple[Node, bool | None]] = []

    def visit(current: Node) -> None:
        states.append((current, current._get_node_flag("readonly")))
        current._set_flag("readonly", False)
        if isinstance(current, UnionNode):
            content = current.__dict__["_content"]
            if isinstance(content, Node):
                visit(content)
            return
        if not isinstance(current, Container):
            return
        content = current.__dict__["_content"]
        if isinstance(content, dict):
            children = list(content.values())
        elif isinstance(content, list):
            children = list(content)
        else:
            return
        for child in children:
            if isinstance(child, Node):
                visit(child)

    visit(node)
    return states


def _restore_readonly(states: list[tuple[Node, bool | None]]) -> None:
    for restored_node, flag in states:
        restored_node._set_flag("readonly", flag)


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
