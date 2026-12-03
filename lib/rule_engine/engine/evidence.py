#!/usr/bin/env python3
# -*- coding: utf-8 -*-
#

import contextlib
import threading
from typing import Any, Iterator, NamedTuple


class ResolutionTrace(NamedTuple):
    """
    A record of where the value of a single symbol resolution came from.

    :param str symbol: The symbol name as it appears in the rule text.
    :param str source: The key or attribute that was actually read from the object. This equals *symbol* when the
            symbol was not reinterpreted.
    :param bool translated: Whether a local directory translation was applied to the resolved value.
    """
    symbol: str
    source: str
    translated: bool = False


class FieldEvidence(NamedTuple):
    """
    A richer record of a single symbol resolution, including the value and the rule that first needed it.

    :param str symbol: The symbol name as it appears in the rule text.
    :param str source: The key or attribute that was actually read from the object.
    :param bool translated: Whether a local directory translation was applied to the resolved value.
    :param value: The value that the resolution returned.
    :param index: The position of the rule that first resolved this field in the evaluation snapshot.
    :param provider: A description of the resolver that supplied the value.
    :param bool cached: Whether this use came from the per-evaluation cache instead of another provider call.
    """
    symbol: str
    source: str
    translated: bool
    value: Any
    index: int | None = None
    provider: str | None = None
    cached: bool = False
    rule_text: str | None = None

    @property
    def name(self) -> str:
        return self.symbol

    @property
    def position(self) -> int | None:
        return self.index

    @property
    def rule_index(self) -> int | None:
        return self.index


_MISSING = object()

class EvaluationSession(object):
    """
    The per-request state shared by every rule and context that participates in one chain evaluation.

    A session owns both the resolution cache and the evidence that is copied into a receipt. Caching by the identity
    of the active provider means a field that has already been read is not read again under a later directory version.
    """
    __slots__ = ('_cache', 'current_entry', 'current_index', 'fields', 'traces')
    def __init__(self) -> None:
        self._cache: dict[Any, tuple[Any, str, bool, str | None]] = {}
        self.current_entry: Any = None
        self.current_index: int | None = None
        self.fields: list[FieldEvidence] = []
        self.traces: list[ResolutionTrace] = []

    @contextlib.contextmanager
    def rule(self, entry: Any, index: int) -> Iterator[None]:
        previous_entry, previous_index = self.current_entry, self.current_index
        self.current_entry, self.current_index = entry, index
        try:
            yield
        finally:
            self.current_entry, self.current_index = previous_entry, previous_index

    def lookup(self, key: Any) -> tuple[Any, str, bool, str | None] | object:
        return self._cache.get(key, _MISSING)

    def remember(
            self,
            key: Any,
            symbol: str,
            source: str,
            translated: bool,
            value: Any,
            provider: str | None
    ) -> None:
        self._cache[key] = (value, source, translated, provider)
        self.traces.append(ResolutionTrace(symbol, source, translated))
        rule_text = None if self.current_entry is None else self.current_entry.rule.text
        self.fields.append(FieldEvidence(
                symbol,
                source,
                translated,
                value,
                index=self.current_index,
                provider=provider,
                cached=False,
                rule_text=rule_text
        ))

    def reuse(self, key: Any, symbol: str) -> tuple[Any, str, bool, str | None]:
        value, source, translated, provider = self._cache[key]
        rule_text = None if self.current_entry is None else self.current_entry.rule.text
        self.fields.append(FieldEvidence(
                symbol,
                source,
                translated,
                value,
                index=self.current_index,
                provider=provider,
                cached=True,
                rule_text=rule_text
        ))
        return value, source, translated, provider


_TLS = threading.local()

def _session_stack() -> list[EvaluationSession]:
    if not hasattr(_TLS, 'stack'):
        _TLS.stack = []
    return _TLS.stack

@contextlib.contextmanager
def evaluation_session(session: EvaluationSession) -> Iterator[EvaluationSession]:
    stack = _session_stack()
    stack.append(session)
    try:
        yield session
    finally:
        stack.pop()

def active_session() -> EvaluationSession | None:
    stack = _session_stack()
    return stack[-1] if stack else None
