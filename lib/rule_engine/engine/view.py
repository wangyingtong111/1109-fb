#!/usr/bin/env python3
# -*- coding: utf-8 -*-
#
#  rule_engine/engine/view.py
#
#  Redistribution and use in source and binary forms, with or without
#  modification, are permitted provided that the following conditions are
#  met:
#
#  * Redistributions of source code must retain the above copyright
#    notice, this list of conditions and the following disclaimer.
#  * Redistributions in binary form must reproduce the above
#    copyright notice, this list of conditions and the following disclaimer
#    in the documentation and/or other materials provided with the
#    distribution.
#  * Neither the name of the project nor the names of its
#    contributors may be used to endorse or promote products derived from
#    this software without specific prior written permission.
#
#  THIS SOFTWARE IS PROVIDED BY THE COPYRIGHT HOLDERS AND CONTRIBUTORS
#  "AS IS" AND ANY EXPRESS OR IMPLIED WARRANTIES, INCLUDING, BUT NOT
#  LIMITED TO, THE IMPLIED WARRANTIES OF MERCHANTABILITY AND FITNESS FOR
#  A PARTICULAR PURPOSE ARE DISCLAIMED. IN NO EVENT SHALL THE COPYRIGHT
#  OWNER OR CONTRIBUTORS BE LIABLE FOR ANY DIRECT, INDIRECT, INCIDENTAL,
#  SPECIAL, EXEMPLARY, OR CONSEQUENTIAL DAMAGES (INCLUDING, BUT NOT
#  LIMITED TO, PROCUREMENT OF SUBSTITUTE GOODS OR SERVICES; LOSS OF USE,
#  DATA, OR PROFITS; OR BUSINESS INTERRUPTION) HOWEVER CAUSED AND ON ANY
#  THEORY OF LIABILITY, WHETHER IN CONTRACT, STRICT LIABILITY, OR TORT
#  (INCLUDING NEGLIGENCE OR OTHERWISE) ARISING IN ANY WAY OUT OF THE USE
#  OF THIS SOFTWARE, EVEN IF ADVISED OF THE POSSIBILITY OF SUCH DAMAGE.
#

import collections.abc
import contextlib
import functools
import threading
from typing import Any, Callable, Iterator, NamedTuple

from .. import errors
from ..types import DataType, _DataTypeDef

if __name__ == '__main__':  # pragma: no cover
    import sys
    print('This module is not intended to be executed directly.', file=sys.stderr)
    sys.exit(1)


class FieldBinding(NamedTuple):
    """
    A local interpretation of a single symbol, scoped to one :py:class:`SymbolView`. A binding only changes how the
    symbol it is named after is read; every other symbol keeps the interpretation of the context that the view was
    derived from.

    :param str source: The key (or attribute) that is read from the evaluated object. It may name another field that
            the originating context already knows how to resolve, including one that has its own type bound.
    :param value_map: An optional bidirectional directory. At evaluation time the value read from *source* is
            translated through the reverse direction of the map (``new -> old``) so that rules written against the
            original directory keep matching. For example, a directory of ``{'Engineering': 'ENG'}`` turns the
            internal code ``'ENG'`` back into the display name ``'Engineering'`` that the published rule compares
            against.
    :type value_map: :py:class:`collections.abc.Mapping`
    :param value_type: An optional type definition that overrides the originating context's type for this symbol at
            parse time. When this is omitted the type declared by the original author is preserved.
    :type value_type: :py:class:`~rule_engine.types._DataTypeDef`
    """
    source: str
    value_map: collections.abc.Mapping[Any, Any] | None = None
    value_type: _DataTypeDef | None = None


class ResolutionTrace(NamedTuple):
    """
    A record of where the value of a single symbol resolution came from, as captured inside a
    :py:meth:`SymbolView.trace` block.

    :param str symbol: The symbol name as it appears in the rule text.
    :param str source: The key or attribute that was actually read from the object. This equals *symbol* when the
            symbol is not bound by the view.
    :param bool translated: Whether a directory :py:attr:`FieldBinding.value_map` was applied to the resolved value.
    """
    symbol: str
    source: str
    translated: bool


def _binding_from_value(binding: FieldBinding | tuple[Any, ...] | str) -> FieldBinding:
    if isinstance(binding, str):
        return FieldBinding(binding)
    if isinstance(binding, FieldBinding):
        return binding
    if isinstance(binding, collections.abc.Sequence) and not isinstance(binding, (bytes, bytearray)):
        return FieldBinding(*binding)
    raise TypeError('field binding must be a FieldBinding, a (source[, value_map[, value_type]]) sequence or a str')


def _apply_reverse_map(value_map: collections.abc.Mapping[Any, Any], value: Any) -> Any:
    # the directory is stored original -> new, so evaluation translates the new value back to its original form
    reverse = {mapped: original for original, mapped in value_map.items()}
    return reverse.get(value, value)


class SymbolView(object):
    """
    A local, non-destructive reinterpretation of the symbols that a rule chain resolves. A view replaces the
    interpretation of the default directory for the symbols it binds while leaving every other symbol, and every rule
    that carries its own context, untouched. Views are the basis of :py:meth:`~rule_engine.engine.Chain.derive`,
    which produces a trial chain from a published one without modifying either.

    A binding can rename a symbol (read ``dept`` from the ``department_code`` key), translate its value through a
    directory (map the internal code ``'ENG'`` back to the display name ``'Engineering'``), or both, in which case the
    *source* may reference another field that already has its own type bound. Symbols that are not bound fall through
    to the resolver and type resolver of the originating context.

    The keys actually used while evaluating rules can be recorded with :py:meth:`trace`.
    """
    def __init__(
            self,
            bindings: collections.abc.Mapping[str, FieldBinding | tuple[Any, ...] | str] | None = None,
            *,
            base_view: 'SymbolView | None' = None
    ) -> None:
        """
        :param bindings: A mapping of symbol name to :py:class:`FieldBinding` (or the positional arguments accepted by
                one). A plain string is shorthand for a binding that only renames the symbol.
        :param base_view: An optional view whose interpretation is applied underneath this one. The resulting chain
                reads each symbol through the deepest view that binds it, with outer views recording their own
                interpretation of that symbol. This is how :py:meth:`~rule_engine.engine.Chain.derive` stacks a second
                derivation on an already derived chain without modifying either earlier view.
        """
        self._bindings: dict[str, FieldBinding] = {}
        if bindings is not None:
            for symbol, binding in bindings.items():
                self.bind(symbol, binding)
        self.base_view = base_view
        """The view that this one delegates to, or ``None`` when it interprets the original context directly."""
        self._tls = threading.local()

    def __getstate__(self) -> dict[str, Any]:
        # the thread-local trace storage is intentionally transient, so a copied or pickled view starts without one
        return {'_bindings': self._bindings, 'base_view': self.base_view}

    def __setstate__(self, state: dict[str, Any]) -> None:
        self._bindings = state['_bindings']
        self.base_view = state.get('base_view')
        self._tls = threading.local()

    @property
    def symbols(self) -> frozenset[str]:
        """The names of the symbols that this view reinterprets."""
        return frozenset(self._bindings)

    def bind(
            self,
            symbol: str,
            binding: FieldBinding | tuple[Any, ...] | str,
            *,
            value_type: _DataTypeDef | None = None
    ) -> None:
        """
        Add or replace the interpretation of *symbol*.

        :param str symbol: The symbol name as it appears in the rule text.
        :param binding: The :py:class:`FieldBinding` to apply, its positional arguments as a sequence, or the source
                key as a string.
        :param value_type: An optional parse-time type override. This takes precedence over a type supplied as part of
                a *binding* sequence.
        """
        if not isinstance(symbol, str) or not symbol:
            raise ValueError('the bound symbol must be a non-empty string')
        field_binding = _binding_from_value(binding)
        if value_type is not None:
            field_binding = FieldBinding(field_binding.source, field_binding.value_map, value_type)
        if field_binding.value_type is not None and not DataType.is_definition(field_binding.value_type):
            raise TypeError('value_type must be a DataType definition')
        self._bindings[symbol] = field_binding

    def get_binding(self, symbol: str) -> FieldBinding | None:
        """Return the :py:class:`FieldBinding` registered for *symbol*, or ``None`` when the symbol is not bound."""
        return self._bindings.get(symbol)

    @contextlib.contextmanager
    def trace(self) -> Iterator[list[ResolutionTrace]]:
        """
        Record the source of every symbol resolution made through this view while the block runs, including
        resolutions performed by rules that do not match. The same list is returned and, on exit, detached from the
        view so that nested or later evaluations start fresh.

        .. code-block:: python

           with view.trace() as traces:
               derived.evaluate(thing)
           print(traces)  # [ResolutionTrace(symbol='dept', source='dept_code', translated=True)]
        """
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
        """
        Resolve *name* against *thing*. The deepest view in the chain that binds *name* owns its directory: it reads
        the source key and translates the value into the form the published rule expects. Outer views that rebind the
        same symbol record their interpretation but do not translate the value a second time, so the rule's literal
        comparison keeps a single, well defined meaning. A view that binds a different, unchained symbol still
        resolves independently. Every view records only the symbols its own binding interpreted.
        """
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
            return base_resolver(thing, name)
        owner = chain[owner_index]
        owner_binding = owner._bindings[name]
        if owner_binding.source in self._all_bound_names(chain) and owner_binding.source != name:
            # the source may reference another bound attribute, so resolve it through the view first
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
        return value

    @staticmethod
    def _all_bound_names(chain: list['SymbolView']) -> set[str]:
        names: set[str] = set()
        for current in chain:
            names.update(current._bindings)
        return names

    def resolve_type(self, base_type_resolver: Callable[[str], _DataTypeDef], name: str) -> _DataTypeDef:
        """Return the parse-time type of *name*, honoring the outermost explicit override and otherwise the chain."""
        view: SymbolView | None = self
        while view is not None:
            binding = view._bindings.get(name)
            if binding is not None and binding.value_type is not None:
                return binding.value_type
            view = view.base_view
        return base_type_resolver(name)


def make_view_context(context: Any, view: SymbolView) -> Any:
    """
    Build a :py:class:`~rule_engine.engine.Context` that applies *view* on top of *context*. Every setting of the
    originating context is preserved; only the symbol and type resolver callbacks are wrapped so that bound symbols
    take the view's interpretation and all other symbols are resolved exactly as before. The returned context is
    picklable as long as the originating context and the view's callables are.
    """
    from .context import Context

    base_view = getattr(context, '_rule_engine_view', None)
    root_resolver = getattr(context, '_rule_engine_root_resolver', context.resolver)
    root_type_resolver = getattr(context, '_rule_engine_root_type_resolver', context.type_resolver)
    if base_view is not None and view.base_view is None:
        # the view belongs to the new derivation only (the earlier chain keeps its own), so it can adopt the prior
        # view as its base without changing either published version
        view.base_view = base_view

    derived_context = Context(
            regex_flags=context.regex_flags,
            resolver=functools.partial(_view_resolve, view, root_resolver, context.default_value),
            type_resolver=functools.partial(_view_resolve_type, view, root_type_resolver),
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


def _view_resolve(view: SymbolView, base_resolver: Callable[[Any, str], Any], default_value: Any, thing: Any, name: str) -> Any:
    try:
        return view.resolve(base_resolver, thing, name)
    except errors.SymbolResolutionError:
        # keep the originating context's missing-symbol semantics, including its default value fallback
        if default_value is errors.UNDEFINED:
            raise
        return default_value


def _view_resolve_type(view: SymbolView, base_type_resolver: Callable[[str], _DataTypeDef], name: str) -> _DataTypeDef:
    return view.resolve_type(base_type_resolver, name)


def iter_rule_symbols(rule: Any) -> frozenset[str]:
    """
    Return the names of the top-level, non built-in symbols that *rule* references. Assignment variables introduced by
    comprehensions and symbols in the built-in scope are excluded. The rule's statement is walked so the result does
    not depend on the shared symbol set that its context accumulates.
    """
    from ..ast.expression.resolution import SymbolExpression
    from ..ast.expression.control import ComprehensionExpression

    symbols: set[str] = set()
    stack: list[Any] = [rule.statement]
    seen: set[int] = set()
    # variables introduced by a comprehension are assignments, not top-level symbols resolved from the object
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
        # AST nodes store children both in instance attributes (left/right are set dynamically by BinaryExpressionBase)
        # and in slots declared anywhere along the MRO, so inspect the instance dict plus every base class's slots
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
