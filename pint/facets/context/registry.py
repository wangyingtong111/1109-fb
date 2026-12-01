"""
pint.facets.context.registry
~~~~~~~~~~~~~~~~~~~~~~~~~~~~

:copyright: 2022 by Pint Authors, see AUTHORS for more details.
:license: BSD, see LICENSE for more details.
"""

from __future__ import annotations

import copy
import functools
from collections import ChainMap
from collections.abc import Callable, Generator, Iterable
from contextlib import contextmanager
from threading import RLock
from typing import Any, Generic

from ..._typing import F, Magnitude
from ...compat import TypeAlias
from ...errors import UndefinedUnitError
from ...util import UnitsContainer, find_connected_nodes, find_shortest_path, logger
from ..plain import GenericPlainRegistry, QuantityT, UnitDefinition, UnitT
from . import objects
from .definitions import ContextDefinition

# TODO: Put back annotation when possible
# registry_cache: "RegistryCache"


class ContextCacheOverlay:
    """Layer on top of the plain UnitRegistry cache, specific to a combination of
    active contexts which contain unit redefinitions.
    """

    def __init__(self, registry_cache) -> None:
        self.dimensional_equivalents = registry_cache.dimensional_equivalents
        self.root_units = {}
        self.dimensionality = registry_cache.dimensionality
        self.parse_unit = registry_cache.parse_unit
        self.conversion_factor = {}


class GenericContextRegistry(
    Generic[QuantityT, UnitT], GenericPlainRegistry[QuantityT, UnitT]
):
    """Handle of Contexts.

    Conversion between units with different dimensions according
    to previously established relations (contexts).
    (e.g. in the spectroscopy, conversion between frequency and energy is possible)

    Capabilities:

    - Register contexts.
    - Enable and disable contexts.
    - Parse @context directive.
    """

    Context: type[objects.Context] = objects.Context
    _CONTEXT_KWARGS = ("context", "contexts", "ctx", "unit_context")

    def __init__(self, **kwargs: Any) -> None:
        # Contexts with unit redefinitions temporarily replace registry-wide
        # units and caches.  Serialising scope changes keeps conversions from
        # different records from observing each other's definitions.
        self._context_lock = RLock()
        # Map context name (string) or abbreviation to context.
        self._contexts: dict[str, objects.Context] = {}
        # Stores active contexts.
        self._active_ctx = objects.ContextChain()
        # Map context chain to cache
        self._caches = {}
        # Map context chain to units override
        self._context_units = {}

        super().__init__(**kwargs)

        # Allow contexts to add override layers to the units
        self._units: ChainMap[str, UnitDefinition] = ChainMap(self._units)

    def __deepcopy__(self, memo) -> GenericContextRegistry[QuantityT, UnitT]:
        new = object.__new__(type(self))
        state = copy.deepcopy(
            {k: v for k, v in self.__dict__.items() if k != "_context_lock"}, memo
        )
        state["_context_lock"] = RLock()
        new.__dict__ = state
        new._init_dynamic_classes()
        memo[id(self)] = new
        return new

    def _register_definition_adders(self) -> None:
        super()._register_definition_adders()
        self._register_adder(ContextDefinition, self.add_context)

    def add_context(self, context: objects.Context | ContextDefinition) -> None:
        """Add a context object to the registry.

        The context will be accessible by its name and aliases.

        Notice that this method will NOT enable the context;
        see :meth:`enable_contexts`.
        """
        with self._context_lock:
            if isinstance(context, ContextDefinition):
                context = objects.Context.from_definition(
                    context, self.get_dimensionality
                )

            if not context.name:
                raise ValueError("Can't add unnamed context to registry")
            if context.name in self._contexts:
                previous = self._contexts[context.name]
                logger.warning(
                    "The name %s was already registered for another context.",
                    context.name,
                )
                for alias in previous.aliases:
                    if self._contexts.get(alias) is previous:
                        del self._contexts[alias]
            self._contexts[context.name] = context
            for alias in context.aliases:
                if alias in self._contexts:
                    logger.warning(
                        "The name %s was already registered for another context",
                        context.name,
                    )
                self._contexts[alias] = context

    def remove_context(self, name_or_alias: str) -> objects.Context:
        """Remove a context from the registry and return it.

        Notice that this methods will not disable the context;
        see :meth:`disable_contexts`.
        """
        with self._context_lock:
            context = self._contexts[name_or_alias]

            del self._contexts[context.name]
            for alias in context.aliases:
                del self._contexts[alias]

        return context

    def _build_cache(self, loaded_files=None) -> None:
        super()._build_cache(loaded_files)
        self._caches[()] = self._cache

    def _switch_context_cache_and_units(self) -> None:
        """If any of the active contexts redefine units, create variant self._cache
        and self._units specific to the combination of active contexts.
        The next time this method is invoked with the same combination of contexts,
        reuse the same variant self._cache and self._units as in the previous time.
        """
        old_cache = self._cache
        old_maps = list(self._units.maps)
        del self._units.maps[:-1]
        units_overlay = any(ctx.redefinitions for ctx in self._active_ctx.contexts)
        if not units_overlay:
            # Use the default _cache and _units
            self._cache = self._caches[()]
            return

        key = self._active_ctx.hashable()
        cached_cache = self._caches.get(key)
        cached_units = self._context_units.get(key)
        if cached_cache is not None and cached_units is not None:
            self._cache = cached_cache
            self._units.maps.insert(0, cached_units)
            return

        # First time using this specific combination of contexts and it contains
        # unit redefinitions
        base_cache = self._caches[()]
        self._cache = ContextCacheOverlay(base_cache)

        units_overlay = {}
        self._units.maps.insert(0, units_overlay)

        on_redefinition_backup = self._on_redefinition
        self._on_redefinition = "ignore"
        try:
            for ctx in reversed(self._active_ctx.contexts):
                for definition in ctx.redefinitions:
                    self._redefine(definition)
        except Exception:
            self._caches.pop(key, None)
            self._context_units.pop(key, None)
            self._cache = old_cache
            self._units.maps[:] = old_maps
            raise
        finally:
            self._on_redefinition = on_redefinition_backup

        self._caches[key] = self._cache
        self._context_units[key] = units_overlay

    def _redefine(self, definition: UnitDefinition) -> None:
        """Redefine a unit from a context"""
        # Find original definition in the UnitRegistry
        candidates = self.parse_unit_name(definition.name)
        if not candidates:
            raise UndefinedUnitError(definition.name)
        candidates_no_prefix = [c for c in candidates if not c[0]]
        if not candidates_no_prefix:
            raise ValueError(f"Can't redefine a unit with a prefix: {definition.name}")
        assert len(candidates_no_prefix) == 1
        _, name, _ = candidates_no_prefix[0]
        try:
            basedef = self._units[name]
        except KeyError:
            raise UndefinedUnitError(name)

        # Rebuild definition as a variant of the plain
        if basedef.is_base:
            raise ValueError("Can't redefine a plain unit to a derived one")

        dims_old = self._get_dimensionality(basedef.reference)
        dims_new = self._get_dimensionality(definition.reference)
        if dims_old != dims_new:
            raise ValueError(
                f"Can't change dimensionality of {basedef.name} "
                f"from {dims_old} to {dims_new} in a context"
            )

        # Do not modify in place the original definition, as (1) the context may
        # be shared by other registries, and (2) it would alter the cache key
        definition = UnitDefinition(
            name=basedef.name,
            defined_symbol=basedef.symbol,
            aliases=basedef.aliases,
            reference=definition.reference,
            converter=definition.converter,
        )

        # Write into the context-specific self._units.maps[0] and self._cache.root_units
        self.define(definition)

    def enable_contexts(
        self,
        *names_or_contexts: str | objects.Context | ContextDefinition,
        **kwargs: Any,
    ) -> None:
        """Enable contexts provided by name or by object.

        Parameters
        ----------
        *names_or_contexts :
            one or more contexts or context names/aliases
        **kwargs :
            keyword arguments for the context(s)

        Examples
        --------
        See :meth:`context`
        """

        with self._context_lock:
            # If present, copy the defaults from the containing contexts
            if self._active_ctx.defaults:
                kwargs = dict(self._active_ctx.defaults, **kwargs)

            # For each name, we first find the corresponding context
            ctxs = []
            for name in names_or_contexts:
                if isinstance(name, str):
                    ctx = self._contexts[name]
                elif isinstance(name, ContextDefinition):
                    ctx = objects.Context.from_definition(
                        name, self.get_dimensionality
                    )
                else:
                    ctx = name
                ctxs.append(ctx)

            # Check if the contexts have been checked first, if not we make sure
            # that dimensions are expressed in terms of plain dimensions.
            for ctx in ctxs:
                if ctx.checked:
                    continue
                funcs_copy = dict(ctx.funcs)
                for (src, dst), func in funcs_copy.items():
                    src_ = self._get_dimensionality(src)
                    dst_ = self._get_dimensionality(dst)
                    if src != src_ or dst != dst_:
                        ctx.remove_transformation(src, dst)
                        ctx.add_transformation(src_, dst_, func)
                ctx.checked = True

            # and create a new one with the new defaults.
            contexts = tuple(
                objects.Context.from_context(ctx, **kwargs) for ctx in ctxs
            )

            # Finally we add them to the active context.
            self._active_ctx.insert_contexts(*contexts)
            try:
                self._switch_context_cache_and_units()
            except Exception:
                self._active_ctx.remove_contexts(len(contexts))
                raise

    def disable_contexts(self, n: int | None = None) -> None:
        """Disable the last n enabled contexts.

        Parameters
        ----------
        n : int
            Number of contexts to disable. Default: disable all contexts.
        """
        with self._context_lock:
            self._active_ctx.remove_contexts(n)
            self._switch_context_cache_and_units()

    @contextmanager
    def context(
        self: GenericContextRegistry[QuantityT, UnitT],
        *names: str | objects.Context | ContextDefinition,
        **kwargs: Any,
    ) -> Generator[GenericContextRegistry[QuantityT, UnitT]]:
        """Used as a context manager, this function enables to activate a context
        which is removed after usage.

        Parameters
        ----------
        *names : name(s) of the context(s).
        **kwargs : keyword arguments for the contexts.

        Examples
        --------
        Context can be called by their name:

        >>> import pint.facets.context.objects
        >>> import pint
        >>> ureg = pint.UnitRegistry()
        >>> ureg.add_context(pint.facets.context.objects.Context("one"))
        >>> ureg.add_context(pint.facets.context.objects.Context("two"))
        >>> with ureg.context("one"):
        ...     pass

        If a context has an argument, you can specify its value as a keyword argument:

        >>> with ureg.context("one", n=1):
        ...     pass

        Multiple contexts can be entered in single call:

        >>> with ureg.context("one", "two", n=1):
        ...     pass

        Or nested allowing you to give different values to the same keyword argument:

        >>> with ureg.context("one", n=1):
        ...     with ureg.context("two", n=2):
        ...         pass

        A nested context inherits the defaults from the containing context:

        >>> with ureg.context("one", n=1):
        ...     # Here n takes the value of the outer context
        ...     with ureg.context("two"):
        ...         pass
        """
        with self._context_lock:
            # Enable the contexts.
            self.enable_contexts(*names, **kwargs)

            try:
                # After adding the context and rebuilding the graph, the registry
                # is ready to use.
                yield self
            finally:
                # Upon leaving the with statement,
                # the added contexts are removed from the active one.
                self.disable_contexts(len(names))

    @staticmethod
    def _coerce_contexts(
        value: Any,
    ) -> tuple[str | objects.Context | ContextDefinition, ...]:
        if value is None:
            return ()
        if isinstance(value, (str, objects.Context)):
            return (value,)
        if isinstance(value, Iterable):
            return tuple(value)
        return (value,)

    @staticmethod
    def _is_context_selector(value: Any) -> bool:
        if value is None or isinstance(
            value, (str, objects.Context, ContextDefinition)
        ):
            return True
        if isinstance(value, Iterable):
            return all(
                item is None
                or isinstance(item, (str, objects.Context, ContextDefinition))
                for item in value
            )
        return False

    def _extract_contexts(
        self, contexts: tuple[Any, ...], ctx_kwargs: dict[str, Any]
    ) -> tuple[str | objects.Context | ContextDefinition, ...]:
        """Collect explicit context selectors from conversion arguments.

        Contexts have historically been passed positionally to
        ``Quantity.to``/``ito``.  Accepting the same information as keywords
        makes it possible for a caller to bind a definition to an individual
        record without changing the registry's currently active context.
        """
        selected = list(contexts)
        for name in self._CONTEXT_KWARGS:
            if name in ctx_kwargs and self._is_context_selector(ctx_kwargs[name]):
                selected.extend(self._coerce_contexts(ctx_kwargs.pop(name)))
        return tuple(selected)

    def convert(
        self,
        value: Any,
        src: Any,
        dst: Any,
        inplace: bool = False,
        *contexts: Any,
        **ctx_kwargs: Any,
    ) -> Any:
        """Convert with optional per-call context selection.

        In addition to the regular keyword arguments understood by context
        transformations, a context can be selected with ``context=...``,
        ``contexts=...``, ``ctx=...`` or ``unit_context=...``.  A context as
        the fourth positional argument is also accepted for convenience.
        """
        if not isinstance(inplace, bool):
            contexts = (inplace, *contexts)
            inplace = False

        selected = self._extract_contexts(contexts, ctx_kwargs)
        if selected:
            with self.context(*selected, **ctx_kwargs):
                return super().convert(value, src, dst, inplace)

        return super().convert(value, src, dst, inplace, **ctx_kwargs)

    def with_context(self, name: str, **kwargs: Any) -> Callable[[F], F]:
        """Decorator to wrap a function call in a Pint context.

        Use it to ensure that a certain context is active when
        calling a function.

        Parameters
        ----------
        name :
            name of the context.
        **kwargs :
            keyword arguments for the context


        Returns
        -------
        callable: the wrapped function.

        Examples
        --------
        >>> @ureg.with_context("sp")
        ... def my_cool_fun(wavelength):
        ...     print(
        ...         "This wavelength is equivalent to: %s", wavelength.to("terahertz")
        ...     )
        """

        def decorator(func):
            assigned = tuple(
                attr for attr in functools.WRAPPER_ASSIGNMENTS if hasattr(func, attr)
            )
            updated = tuple(
                attr for attr in functools.WRAPPER_UPDATES if hasattr(func, attr)
            )

            @functools.wraps(func, assigned=assigned, updated=updated)
            def wrapper(*values, **wrapper_kwargs):
                with self.context(name, **kwargs):
                    return func(*values, **wrapper_kwargs)

            return wrapper

        return decorator

    def _convert(
        self,
        value: Magnitude,
        src: UnitsContainer,
        dst: UnitsContainer,
        inplace: bool = False,
        **ctx_kwargs,
    ) -> Magnitude:
        """Convert value from some source to destination units.

        In addition to what is done by the PlainRegistry,
        converts between units with different dimensions by following
        transformation rules defined in the context.

        Parameters
        ----------
        value :
            value
        src : UnitsContainer
            source units.
        dst : UnitsContainer
            destination units.
        inplace :
             (Default value = False)
        **ctx_kwargs :
            keyword arguments for the context

        Returns
        -------
        callable
            converted value
        """
        with self._context_lock:
            # If there is an active context, we look for a path connecting source and
            # destination dimensionality. If it exists, we transform the source value
            # by applying sequentially each transformation of the path.
            if self._active_ctx:
                src_dim = self._get_dimensionality(src)
                dst_dim = self._get_dimensionality(dst)

                path = find_shortest_path(self._active_ctx.graph, src_dim, dst_dim)
                if path:
                    src = self.Quantity(value, src)
                    for a, b in zip(path[:-1], path[1:]):
                        src = self._active_ctx.transform(a, b, self, src, **ctx_kwargs)

                    value, src = src._magnitude, src._units

            return super()._convert(value, src, dst, inplace, **ctx_kwargs)

    def _get_compatible_units(
        self, input_units: UnitsContainer, group_or_system: str | None = None
    ):
        src_dim = self._get_dimensionality(input_units)

        ret = super()._get_compatible_units(input_units, group_or_system)

        if self._active_ctx:
            ret = ret.copy()  # Do not alter self._cache
            nodes = find_connected_nodes(self._active_ctx.graph, src_dim)
            if nodes:
                for node in nodes:
                    ret |= self._cache.dimensional_equivalents[node]

        return ret


class ContextRegistry(
    GenericContextRegistry[objects.ContextQuantity, objects.ContextUnit]
):
    Quantity: TypeAlias = objects.ContextQuantity
    Unit: TypeAlias = objects.ContextUnit
