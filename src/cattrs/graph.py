"""Selective graph (shared-reference) reading mode for cattrs.

The normal structuring rules turn every nested mapping into a *new*
instance, so a document cannot describe a graph in which the same node
participates in several relationships. This module adds an opt-in reading
mode in which a document may *define* a node once, under a chosen key, and
refer back to that definition by number (or any other hashable value) from
anywhere else in the same document.

Only the explicitly registered node classes participate. Ordinary embedded
objects and plain dictionaries keep going through the regular converter
hooks, and callers do not have to add identifiers to data that does not need
sharing.

The mode is stateful for the duration of a single document only: reading the
same document twice produces fresh instances. Every error is reported with a
path taken from the *document* -- the definition site or the actual
reference site -- rather than guessed from the final object's attributes.
"""

from __future__ import annotations

from contextvars import ContextVar
from dataclasses import dataclass, field
from typing import Any, Callable, Optional, Sequence, TypeVar, Union
from typing import get_args

from attrs import NOTHING, Factory

from ._compat import (
    ExceptionGroup,
    Mapping,
    adapted_fields,
    get_origin,
    has,
)
from ._compat import is_mapping as _type_is_mapping
from .errors import BaseValidationError

__all__ = [
    "DuplicateNodeIdError",
    "GraphError",
    "GraphMode",
    "GraphReader",
    "GraphStructureError",
    "NodeDefinitionError",
    "NodeTypeMismatchError",
    "UnknownNodeReferenceError",
    "format_graph_exception",
    "transform_graph_error",
]

T = TypeVar("T")


class GraphError(Exception):
    """Base class for errors raised by the graph reading mode."""


class _PathError(GraphError):
    """A graph error tied to a path inside the source document."""

    def __init__(self, message: str, path: str) -> None:
        super().__init__(message)
        self.path = path


class NodeDefinitionError(_PathError):
    """A mapping carrying the definition or reference key is malformed."""


class DuplicateNodeIdError(_PathError):
    """The same identifier defines more than one node.

    :attr:`identifier` holds the duplicated identifier and :attr:`sources`
    lists every document path at which a definition with that identifier was
    encountered, starting with the original definition.
    """

    def __init__(self, identifier: Any, sources: Sequence[str]) -> None:
        self.identifier = identifier
        self.sources = list(sources)
        super().__init__(
            f"duplicate node identifier {identifier!r}; definitions at "
            + ", ".join(sources),
            sources[0],
        )


class UnknownNodeReferenceError(_PathError):
    """A reference points at an identifier without a matching definition."""

    def __init__(self, identifier: Any, path: str) -> None:
        self.identifier = identifier
        super().__init__(
            f"unknown node reference {identifier!r} at {path}", path
        )


class NodeTypeMismatchError(_PathError):
    """A reference resolves to a node of an incompatible type.

    :attr:`identifier` is the referenced identifier, :attr:`expected` the
    type requested at the reference site and :attr:`actual` the type found at
    the definition site.
    """

    def __init__(
        self, identifier: Any, expected: Any, actual: Any, path: str
    ) -> None:
        self.identifier = identifier
        self.expected = expected
        self.actual = actual
        super().__init__(
            f"node {identifier!r} defined as "
            f"{getattr(actual, '__name__', repr(actual))!r} cannot be "
            f"referenced as {getattr(expected, '__name__', repr(expected))!r} "
            f"at {path}",
            path,
        )


class GraphStructureError(BaseValidationError, GraphError):
    """Raised when a document cannot be fully read as a graph.

    This is an :class:`ExceptionGroup`, so one failure does not hide the
    remaining independent problems -- including ordinary field validation
    errors -- found elsewhere in the document.
    """


class _LocatedError(GraphError):
    """Wraps an ordinary structuring failure with its document path."""

    def __init__(self, original: Exception, path: str) -> None:
        super().__init__(str(original))
        self.original = original
        self.path = path


class _Sentinel:
    __slots__ = ("name",)

    def __init__(self, name: str) -> None:
        self.name = name

    def __repr__(self) -> str:
        return self.name


_NO_DEFINITION = _Sentinel("<no definition>")
_NO_ID_ATTRIBUTE = _Sentinel("<no id attribute>")


@dataclass
class _ReadState:
    """Everything scoped to reading a single document."""

    id_key: str
    ref_key: str
    use_alias: bool
    errors: list[Exception] = field(default_factory=list)
    path: list[Union[str, int]] = field(default_factory=list)
    definitions: dict[Any, Any] = field(default_factory=dict)
    definition_paths: dict[Any, str] = field(default_factory=dict)
    duplicate_ids: set[Any] = field(default_factory=set)
    fill_closures: list[tuple[Any, Callable[[Any], None]]] = field(
        default_factory=list
    )
    #: identifier -> promise placeholder for not-yet-seen definitions
    promises: dict[Any, Any] = field(default_factory=dict)
    #: (placeholder, identifier, reference path, expected type) per reference
    pending: list[tuple[Any, Any, str, type]] = field(default_factory=list)
    #: Python object id -> the identifier assigned by the source document
    node_ids: dict[int, Any] = field(default_factory=dict)

    def current_path(self) -> str:
        rendered = "$"
        for part in self.path:
            if isinstance(part, int):
                rendered += f"[{part}]"
            else:
                rendered += f".{part}"
        return rendered


_current_read: ContextVar[Optional[_ReadState]] = ContextVar(
    "cattrs_graph_read", default=None
)
_current_unstructure: ContextVar[Optional[dict[int, Any]]] = ContextVar(
    "cattrs_graph_unstructure", default=None
)


def _resolve(cl: type) -> None:
    """Resolve stringified annotations for attrs or dataclass types."""
    try:
        adapted_fields(cl)
    except NameError:
        # A dataclass defined in a local scope may not be resolvable through
        # get_type_hints; keep the class usable and let later hooks decide.
        pass

class GraphMode:
    """Implements the graph reading mode on top of a converter.

    The mode installs structure hooks for the given node classes plus thin
    sequence and mapping wrappers used for path tracking. Outside of an
    active :meth:`GraphReader.read` / :meth:`GraphReader.write` call every
    installed hook delegates to the converter's original hook, so ordinary
    data keeps following the previous rules without any identifiers.
    """

    def __init__(
        self,
        converter: Any,
        node_classes: Sequence[type],
        id_key: str,
        ref_key: str,
    ) -> None:
        self.converter = converter
        self.node_classes = tuple(node_classes)
        self.id_key = id_key
        self.ref_key = ref_key
        self._structure_fallbacks: dict[type, Callable[..., Any]] = {}
        self._unstructure_fallbacks: dict[type, Callable[..., Any]] = {}
        self._unstructure_counter = 0
        self._last_node_ids: dict[int, Any] = {}
        self._definition_cache: dict[int, dict[str, Any]] = {}
        self._install()

    def _install(self) -> None:
        for node_cls in self.node_classes:
            if not has(node_cls):
                raise TypeError(
                    f"{node_cls!r} is not an attrs or dataclass type and "
                    "cannot be used as a graph node"
                )
            _resolve(node_cls)
            self._structure_fallbacks[node_cls] = (
                self.converter.get_structure_hook(node_cls)
            )
            self._unstructure_fallbacks[node_cls] = (
                self.converter.get_unstructure_hook(node_cls)
            )

            def structure_node(
                obj: Any, cl: Any, _mode: GraphMode = self
            ) -> Any:
                return _mode._structure_node(obj, cl)

            def unstructure_node(
                obj: Any, _mode: GraphMode = self
            ) -> Any:
                return _mode._unstructure_node(obj)

            self.converter.register_structure_hook(node_cls, structure_node)
            self.converter.register_unstructure_hook(
                node_cls, unstructure_node
            )

    def begin(self) -> _ReadState:
        return _ReadState(
            id_key=self.id_key,
            ref_key=self.ref_key,
            use_alias=getattr(self.converter, "use_alias", False),
        )

    # ------------------------------------------------------------------
    # Path-tracking containers
    # ------------------------------------------------------------------
    def _structure_container(
        self, value: Any, type_: Any, state: _ReadState
    ) -> Any:
        """Structure a sequence or mapping while tracking the document path.

        Generic collection hooks are cached per type by the converter, so
        they cannot be overridden with a state-dependent predicate hook.
        Instead fields are routed here explicitly while a read is active.
        """
        args = getattr(type_, "__args__", ())
        if isinstance(value, Mapping):
            key_type = args[0] if args else str
            value_type = args[1] if len(args) > 1 else Any
            key_handler = self.converter._structure_func.dispatch(key_type)
            result = {}
            for key, item in value.items():
                state.path.append(str(key))
                try:
                    structured_key = key_handler(key, key_type)
                    result[structured_key] = self._structure_element(
                        item, value_type, state
                    )
                except Exception as exc:
                    state.errors.append(
                        _LocatedError(exc, state.current_path())
                    )
                finally:
                    state.path.pop()
            return result

        element_type = args[0] if args else Any
        result = []
        for index, element in enumerate(value):
            state.path.append(index)
            try:
                result.append(
                    self._structure_element(element, element_type, state)
                )
            except Exception as exc:
                state.errors.append(
                    _LocatedError(exc, state.current_path())
                )
                result.append(None)
            finally:
                state.path.pop()
        return result

    def _structure_element(
        self, element: Any, declared_type: Any, state: _ReadState
    ) -> Any:
        """Structure one container element.

        When the declared element type is untyped (``Any`` / a bare
        container), a mapping matching a registered node class is still
        routed through the graph hooks so definitions and references work.
        """
        if declared_type is Any:
            if isinstance(element, Mapping):
                for node_cls in self.node_classes:
                    if (
                        state.id_key in element
                        or state.ref_key in element
                    ):
                        return self._structure_node(element, node_cls)
                # An anonymous mapping inside an untyped container cannot be
                # assigned a node type reliably; leave it as a plain dict.
            return element
        handler = self.converter._structure_func.dispatch(declared_type)
        return handler(element, declared_type)

    # ------------------------------------------------------------------
    # Structuring node classes
    # ------------------------------------------------------------------
    def _structure_node(self, obj: Any, cl: type) -> Any:
        state = _current_read.get()
        if state is None:
            return self._structure_fallbacks[cl](obj, cl)

        if not isinstance(obj, Mapping):
            state.errors.append(
                NodeDefinitionError(
                    f"expected a mapping defining a {cl.__name__}, got "
                    f"{type(obj).__name__}",
                    state.current_path(),
                )
            )
            return None

        has_id = state.id_key in obj
        has_ref = state.ref_key in obj

        if has_id and has_ref:
            state.errors.append(
                NodeDefinitionError(
                    f"a mapping cannot carry both {state.id_key!r} and "
                    f"{state.ref_key!r}",
                    state.current_path(),
                )
            )
            return None

        if has_ref:
            return self._structure_reference(obj, cl, state)

        if not has_id:
            return self._structure_anonymous(obj, cl, state)

        identifier = obj[state.id_key]
        existing = state.definitions.get(identifier, _NO_DEFINITION)
        if existing is not _NO_DEFINITION:
            self._record_duplicate(identifier, state)
            return existing

        # Reuse a forward-reference promise when present so every reference
        # created before this definition keeps pointing at this exact object.
        placeholder = state.promises.pop(identifier, None)
        if placeholder is None or not isinstance(placeholder, cl):
            placeholder = self._empty_instance(cl)
        state.definitions[identifier] = placeholder
        state.definition_paths[identifier] = state.current_path()
        state.node_ids[id(placeholder)] = identifier
        state.fill_closures.append(
            (placeholder, self._build_fill(obj, cl, state))
        )
        return placeholder

    def _structure_reference(
        self, obj: Any, cl: type, state: _ReadState
    ) -> Any:
        identifier = obj[state.ref_key]
        target = state.definitions.get(identifier, _NO_DEFINITION)
        if target is not _NO_DEFINITION:
            self._check_reference_type(
                target, identifier, cl, state.current_path(), state
            )
            return target

        promise = state.promises.get(identifier)
        if promise is None:
            promise = self._empty_instance(cl)
            state.promises[identifier] = promise
        state.pending.append(
            (promise, identifier, state.current_path(), cl)
        )
        return promise

    def _check_reference_type(
        self,
        target: Any,
        identifier: Any,
        cl: type,
        ref_path: str,
        state: _ReadState,
    ) -> None:
        if not isinstance(target, cl):
            state.errors.append(
                NodeTypeMismatchError(
                    identifier, cl, type(target), ref_path
                )
            )

    def _record_duplicate(self, identifier: Any, state: _ReadState) -> None:
        if identifier in state.duplicate_ids:
            return
        state.duplicate_ids.add(identifier)
        state.errors.append(
            DuplicateNodeIdError(
                identifier,
                [
                    state.definition_paths[identifier],
                    state.current_path(),
                ],
            )
        )

    def _structure_anonymous(
        self, obj: Any, cl: type, state: _ReadState
    ) -> Any:
        try:
            return self._structure_fallbacks[cl](obj, cl)
        except Exception as exc:
            state.errors.append(_LocatedError(exc, state.current_path()))
            return None

    def _build_fill(
        self, obj: Any, cl: type, state: _ReadState
    ) -> Callable[[Any], None]:
        """Return a closure that structures and fills one definition."""
        _resolve(cl)
        converted: dict[str, Any] = {}
        located_errors: list[_LocatedError] = []
        for attribute in adapted_fields(cl):
            key = self._field_key(attribute, state)
            if key not in obj:
                if _attribute_default(attribute) is NOTHING:
                    state.path.append(attribute.name)
                    located_errors.append(
                        _LocatedError(
                            KeyError(key), state.current_path()
                        )
                    )
                    state.path.pop()
                continue
            state.path.append(attribute.name)
            try:
                raw_value = obj[key]
                if not _raw_value_matches(raw_value, attribute.type):
                    raise TypeError(
                        f"invalid value for type, expected "
                        f"{getattr(attribute.type, '__name__', attribute.type)}"
                    )
                value = self._structure_field(attribute, raw_value)
            except Exception as exc:
                located_errors.append(
                    _LocatedError(exc, state.current_path())
                )
            else:
                converted[attribute.name] = value
            finally:
                state.path.pop()

        def fill(instance: Any) -> None:
            state.errors.extend(located_errors)
            for attribute in adapted_fields(cl):
                if attribute.name in converted:
                    object.__setattr__(
                        instance, attribute.name, converted[attribute.name]
                    )
                else:
                    default = _attribute_default(attribute)
                    if default is not NOTHING:
                        object.__setattr__(instance, attribute.name, default)

        return fill

    def _structure_field(self, attribute: Any, value: Any) -> Any:
        type_ = attribute.type
        if type_ is None:
            return value
        if (
            getattr(self.converter, "_prefer_attrib_converters", False)
            and getattr(attribute, "converter", None)
        ):
            return value
        state = _current_read.get()
        if state is None:
            return self.converter._structure_func.dispatch(type_)(value, type_)
        return self._dispatch_tracked(value, type_, state)

    def _dispatch_tracked(
        self, value: Any, type_: Any, state: _ReadState
    ) -> Any:
        origin = get_origin(type_)
        is_container_type = (
            _type_is_mapping(type_)
            or origin in (list, tuple, dict, Mapping)
            or type_ in (list, tuple, dict, Mapping)
        )
        if is_container_type and isinstance(
            value, (Mapping, list, tuple)
        ):
            return self._structure_container(value, type_, state)
        if has(type_) and type_ not in self.node_classes and isinstance(
            value, Mapping
        ):
            return self._structure_plain_class(value, type_, state)
        return self.converter._structure_func.dispatch(type_)(value, type_)

    def _structure_plain_class(
        self, obj: Any, cl: type, state: _ReadState
    ) -> Any:
        """Path-tracked structuring for non-node attrs/dataclass types."""
        _resolve(cl)
        converted = {}
        for attribute in adapted_fields(cl):
            key = self._field_key(attribute, state)
            if key not in obj:
                continue
            state.path.append(attribute.name)
            try:
                raw_value = obj[key]
                if not _raw_value_matches(raw_value, attribute.type):
                    raise TypeError(
                        "invalid value for type, expected "
                        f"{getattr(attribute.type, '__name__', attribute.type)}"
                    )
                value = self._structure_field(attribute, raw_value)
                converted[attribute.name] = value
            except Exception as exc:
                state.errors.append(
                    _LocatedError(exc, state.current_path())
                )
            finally:
                state.path.pop()
        try:
            return cl(**converted)
        except Exception as exc:
            state.errors.append(_LocatedError(exc, state.current_path()))
            return None

    def _field_key(self, attribute: Any, state: _ReadState) -> str:
        if state.use_alias:
            return getattr(attribute, "alias", attribute.name)
        return attribute.name

    def _empty_instance(self, cl: type) -> Any:
        """Allocate without invoking the constructor.

        The placeholder only gives references a stable identity while the
        document is being walked. It never escapes a failed read, and a
        successful one fills every attribute before returning.
        """
        return cl.__new__(cl)

    def resolve(self, state: _ReadState) -> None:
        # First fill all concrete definitions.
        for placeholder, fill in state.fill_closures:
            fill(placeholder)
        # Then resolve every (possibly forward) reference.
        for placeholder, identifier, ref_path, cl in state.pending:
            source = state.definitions.get(identifier, _NO_DEFINITION)
            if source is _NO_DEFINITION:
                state.errors.append(
                    UnknownNodeReferenceError(identifier, ref_path)
                )
                continue
            self._check_reference_type(
                source, identifier, cl, ref_path, state
            )
            self._adopt(placeholder, source)

    def _adopt(self, placeholder: Any, source: Any) -> None:
        for attribute in adapted_fields(type(placeholder)):
            if hasattr(source, attribute.name):
                object.__setattr__(
                    placeholder,
                    attribute.name,
                    getattr(source, attribute.name),
                )

    # ------------------------------------------------------------------
    # Unstructuring
    # ------------------------------------------------------------------
    def _unstructure_node(self, obj: Any) -> Any:
        seen = _current_unstructure.get()
        if seen is None:
            return self._unstructure_fallbacks[type(obj)](obj)
        return self.write_value(obj, seen)

    def write_value(self, obj: Any, seen: dict[int, Any]) -> Any:
        """Export *obj*, defining each shared node once.

        A first traversal assigns identifiers (containers claim their listed
        nodes before edge fields); the emit traversal then writes the first
        encountered occurrence as a definition and every later occurrence --
        including cycles -- as a reference.
        """
        self._assign_identifiers(obj, seen)
        self._definition_cache = {}
        return self._emit(obj, seen, set())

    def _assign_identifiers(
        self, obj: Any, seen: dict[int, Any]
    ) -> None:
        self._assign(obj, seen, set())

    def _assign(
        self, obj: Any, seen: dict[int, Any], visited: set[int]
    ) -> None:
        if id(obj) in visited:
            return
        visited.add(id(obj))
        if isinstance(obj, self.node_classes) and id(obj) not in seen:
            seen[id(obj)] = self._identifier_for(obj, seen, id(obj))
        children = self._child_values(obj)
        # Container children claim their directly listed nodes first so a
        # node listed in a container precedes a node reached via an edge.
        for child in children:
            if isinstance(child, (list, tuple, set, frozenset, Mapping)):
                for item in self._child_values(child):
                    if (
                        isinstance(item, self.node_classes)
                        and id(item) not in seen
                    ):
                        seen[id(item)] = self._identifier_for(
                            item, seen, id(item)
                        )
        for child in children:
            self._assign(child, seen, visited)

    def _child_values(self, obj: Any) -> list[Any]:
        if has(type(obj)):
            return [
                getattr(obj, attribute.name, None)
                for attribute in adapted_fields(type(obj))
            ]
        if isinstance(obj, Mapping):
            return list(obj.values())
        if isinstance(obj, (list, tuple, set, frozenset)):
            return list(obj)
        return []

    def _emit(
        self, obj: Any, seen: dict[int, Any], emitted: set[int]
    ) -> Any:
        if isinstance(obj, self.node_classes):
            identity = id(obj)
            identifier = seen[identity]
            cached = self._definition_cache.get(identity)
            if cached is not None:
                # First listing position: hand out the prebuilt definition.
                del self._definition_cache[identity]
                return dict(cached)
            if identity in emitted:
                return {self.ref_key: identifier}
            # Mark before expanding so a cycle becomes a reference.
            emitted.add(identity)
            return self._emit_fields(obj, seen, emitted, identifier)
        if has(type(obj)):
            return self._emit_fields(obj, seen, emitted, None)
        if isinstance(obj, Mapping):
            self._predefine_listed(obj, seen, emitted)
            return {
                key: self._emit(value, seen, emitted)
                for key, value in obj.items()
            }
        if isinstance(obj, (list, tuple, set, frozenset)):
            self._predefine_listed(obj, seen, emitted)
            written = [self._emit(item, seen, emitted) for item in obj]
            return written if isinstance(obj, (list, tuple)) else set(written)
        return self.converter.unstructure(obj)

    def _predefine_listed(
        self, container: Any, seen: dict[int, Any], emitted: set[int]
    ) -> None:
        """Emit definitions for directly listed nodes, in document order.

        The bodies are built eagerly and cached, so when an element is later
        visited the cached definition is reused and scalar edges reached in
        the meantime render as references.
        """
        for item in self._child_values(container):
            if (
                isinstance(item, self.node_classes)
                and id(item) not in emitted
            ):
                emitted.add(id(item))
                self._definition_cache[id(item)] = self._build_definition(
                    item, seen
                )

    def _build_definition(
        self, obj: Any, seen: dict[int, Any]
    ) -> dict[str, Any]:
        """Build a definition body with every nested node as a reference.

        The actual definition-vs-reference choice is made later by
        :meth:`_emit`; this only captures each node's own fields.
        """
        result: dict[str, Any] = {}
        for attribute in adapted_fields(type(obj)):
            result[attribute.name] = self._build_value(
                getattr(obj, attribute.name, None), seen
            )
        result[self.id_key] = seen[id(obj)]
        return result

    def _build_value(self, value: Any, seen: dict[int, Any]) -> Any:
        if isinstance(value, self.node_classes):
            return {self.ref_key: seen[id(value)]}
        if has(type(value)):
            return {
                attribute.name: self._build_value(
                    getattr(value, attribute.name, None), seen
                )
                for attribute in adapted_fields(type(value))
            }
        if isinstance(value, Mapping):
            return {
                key: self._build_value(item, seen)
                for key, item in value.items()
            }
        if isinstance(value, (list, tuple, set, frozenset)):
            written = [self._build_value(item, seen) for item in value]
            return written if isinstance(value, (list, tuple)) else set(written)
        return self.converter.unstructure(value)

    def _emit_fields(
        self,
        obj: Any,
        seen: dict[int, Any],
        emitted: set[int],
        identifier: Any,
    ) -> dict[str, Any]:
        result: dict[str, Any] = {}
        # Container fields are emitted first so nodes they list are defined
        # at their listing position rather than via an earlier scalar edge.
        container_fields = []
        scalar_fields = []
        for attribute in adapted_fields(type(obj)):
            value = getattr(obj, attribute.name, None)
            if isinstance(value, (list, tuple, set, frozenset, Mapping)):
                container_fields.append((attribute, value))
            else:
                scalar_fields.append((attribute, value))
        for attribute, value in container_fields:
            result[attribute.name] = self._emit(value, seen, emitted)
        for attribute, value in scalar_fields:
            result[attribute.name] = self._emit(value, seen, emitted)
        if identifier is not None:
            result[self.id_key] = identifier
        return result

    def _identifier_for(
        self, obj: Any, seen: dict[int, Any], identity: int
    ) -> Any:
        documented = self._last_node_ids.get(identity, _NO_ID_ATTRIBUTE)
        if (
            documented is not _NO_ID_ATTRIBUTE
            and documented not in seen.values()
        ):
            return documented
        explicit = getattr(obj, self.id_key, _NO_ID_ATTRIBUTE)
        if explicit is not _NO_ID_ATTRIBUTE and explicit not in seen.values():
            return explicit
        while self._unstructure_counter in seen.values():
            self._unstructure_counter += 1
        identifier = self._unstructure_counter
        self._unstructure_counter += 1
        return identifier


def _attribute_default(attribute: Any) -> Any:
    default = getattr(attribute, "default", NOTHING)
    if isinstance(default, Factory):
        return default.factory()
    return default


def _raw_value_matches(value: Any, type_: Any) -> bool:
    """Check a *raw document value* against a declared field type.

    This runs before structuring, so a numeric value given for a string field
    is rejected rather than silently coerced by an attrs converter. Nested
    mappings that will become attrs/dataclass instances, reference mappings
    and generic containers are accepted structurally and validated deeper.
    """
    if value is None:
        return type_ is type(None) or type(None) in get_args(type_)
    if type_ is Any or type_ is None or isinstance(type_, str):
        return True
    origin = get_origin(type_)
    if origin is Union:
        return any(
            _raw_value_matches(value, arg) for arg in get_args(type_)
        )
    if origin in (list, tuple):
        return isinstance(value, (list, tuple))
    if origin in (dict, Mapping):
        return isinstance(value, Mapping)
    if isinstance(type_, type):
        if has(type_):
            # Nested node or plain attrs/dataclass: a mapping is the expected
            # document shape (including ``{"ref": ...}`` references).
            return isinstance(value, Mapping)
        if issubclass(type_, (int, float, str, bool, bytes)):
            # Require an exact match so e.g. 1 is not accepted for a string.
            return type(value) is type_ or (
                type_ is float and isinstance(value, int)
            )
        return isinstance(value, type_)
    return True

class GraphReader:
    """Reads documents as shared-reference graphs.

    A reader wraps a converter and installs the graph hooks on a private copy,
    so using it never changes the behavior of the converter passed in. Each
    :meth:`read` call gets a fresh registry: reading the same document again
    produces new instances rather than reusing the previous graph.

    :param converter: The converter supplying all ordinary structuring rules.
    :param node_classes: Attrs or dataclass types allowed to be shared nodes.
    :param id_key: Mapping key introducing a node definition.
    :param ref_key: Mapping key introducing a reference to a definition.
    """

    def __init__(
        self,
        converter: Any,
        node_classes: Union[type, Sequence[type]],
        id_key: str = "id",
        ref_key: str = "ref",
    ) -> None:
        if isinstance(node_classes, type):
            node_classes = (node_classes,)
        self.converter = converter.copy()
        self.id_key = id_key
        self.ref_key = ref_key
        self.mode = GraphMode(
            self.converter, tuple(node_classes), id_key, ref_key
        )

    def read(self, document: Any, cl: type[T]) -> T:
        """Structure *document* as *cl*, honoring definitions and references.

        Raises :class:`GraphStructureError` aggregating every problem found;
        on success every placeholder has been fully populated, so no empty
        object is ever returned.
        """
        state = self.mode.begin()
        token = _current_read.set(state)
        try:
            try:
                if has(cl) and cl not in self.mode.node_classes:
                    result = self.mode._structure_plain_class(
                        document, cl, state
                    )
                elif isinstance(document, (list, tuple)) or (
                    isinstance(document, Mapping)
                    and get_origin(cl) not in (None,)
                ):
                    result = self.mode._structure_container(document, cl, state)
                else:
                    result = self.converter.structure(document, cl)
            except Exception as exc:
                state.errors.append(_LocatedError(exc, state.current_path()))
                result = None
            self.mode.resolve(state)
            if state.errors:
                raise GraphStructureError(
                    "While structuring the graph", list(state.errors), cl
                )
            self.mode._last_node_ids = dict(state.node_ids)
            return result
        finally:
            _current_read.reset(token)

    def write(self, obj: Any) -> Any:
        """Export *obj*, emitting one definition per shared node.

        The second and later occurrences of the same instance become
        reference mappings instead of repeated definitions.
        """
        seen: dict[int, Any] = {}
        token = _current_unstructure.set(seen)
        try:
            return self.mode.write_value(obj, seen)
        finally:
            _current_unstructure.reset(token)


def format_graph_exception(exc: BaseException, type: Any = None) -> str:
    """Format a single graph error for :func:`transform_graph_error`."""
    if isinstance(exc, _LocatedError):
        from .v import format_exception as _format

        return _format(exc.original, type)
    if isinstance(exc, GraphError):
        return str(exc).split(" @ ", 1)[0]
    from .v import format_exception as _format

    return _format(exc, type)


def transform_graph_error(
    exc: BaseException,
    path: str = "$",
    format_exception: Callable[
        [BaseException, Any], str
    ] = format_graph_exception,
) -> list[str]:
    """Flatten a graph-reading failure into ``description @ path`` strings.

    Paths come from the source document: graph errors already carry the path
    recorded when the document was walked, so it is not rebuilt from the
    resulting object's attributes.
    """
    errors: list[str] = []
    if isinstance(exc, ExceptionGroup):
        for sub in exc.exceptions:
            errors.extend(
                transform_graph_error(sub, path, format_exception)
            )
        return errors

    located_path = getattr(exc, "path", path)
    if isinstance(exc, _LocatedError):
        located_path = exc.path
    return [f"{format_exception(exc, None)} @ {located_path}"]
