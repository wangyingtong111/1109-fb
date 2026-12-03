#!/usr/bin/env python3
# -*- coding: utf-8 -*-
#

import collections.abc
import contextlib
import functools
import threading
from typing import Any, Callable, Iterator, NamedTuple

from .. import errors
from ..types import DataType, _DataTypeDef
from .evidence import ResolutionTrace


class FieldBinding(NamedTuple):
    """
    A local interpretation of a single symbol, scoped to one :py:class:`SymbolView`.

    :param str source: The key (or attribute) that is read from the evaluated object.
    :param value_map: An optional directory mapping the original value to a local value. At evaluation time the
            reverse direction is applied so rules written against the original directory keep their meaning.
    :param value_type: An optional type definition that overrides the originating context's type for this symbol at
            parse time.
    """
    source: str
    value_map: collections.abc.Mapping[Any, Any] | None = None
    value_type: _DataTypeDef | None = None


def _binding_from_value(binding: FieldBinding | tuple[Any, ...] | str) -> FieldBinding:
    if isinstance(binding, str):
        return FieldBinding(binding)
    if isinstance(binding, FieldBinding):
        return binding
    if isinstance(binding, collections.abc.Sequence) and not isinstance(binding, (bytes, bytearray)):
        return FieldBinding(*binding)
    raise TypeError('field binding must be a FieldBinding, a (source[, value_map[, value_type]]) sequence or a str')


def _apply_reverse_map(value_map: collections.abc.Mapping[Any, Any], value: Any) -> Any:
    reverse = {mapped: original for original, mapped in value_map.items()}
    return reverse.get(value, value)


class SymbolView(object):
    """
    A local, non-destructive reinterpretation of the symbols that a rule chain resolves.

    A binding can rename a symbol, translate its value through a directory, or both. Symbols that are not bound
    delegate to the resolver of the originating context.
    """
    def __init__(
            self,
            bindings: collections.abc.Mapping[str, FieldBinding | tuple[Any, ...] | str] | None = None,
            *,
            base_view: 'SymbolView | None' = None
    ) -> None:
        self._bindings: dict[str, FieldBinding] = {}
        if bindings is not None:
            for symbol, binding in bindings.items():
                self.bind(symbol, binding)
        self.base_view = base_view
        self._tls = threading.local()

    def __getstate__(self) -> dict[str, Any]:
        return {'_bindings': self._bindings, 'base_view': self.base_view}

    def __setstate__(self, state: dict[str, Any]) -> None:
        self._bindings = state['_bindings']
        self.base_view = state.get('base_view')
        self._tls = threading.local()

    @property
    def symbols(self) -> frozenset[str]:
        return frozenset(self._bindings)

    def bind(
            self,
            symbol: str,
            binding: FieldBinding | tuple[Any, ...] | str,
            *,
            value_type: _DataTypeDef | None = None
    ) -> None:
        if not isinstance(symbol, str) or not symbol:
            raise ValueError('the bound symbol must be a non-empty string')
        field_binding = _binding_from_value(binding)
        if value_type is not None:
            field_binding = FieldBinding(field_binding.source, field_binding.value_map, value_type)
        if field_binding.value_type is not None and not DataType.is_definition(field_binding.value_type):
            raise TypeError('value_type must be a DataType definition')
        self._bindings[symbol] = field_binding

    def get_binding(self, symbol: str) -> FieldBinding | None:
        return self._bindings.get(symbol)

    @contextlib.contextmanager
    def trace(self) -> Iterator[list[ResolutionTrace]]:
        records: list[ResolutionTrace] = []
        previous = getattr(self._tls, 'records', None)
        self._tls.records = records
        try:
            yield records
        finally:
            self._tls.records = previous

    def _record(self, trace: ResolutionTrace) -> None:
        records = getattr(self._tls, 'records', None)
        if records is not None:
            records.append(trace)

    def resolve(self, base_resolver: Callable[[Any, str], Any], thing: Any, name: str) -> Any:
        return self.resolve_with_evidence(base_resolver, thing, name)[0]

    def resolve_with_evidence(
            self,
            base_resolver: Callable[[Any, str], Any],
            thing: Any,
            name: str
    ) -> tuple[Any, str, bool]:
        chain: list[SymbolView] = []
        view: SymbolView | None = self
        while view is not None:
            chain.append(view)
            view = view.base_view
        owner_index = None
        for index, current in enumerate(chain):
            if name in current._bindings:
                owner_index = index
                break
        if owner_index is None:
            self._record(ResolutionTrace(name, name, False))
            return base_resolver(thing, name), name, False
        owner = chain[owner_index]
        owner_binding = owner._bindings[name]
        if owner_binding.source in self._all_bound_names(chain) and owner_binding.source != name:
            value = self.resolve(base_resolver, thing, owner_binding.source)
        else:
            value = base_resolver(thing, owner_binding.source)
        translated = owner_binding.value_map is not None
        if translated:
            value = _apply_reverse_map(owner_binding.value_map, value)
        for current in chain:
            binding = current._bindings.get(name)
            if binding is None:
                continue
            current._record(ResolutionTrace(name, binding.source, bool(binding.value_map)))
        return value, owner_binding.source, translated

    @staticmethod
    def _all_bound_names(chain: list['SymbolView']) -> set[str]:
        names: set[str] = set()
        for current in chain:
            names.update(current._bindings)
        return names

    def resolve_type(self, base_type_resolver: Callable[[str], _DataTypeDef], name: str) -> _DataTypeDef:
        view: SymbolView | None = self
        while view is not None:
            binding = view._bindings.get(name)
            if binding is not None and binding.value_type is not None:
                return binding.value_type
            view = view.base_view
        return base_type_resolver(name)


class _ViewResolver(object):
    def __init__(
            self,
            view: SymbolView,
            base_resolver: Callable[[Any, str], Any],
            default_value: Any
    ) -> None:
        self.view = view
        self.base_resolver = base_resolver
        self.default_value = default_value

    def __call__(self, thing: Any, name: str) -> Any:
        return self.resolve_with_evidence(thing, name)[0]

    def resolve_with_evidence(self, thing: Any, name: str) -> tuple[Any, str, bool]:
        try:
            return self.view.resolve_with_evidence(self.base_resolver, thing, name)
        except errors.SymbolResolutionError:
            if self.default_value is errors.UNDEFINED:
                raise
            return self.default_value, name, False

    def resolution_key(self, name: str, scope: str | None = None) -> tuple[Any, ...]:
        return ('view', id(self.view), id(self.base_resolver), name, scope)

    @property
    def provider_name(self) -> str:
        bindings = ','.join(
                '{0}:{1}'.format(symbol, self.view.get_binding(symbol).source)
                for symbol in sorted(self.view.symbols)
        )
        return 'SymbolView({0})'.format(bindings)


def make_view_context(context: Any, view: SymbolView) -> Any:
    """
    Build a :py:class:`~rule_engine.engine.Context` that applies *view* on top of *context*.
    """
    from .context import Context

    base_view = getattr(context, '_rule_engine_view', None)
    root_resolver = getattr(context, '_rule_engine_root_resolver', context.resolver)
    root_type_resolver = getattr(context, '_rule_engine_root_type_resolver', context.type_resolver)
    if base_view is not None and view.base_view is None:
        view.base_view = base_view

    derived_context = Context(
            regex_flags=context.regex_flags,
            resolver=_ViewResolver(view, root_resolver, context.default_value),
            type_resolver=functools.partial(_view_resolve_type, root_type_resolver, view),
            default_timezone=context.default_timezone,
            default_value=context.default_value,
            decimal_context=context.decimal_context,
            mapping_attribute_lookup=context.mapping_attribute_lookup,
            int_max_digits=context.int_max_digits,
    )
    derived_context._rule_engine_view = view
    derived_context._rule_engine_root_resolver = root_resolver
    derived_context._rule_engine_root_type_resolver = root_type_resolver
    return derived_context


def _view_resolve_type(base_type_resolver: Callable[[str], _DataTypeDef], view: SymbolView, name: str) -> _DataTypeDef:
    return view.resolve_type(base_type_resolver, name)


def iter_rule_symbols(rule: Any) -> frozenset[str]:
    """
    Return the names of the top-level, non built-in symbols that *rule* references.
    """
    from ..ast.expression.resolution import SymbolExpression
    from ..ast.expression.control import ComprehensionExpression

    symbols: set[str] = set()
    stack: list[Any] = [rule.statement]
    seen: set[int] = set()
    excluded: set[str] = set()
    while stack:
        node = stack.pop()
        node_id = id(node)
        if node_id in seen:
            continue
        seen.add(node_id)
        if isinstance(node, SymbolExpression):
            if node.scope is None and node.name not in excluded:
                symbols.add(node.name)
            continue
        if isinstance(node, (str, bytes)) or isinstance(node, (int, float, bool)) or node is None:
            continue
        if isinstance(node, collections.abc.Mapping):
            stack.extend(node.values())
            continue
        if isinstance(node, (collections.abc.Sequence, collections.abc.Set)):
            stack.extend(node)
            continue
        attr_names: list[str] = list(getattr(node, '__dict__', {}))
        for cls in type(node).__mro__:
            attr_names.extend(getattr(cls, '__slots__', ()))
        for attr_name in dict.fromkeys(attr_names):
            if attr_name in ('context',):
                continue
            try:
                attr_value = getattr(node, attr_name)
            except AttributeError:
                continue
            if callable(attr_value):
                continue
            if isinstance(node, ComprehensionExpression) and attr_name == 'variable':
                excluded.add(attr_value)
                continue
            stack.append(attr_value)
    return frozenset(symbols)
