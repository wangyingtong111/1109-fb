"""Application-configurable, response-scoped reuse for Ninja resolvers.

Django Ninja resolves ``resolve_<field>`` methods lazily while pydantic
extracts attributes from a ``DjangoGetter`` (see :mod:`ninja.schema`).  By
default every access runs the resolver exactly as upstream (no caching).
When an application opts into the per-response reuse convention, a
:class:`ResolverReuse` store is shared by the whole validation/response round
and memoizes resolver outcomes.

The default cache key binds the resolver identity, the real source object
identity and the validation context.  A resolver may additionally declare a
``scope``/``key`` that selects its own reuse boundary.  Therefore two
companies that both expose a field named ``contact`` never share a value,
while the same relationship reached through the detail and the summary of one
response is resolved only once.  The store lives for one round/request only;
a later independent request re-reads the source.
"""

import contextlib
import contextvars
from collections.abc import Hashable, Mapping
from typing import Any, Callable, Optional

from ninja.types import DictStrAny

__all__ = [
    "REUSE_CONTEXT_KEY",
    "ResolverOptions",
    "ResolverReuse",
    "build_resolver_reuse",
    "ensure_reuse_store",
    "reuse_enabled",
    "resolver",
]

REUSE_CONTEXT_KEY = "resolver_reuse"
_REUSE_TRUE_VALUES = {"response", "request", "on", "true", "1", "yes", "enabled"}
_REUSE_FALSE_VALUES = {"off", "false", "0", "no", "disabled", ""}
_SOURCE_ID_ATTRS = ("pk", "id", "key", "code", "uuid", "slug")

#: Round store for validations driven without an explicit context dict (e.g.
#: ``Schema.model_validate(obj)`` with a schema-level opt-in).  The wrap
#: validator activates it for the duration of one validation tree.
_ROUND_STORE: "contextvars.ContextVar[Optional[ResolverReuse]]" = (
    contextvars.ContextVar("ninja_resolver_reuse_round", default=None)
)


@contextlib.contextmanager
def round_reuse_store(store: "ResolverReuse"):
    token = _ROUND_STORE.set(store)
    try:
        yield store
    finally:
        _ROUND_STORE.reset(token)


def current_round_store() -> Optional["ResolverReuse"]:
    return _ROUND_STORE.get()


def reuse_enabled(value: Any) -> bool:
    """Normalize the application-facing reuse configuration values."""
    if value is None or value is False:
        return False
    if value is True:
        return True
    if isinstance(value, ResolverReuse):
        return True
    if isinstance(value, str):
        return value.strip().lower() in _REUSE_TRUE_VALUES
    return bool(value)


def build_resolver_reuse(option: Any = None) -> Optional["ResolverReuse"]:
    """Create a fresh per-round store for an API/setting configuration.

    ``None``/``False``/``"off"`` disable reuse (the legacy behaviour).
    ``True``/``"response"`` create a new :class:`ResolverReuse` for the round.
    A zero-argument factory is called and its :class:`ResolverReuse` result
    is used.  The HTTP layer calls this once per response, so cached values
    never leak across independent requests.
    """
    if isinstance(option, str) and option.strip().lower() in _REUSE_FALSE_VALUES:
        return None
    if option is None or option is False:
        return None
    if callable(option) and not isinstance(option, ResolverReuse):
        store = option()
        return store if isinstance(store, ResolverReuse) else None
    if reuse_enabled(option):
        return ResolverReuse()
    return None


def _canonical_key(value: Any) -> Any:
    """Turn a cache dimension into a hashable, structurally stable token."""
    if value is None or isinstance(value, (bool, int, float, str, bytes)):
        return value
    if isinstance(value, Mapping):
        items = [
            (_canonical_key(key), _canonical_key(item))
            for key, item in value.items()
        ]
        try:
            items.sort(key=lambda pair: repr(pair[0]))
        except Exception:  # pragma: no cover - defensive against odd keys
            pass
        return ("__mapping__", tuple(items))
    if isinstance(value, (list, tuple)):
        return ("__sequence__", tuple(_canonical_key(item) for item in value))
    if isinstance(value, (set, frozenset)):
        return ("__set__", frozenset(_canonical_key(item) for item in value))
    if isinstance(value, Hashable):
        return value
    return ("__object__", type(value).__module__, type(value).__qualname__, id(value))


def source_identity(obj: Any) -> tuple:
    """Identify the real source relationship a resolver read from.

    Business identifiers (Django ``pk``/``id`` or fixture ``key``/``code``)
    are preferred so repeated reads of the same row/object share a key even
    when reached through different wrapper instances.  Objects without a
    stable identifier fall back to runtime identity; the source type is always
    part of the key so same-named fields on different models never collide.
    """
    cls = type(obj)
    type_token = f"{cls.__module__}.{cls.__qualname__}"
    for attr in _SOURCE_ID_ATTRS:
        try:
            attr_value = getattr(obj, attr)
        except Exception:
            continue
        if attr_value is not None and isinstance(
            attr_value, (str, int, bool, float, bytes)
        ):
            return (type_token, attr, attr_value)
    return (type_token, "__id__", id(obj))


def source_ref(obj: Any) -> DictStrAny:
    """Build a JSON-friendly provenance reference for a source object."""
    ref: DictStrAny = {"identity": list(source_identity(obj))}
    try:
        ref["repr"] = repr(obj)
    except Exception:  # pragma: no cover - repr must never break resolution
        ref["repr"] = "<unreprable source>"
    return ref


class ResolverOptions:
    """Per-resolver reuse boundary selected by a custom resolver."""

    __slots__ = ("reuse", "scope", "key_provider", "relation")

    def __init__(
        self,
        *,
        reuse: Optional[bool] = None,
        scope: Any = None,
        key: Optional[Callable[[Any], Any]] = None,
        relation: Optional[str] = None,
    ) -> None:
        self.reuse = reuse
        self.scope = scope
        self.key_provider = key
        self.relation = relation

    @property
    def forces_reuse(self) -> bool:
        """Whether the resolver explicitly opts into framework memoization."""
        return (
            self.reuse is True
            or self.key_provider is not None
            or self.scope is not None
        )


def resolver(
    *,
    reuse: Optional[bool] = None,
    scope: Any = None,
    key: Optional[Callable[[Any], Any]] = None,
    relation: Optional[str] = None,
) -> Callable[[Callable[..., Any]], Callable[..., Any]]:
    """Declare how a ``resolve_<field>`` method joins response reuse.

    The framework convention is opt-in per application/schema; this decorator
    lets an individual resolver choose its own boundary:

    * ``reuse=True`` forces framework memoization for this resolver even when
      the application did not enable the convention;
    * ``reuse=False`` keeps the legacy every-access call and lets the custom
      resolver manage its own cache/scope;
    * ``scope`` makes the resolver-selected value (a hashable or a
      ``callable(getter)``) the shared dependency boundary; the validation
      context is still part of the key so language/role rounds stay separate;
    * ``key`` replaces the whole cache key with a ``callable(getter)`` result,
      so the resolver decides the reuse boundary itself;
    * ``relation`` labels the real relationship in the provenance trace.

    It stacks with the existing ``@staticmethod`` convention in either order.
    """
    options = ResolverOptions(
        reuse=reuse, scope=scope, key=key, relation=relation
    )

    def decorate(func: Callable[..., Any]) -> Callable[..., Any]:
        target = func.__func__ if isinstance(func, staticmethod) else func
        target._ninja_resolver_options = options  # type: ignore[attr-defined]
        return func

    return decorate


class _ReuseEntry:
    __slots__ = ("key", "value", "error", "origin")

    def __init__(self, key: Any) -> None:
        self.key = key
        self.value: Any = None
        self.error: Optional[BaseException] = None
        self.origin: Optional[DictStrAny] = None


class ResolverReuse:
    """One response-round reuse store for resolver outcomes.

    Pass an instance through validation context to share it across several
    ``model_validate`` calls that belong to the same response/round::

        reuse = ResolverReuse()
        Page.model_validate(payload, context={"resolver_reuse": reuse})
        reuse.call_count      # resolver invocations this round
        reuse.provenance()    # every field use -> real source relationship

    A store is scoped to the round that created it and is never shared between
    independent requests, so a later request observes updated source data.
    Both successful values and failures are memoized: a failed common read is
    reported at every dependent use site, while a failure bound to one source
    object/scope can never overwrite or be reused by another company's read.
    """

    def __init__(self) -> None:
        self._entries: Dict[Any, _ReuseEntry] = {}
        #: One record per actual resolver invocation (cache miss).
        self.resolutions: list[DictStrAny] = []
        #: One record per field use, including cache hits and re-raised errors.
        self.accesses: list[DictStrAny] = []

    @property
    def call_count(self) -> int:
        """Number of resolver functions actually executed in this round."""
        return len(self.resolutions)

    def provenance(self) -> list[DictStrAny]:
        """Return every resolver field use with its originating relationship."""
        return [dict(access) for access in self.accesses]

    def reset(self) -> None:
        """Clear the round so the same store can drive a fresh round."""
        self._entries.clear()
        self.resolutions.clear()
        self.accesses.clear()

    def build_key(
        self,
        *,
        schema_cls: type,
        field_name: str,
        getter: Any,
        options: ResolverOptions,
        resolver: Any = None,
    ) -> Any:
        context_token = _canonical_key(getter._context)

        if options.key_provider is not None:
            # The resolver owns the whole reuse boundary: its key identifies
            # the dependency (it may fold in source and context itself).
            return ("__ninja_custom__", _canonical_key(options.key_provider(getter)))

        if options.scope is not None:
            scope_value = (
                options.scope(getter) if callable(options.scope) else options.scope
            )
            # A resolver-selected scope is the shared dependency identity;
            # the context token keeps language/role rounds separate.
            return ("__ninja_scope__", _canonical_key(scope_value), context_token)

        source = source_identity(getter._obj)
        if resolver is not None:
            func = getattr(resolver, "_func", resolver)
            resolver_ref = (
                getattr(func, "__module__", type(func).__module__),
                getattr(func, "__qualname__", getattr(func, "__name__", str(func))),
            )
        else:
            resolver_ref = (schema_cls.__name__, field_name)
        return ("__ninja_resolver__", resolver_ref, source, context_token)

    def resolve(
        self,
        *,
        resolver: Any,
        getter: Any,
        key: Any,
        schema_cls: type,
        field_name: str,
        options: ResolverOptions,
    ) -> Any:
        entry = self._entries.get(key)
        if entry is None:
            entry = _ReuseEntry(key)
            self._entries[key] = entry
            origin: DictStrAny = {
                "field": field_name,
                "schema": schema_cls.__name__,
                "relation": options.relation
                or f"{schema_cls.__name__}.{field_name}",
                "source": source_ref(getter._obj),
            }
            entry.origin = origin
            self.resolutions.append({**origin, "status": "ok"})
            try:
                value = resolver(getter)
            except Exception as exc:  # memoize the failure for all dependents
                entry.error = exc
                self.resolutions[-1]["status"] = "error"
                self.resolutions[-1]["error"] = f"{type(exc).__name__}: {exc}"
                self._record_access(
                    getter=getter,
                    field_name=field_name,
                    schema_cls=schema_cls,
                    key=key,
                    entry=entry,
                    reused=False,
                )
                raise
            entry.value = value
            self._record_access(
                getter=getter,
                field_name=field_name,
                schema_cls=schema_cls,
                key=key,
                entry=entry,
                reused=False,
            )
            return value

        self._record_access(
            getter=getter,
            field_name=field_name,
            schema_cls=schema_cls,
            key=key,
            entry=entry,
            reused=True,
        )
        if entry.error is not None:
            raise entry.error
        return entry.value

    def _record_access(
        self,
        *,
        getter: Any,
        field_name: str,
        schema_cls: type,
        key: Any,
        entry: _ReuseEntry,
        reused: bool,
    ) -> None:
        self.accesses.append(
            {
                "field": field_name,
                "schema": schema_cls.__name__,
                "use_source": source_ref(getter._obj),
                "key": repr(key),
                "reused": reused,
                "status": "error" if entry.error is not None else "ok",
                "relation": (entry.origin or {}).get("relation"),
                "origin": dict(entry.origin or {}),
            }
        )


def ensure_reuse_store(context: Any, schema_cls: type) -> None:
    """Inject a round store into a validation context when policy is on.

    Called from the Schema wrap validator before the input ``DjangoGetter``
    runs, so the same store is shared by the whole validation tree (including
    nested schemas and list items).
    """
    if not isinstance(context, dict):
        return
    existing = context.get(REUSE_CONTEXT_KEY)
    if isinstance(existing, ResolverReuse):
        return
    if existing is not None and not reuse_enabled(existing):
        return
    policy = getattr(schema_cls, "resolver_reuse", None)
    if policy is None:
        policy = schema_cls.model_config.get("resolver_reuse")
    if policy is None:
        try:
            from ninja.conf import settings as ninja_settings

            policy = getattr(ninja_settings, "RESOLVER_REUSE", None)
        except Exception:  # pragma: no cover - settings may be unavailable
            policy = None
    if reuse_enabled(policy):
        context[REUSE_CONTEXT_KEY] = ResolverReuse()


def store_for_context(context: Any) -> Optional[ResolverReuse]:
    """Return an explicit/shared store carried by a validation context."""
    if isinstance(context, dict):
        store = context.get(REUSE_CONTEXT_KEY)
        if isinstance(store, ResolverReuse):
            return store
    return None
