"""Support for *versioned serialization*.

The same model can be serialized according to several external contracts
("versions").  Each version declares which serializer function produces its
payload and what the declared output type is.  A single core schema is built
for the model: at serialization time a small dispatcher reads the requested
version from the serialization context (or the dedicated ``version`` argument)
and forwards the value to the serializer registered for that version.

The JSON schema for a given version is generated from the *declared* return
type of that version.  Schema generation never invokes a (potentially costly)
serializer function; it only inspects the statically declared return types.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from copy import deepcopy
from typing import TYPE_CHECKING, Any, Callable, Literal

from pydantic_core import PydanticUndefined
from pydantic_core.core_schema import SerializationInfo

if TYPE_CHECKING:
    from ._decorators import Decorator

__all__ = (
    'SERIALIZATION_VERSION_CONTEXT_KEY',
    'extract_version',
    'SerializerVersionRegistry',
    'attach_registry',
    'get_registry',
    'build_versioned_core_schema',
    'get_versioned_serializer',
    'versioned_json_schema',
    'has_versioned_serializers',
)

#: Key used when the requested version is transported through the generic
#: serialization ``context`` mapping (for backwards compatibility with code
#: that only has access to a context object).
SERIALIZATION_VERSION_CONTEXT_KEY = 'serialization_version'


def extract_version(info_or_context: Any, explicit: Any = PydanticUndefined) -> str | None:
    """Resolve the requested serialization version.

    An explicitly requested version (the ``version=`` keyword forwarded through
    the public API) always wins.  Otherwise, the version is looked up in the
    serialization ``context`` when it is a mapping, first under
    :data:`SERIALIZATION_VERSION_CONTEXT_KEY` and then under the legacy
    ``'version'`` key.

    Args:
        info_or_context: A :class:`SerializationInfo`, a raw context object or
            `None`.
        explicit: The version explicitly requested by the caller.

    Returns:
        The resolved version name, or `None` when no version was requested.
    """
    if explicit is not PydanticUndefined and explicit is not None:
        return explicit

    context: Any
    if hasattr(info_or_context, 'context'):
        context = info_or_context.context
    else:
        context = info_or_context

    if isinstance(context, dict):
        version = context.get(SERIALIZATION_VERSION_CONTEXT_KEY)
        if version is None:
            version = context.get('version')
        return version
    return None


def merge_version(context: Any, version: str | None) -> Any:
    """Return a context mapping that also carries the requested ``version``.

    The generic ``context`` argument keeps working unchanged. When an explicit
    ``version`` is supplied without a mapping context, a dedicated mapping is
    created so the runtime dispatcher can resolve the version consistently.
    """
    if version is None:
        return context
    if isinstance(context, dict):
        if context.get(SERIALIZATION_VERSION_CONTEXT_KEY) == version:
            return context
        merged = dict(context)
        merged[SERIALIZATION_VERSION_CONTEXT_KEY] = version
        return merged
    if context is None:
        return {SERIALIZATION_VERSION_CONTEXT_KEY: version}
    # A non-mapping custom context is preserved; the explicit version is still
    # resolvable because the serializer is already selected for that version.
    return context


@dataclass(frozen=True, slots=True)
class _ResolvedSerializationVersion:
    """A :class:`SerializationVersion` enriched with its resolved output schema.

    The public :class:`~pydantic.SerializationVersion` only carries user-facing
    declaration data; this internal record additionally stores the core schema
    generated for its ``return_type`` while the owning model is built.
    """

    name: str
    func: Callable[..., Any]
    return_type: Any = PydanticUndefined
    mode: SerializerMode = 'plain'
    when_used: Literal['always', 'unless-none', 'json', 'json-unless-none'] = 'always'
    return_schema: Any = None
    """Core schema describing this version's output. `None` means no output
    schema was declared."""


@dataclass(slots=True)
class SerializerVersionRegistry:
    """All version declarations attached to a single field or model.

    The previously existing, unversioned serializer is kept as
    :attr:`default` so that code which never declares a version keeps working
    unchanged.
    """

    default: Decorator[Any] | None = None
    versions: dict[str, _ResolvedSerializationVersion] = field(default_factory=dict)
    default_return_schema: Any = None
    """Pre-built output core schema of the default serializer, if declared."""

    def add_version(self, version: _ResolvedSerializationVersion) -> None:
        if version.name in self.versions:
            from ..errors import PydanticUserError

            raise PydanticUserError(
                f'Duplicate serialization version {version.name!r}; each version name must be unique.',
                code='duplicate-serialization-version',
            )
        self.versions[version.name] = version

    def select(self, info: SerializationInfo) -> str | None:
        """Return the version name requested through ``info``.

        Unknown versions resolve to `None`, which selects the default
        serializer (the documented compatibility path).
        """
        version = extract_version(info)
        if version is not None and version not in self.versions:
            return None
        return version

    def return_type_for(self, version: str | None) -> Any:
        """Return the declared output type for ``version``.

        Falls back to the default serializer when ``version`` is `None`,
        preserving the historical compatibility path for hooks that do not
        declare a version-specific return type.
        """
        if version is not None and version in self.versions:
            return self.versions[version].return_type
        if self.default is not None:
            return self.default.info.return_type
        return PydanticUndefined

    def return_schema_for(self, version: str | None) -> Any:
        """Return the pre-built output core schema for ``version``.

        `None` covers both the "no output schema declared" case and the default
        serializer, preserving the historical permissive behavior.
        """
        if version is not None and version in self.versions:
            return self.versions[version].return_schema
        return self.default_return_schema

    @property
    def uses_wrap(self) -> bool:
        if self.default is not None and self.default.info.mode == 'wrap':
            return True
        return any(version.mode == 'wrap' for version in self.versions.values())


def attach_registry(dispatcher: Callable[..., Any], registry: SerializerVersionRegistry) -> Callable[..., Any]:
    """Attach a version registry to a dispatcher function.

    The attribute is read later when a per-version core schema (and therefore a
    per-version JSON schema) is produced.  Attaching it on the function keeps the
    registry reachable through the already-built core schema without any global
    registry or cache that would need clearing.
    """
    setattr(dispatcher, '__pydantic_serializer_versions__', registry)
    return dispatcher


def get_registry(node: Any) -> SerializerVersionRegistry | None:
    """Return the registry attached to a serializer function node, if any."""
    function = node.get('function') if isinstance(node, dict) else None
    if function is None:
        return None
    return getattr(function, '__pydantic_serializer_versions__', None)


def build_versioned_core_schema(
    core_schema: Any,
    version: str | None,
) -> Any:
    """Return a copy of ``core_schema`` tuned for ``version``.

    Every serializer node carrying a :class:`SerializerVersionRegistry` gets its
    ``return_schema`` replaced by the schema for the version's declared output
    type.  The transformation is purely structural: serializer functions are
    never called, so generating a schema never triggers business logic.

    Args:
        core_schema: The fully built core schema (including definitions).
        version: The requested serialization version, or `None` for the default.
    """
    cloned = deepcopy(core_schema)

    def visit(node: Any) -> None:
        if isinstance(node, dict):
            registry = get_registry(node)
            if registry is not None and node.get('type') in ('function-plain', 'function-wrap'):
                new_return_schema = registry.return_schema_for(version)
                if new_return_schema is None:
                    node.pop('return_schema', None)
                else:
                    node['return_schema'] = new_return_schema
            for value in node.values():
                visit(value)
        elif isinstance(node, list):
            for value in node:
                visit(value)

    visit(cloned)
    return cloned


def has_versioned_serializers(core_schema: Any) -> bool:
    """Whether ``core_schema`` contains at least one versioned serializer node."""
    found = False

    def visit(node: Any) -> None:
        nonlocal found
        if found:
            return
        if isinstance(node, dict):
            if get_registry(node) is not None:
                found = True
                return
            for value in node.values():
                visit(value)
        elif isinstance(node, list):
            for value in node:
                visit(value)

    visit(core_schema)
    return found


def get_versioned_serializer(
    owner: Any,
    version: str,
    *,
    cache_attr: str = '__pydantic_serializer_versions_cache__',
) -> Any:
    """Return a cached pydantic-core serializer tuned for ``version``.

    The serializer cache lives on the owning type (model class or adapter),
    keyed by version.  Repeatedly emitting an older version reuses its entry and
    never requires clearing a global cache.

    Args:
        owner: The model class or :class:`~pydantic.TypeAdapter` instance.
        version: The requested serialization version.
        cache_attr: Attribute used to store the per-version serializer cache.
    """
    from pydantic_core import SchemaSerializer

    cache: dict[str, Any] | None = getattr(owner, cache_attr, None)
    if cache is None:
        cache = {}
        setattr(owner, cache_attr, cache)

    serializer = cache.get(version)
    if serializer is None:
        versioned_schema = build_versioned_core_schema(_owner_core_schema(owner), version)
        core_config = _owner_core_config(owner)
        # Never reuse the owner's prebuilt serializer: its output types describe
        # the default schema, not this version's declared output types.
        serializer = SchemaSerializer(versioned_schema, core_config, _use_prebuilt=False)
        cache[version] = serializer
    return serializer


def versioned_json_schema(
    owner: Any,
    version: str,
    *,
    schema_generator: Any,
    by_alias: bool | None,
    ref_template: str,
    union_format: str,
) -> dict[str, Any]:
    """Generate the serialization JSON schema for ``version``.

    Only the statically declared output schemas are inspected; no serializer
    function runs, so schema generation stays free of business side effects.
    """
    versioned_schema = build_versioned_core_schema(_owner_core_schema(owner), version)
    generator = schema_generator(by_alias=by_alias, ref_template=ref_template, union_format=union_format)
    return generator.generate(versioned_schema, mode='serialization')


def _owner_core_config(owner: Any) -> Any:
    model_config = getattr(owner, 'model_config', None)
    if model_config is not None:
        from ._config import ConfigWrapper

        title = getattr(owner, '__name__', None)
        return ConfigWrapper(model_config).core_config(title=title)

    # TypeAdapter stores the resolved core config used to build its serializer.
    core_config = getattr(owner, '_core_config', None)
    if core_config is not None:
        return core_config
    return None


def _owner_core_schema(owner: Any) -> Any:
    schema = getattr(owner, '__pydantic_core_schema__', None)
    if schema is None:
        schema = owner.core_schema
    return schema
