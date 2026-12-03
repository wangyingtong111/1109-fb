#!/usr/bin/env python3
# -*- coding: utf-8 -*-
#
#  rule_engine/engine/chain.py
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
import operator
import sys
import threading
from typing import Any, Iterable, Iterator, NamedTuple, TypeVar, overload

from .. import errors
from .context import Context
from .evidence import EvaluationSession, FieldEvidence, ResolutionTrace, evaluation_session
from .rule import Rule
from .view import SymbolView, iter_rule_symbols, make_view_context

class ChainEntry(NamedTuple):
    """
    A single entry within a :py:class:`.Chain`, pairing a rule with the value that is returned when it matches.

    .. versionadded:: 5.1.0
    """
    rule: Rule
    """The :py:class:`.Rule` that objects are evaluated against."""
    value: Any
    """The value that is returned by :py:meth:`.Chain.evaluate` when :py:attr:`.rule` matches."""

class ChainReceipt(NamedTuple):
    """
    A snapshot of one chain decision, including where it came from and which fields were actually resolved.

    The receipt is created from the entries and default value that were in the chain when the evaluation started.
    Reading it never evaluates a rule or calls a provider again, even if the chain changes afterwards.
    """
    value: Any
    """The value that was selected for this evaluation."""
    entry: ChainEntry | None = None
    """The entry that matched, or ``None`` when the chain default was used."""
    index: int | None = None
    """The position of :py:attr:`entry` in the evaluation snapshot, or ``None`` for a default result."""
    matched: bool = False
    """Whether an entry matched."""
    used_default: bool = False
    """Whether no entry matched and the chain's default value was used."""
    default_value: Any = errors.UNDEFINED
    """The chain's default value at the time the evaluation started."""
    entries: tuple[ChainEntry, ...] = ()
    """The entries that were considered by this evaluation."""
    evidence: tuple[ResolutionTrace, ...] = ()
    """The source of every field that was resolved for the first time by this evaluation."""
    fields: tuple[FieldEvidence, ...] = ()
    """Every resolution performed by this evaluation, including cached reuses by later rules."""

    def __repr__(self) -> str:
        if self.entry is None:
            if self.used_default:
                return "<{0} value={1!r} default=True >".format(self.__class__.__name__, self.value)
            return "<{0} value={1!r} matched=False >".format(self.__class__.__name__, self.value)
        return "<{0} value={1!r} index={2} >".format(self.__class__.__name__, self.value, self.index)

    def __reduce__(self):
        # a receipt is a decision record, not a live view of the chain. Keep the rule text and values so it can be
        # stored even when the chain's resolver or context is not itself picklable.
        entry_index = self.index if self.entry is not None else None
        entries = tuple((entry.rule.text, entry.value) for entry in self.entries)
        return (
                _rebuild_chain_receipt,
                (
                        self.value,
                        entry_index,
                        self.matched,
                        self.used_default,
                        self.default_value,
                        entries,
                        self.evidence,
                        self.fields,
                )
        )

    @property
    def rule(self) -> Rule | None:
        """The rule of :py:attr:`entry`, or ``None`` for a default result."""
        return None if self.entry is None else self.entry.rule

    @property
    def rule_text(self) -> str | None:
        return None if self.entry is None else self.entry.rule.text

    @property
    def entry_text(self) -> str | None:
        return self.rule_text

    @property
    def matched_entry(self) -> ChainEntry | None:
        return self.entry

    @property
    def selected_entry(self) -> ChainEntry | None:
        return self.entry

    @property
    def business_value(self) -> Any:
        return self.value

    @property
    def outcome(self) -> Any:
        return self.value

    @property
    def position(self) -> int | None:
        return self.index

    @property
    def ordinal(self) -> int | None:
        return self.index

    @property
    def entry_index(self) -> int | None:
        return self.index

    @property
    def rule_position(self) -> int | None:
        return self.index

    @property
    def is_default(self) -> bool:
        return self.used_default

    @property
    def default(self) -> bool:
        return self.used_default

    @property
    def default_used(self) -> bool:
        return self.used_default

    @property
    def default_result(self) -> Any:
        return self.default_value

    @property
    def is_match(self) -> bool:
        return self.matched

    @property
    def group(self) -> Any:
        return self.value

    @property
    def result(self) -> Any:
        return self.value

    @property
    def traces(self) -> tuple[ResolutionTrace, ...]:
        return self.evidence

    @property
    def trace(self) -> tuple[ResolutionTrace, ...]:
        return self.evidence

    @property
    def provenance(self) -> tuple[ResolutionTrace, ...]:
        return self.evidence

    @property
    def sources(self) -> tuple[str, ...]:
        return tuple(trace.source for trace in self.evidence)

    @property
    def evidence_map(self) -> dict[str, str]:
        return {trace.symbol: trace.source for trace in self.evidence}

    @property
    def resolutions(self) -> tuple[FieldEvidence, ...]:
        return self.fields

    @property
    def field_map(self) -> dict[str, tuple[FieldEvidence, ...]]:
        mapped: dict[str, list[FieldEvidence]] = {}
        for field in self.fields:
            mapped.setdefault(field.symbol, []).append(field)
        return {name: tuple(entries) for name, entries in mapped.items()}

    @property
    def reason(self) -> str:
        if self.used_default:
            return 'default'
        if not self.matched:
            return 'unmatched'
        return 'match'

    @property
    def explanation(self) -> str:
        if self.used_default:
            return 'no rule matched; the default value was used'
        if not self.matched:
            return 'no rule matched; no default value was used'
        return 'rule {0!r} matched at position {1}'.format(self.entry.rule.text, self.index)

    @property
    def default_explanation(self) -> str | None:
        return self.explanation if self.used_default else None

    @property
    def default_reason(self) -> str | None:
        return 'no rule matched' if self.used_default else None

    def as_tuple(self) -> tuple[Any, ChainEntry | None, int | None]:
        """Return the business value, matched entry and snapshot position as a 3-tuple."""
        return self.value, self.entry, self.index

    def as_dict(self) -> dict[str, Any]:
        """Return the decision fields as a dictionary."""
        return {
                'value': self.value,
                'entry': self.entry,
                'rule': self.rule,
                'index': self.index,
                'position': self.index,
                'matched': self.matched,
                'used_default': self.used_default,
                'default_value': self.default_value,
                'entries': self.entries,
                'evidence': self.evidence,
                'fields': self.fields,
        }

def _rebuild_chain_receipt(
        value: Any,
        entry_index: int | None,
        matched: bool,
        used_default: bool,
        default_value: Any,
        entries: tuple[tuple[str, Any], ...],
        evidence: tuple[ResolutionTrace, ...],
        fields: tuple[FieldEvidence, ...]
) -> ChainReceipt:
    context = Context()
    restored_entries = tuple(ChainEntry(Rule(text, context=context), entry_value) for text, entry_value in entries)
    entry = None if entry_index is None else restored_entries[entry_index]
    return ChainReceipt(
            value=value,
            entry=entry,
            index=entry_index,
            matched=matched,
            used_default=used_default,
            default_value=default_value,
            entries=restored_entries,
            evidence=evidence,
            fields=fields
    )

def _check_rule(rule: Any, name: str = 'chain rule') -> None:
    if not isinstance(rule, (str, Rule)):
        raise TypeError("{0} must be a str or Rule instance, not {1}".format(name, type(rule).__name__))

def _unpack_entry(position: int, entry: Any) -> tuple[Any, Any]:
    # only accept real sequences, iterating a str or mapping would silently split it into a bogus (rule, value) pair
    if not isinstance(entry, collections.abc.Sequence) or isinstance(entry, (str, bytes, bytearray)):
        raise TypeError("chain entry #{0} must be a (rule, value) pair, not {1}".format(
                position,
                type(entry).__name__
        ))
    if len(entry) != 2:
        raise ValueError("chain entry #{0} has length {1}; 2 is required".format(position, len(entry)))
    _check_rule(entry[0], "chain entry #{0} rule".format(position))
    return entry[0], entry[1]

_ChainT = TypeVar('_ChainT', bound='Chain')

class Chain(object):
    """
    An ordered collection of rules, each of which is paired with a value. An object is evaluated against each rule in
    order and the value of the first rule that matches it is returned, much like a packet traversing a chain in iptables
    where the value is the target (e.g. ``ACCEPT`` or ``DROP``) and the default value is the chain's policy.

    A rule matches when :py:meth:`.Rule.matches` returns a truthy value. Exceptions raised while evaluating a rule, such
    as a :py:exc:`~rule_engine.errors.SymbolResolutionError`, are not caught and stop the evaluation.

    Evaluating a chain does not acquire a lock. Each evaluation uses the entries that were present when it started, so
    one thread can modify a chain while others are evaluating it. Modifications are serialized so concurrent changes
    are not lost, however adding or removing an entry copies the others, so a large chain is best built by passing its
    entries to the constructor. A chain should not be modified from a ``__del__`` method or a :py:mod:`weakref`
    finalizer because the garbage collector can run them while a modification is in progress, which would deadlock.
    A chain can be pickled as long as its context, rules and values can be.

    Indexes start at 0, unlike the rule numbers used by iptables, and negative indexes count from the end of the chain.
    Slicing a chain returns a new chain with the entries in the slice and the same :py:attr:`.default_value` and
    :py:attr:`.context`. Adding or removing entries in either chain afterwards does not change the other.

    .. versionadded:: 5.1.0
    """
    def __init__(
            self,
            entries: Iterable[tuple[Rule | str, Any]] | None = None,
            *,
            default_value: Any = errors.UNDEFINED,
            context: Context | None = None,
            receipt: bool = False
    ) -> None:
        """
        :param entries: An optional iterable of ``(rule, value)`` pairs to initialize the chain with, in order. Each
                rule can be either a :py:class:`.Rule` instance or the text of one, which will be compiled using
                *context*.
        :param default_value: The value that :py:meth:`.evaluate` returns when no rule matches. If this is
                :py:data:`~rule_engine.errors.UNDEFINED` (the default), a
                :py:exc:`~rule_engine.errors.ChainExhaustedError` is raised instead.
        :param context: The context to use for compiling rules that are specified as text. If not specified, a new
                default :py:class:`.Context` is created and shared by all of them. :py:class:`.Rule` instances are used
                as-is and keep their own context.
        :type context: :py:class:`.Context`
        :param bool receipt: Make :py:meth:`.evaluate` return a :py:class:`.ChainReceipt` by default. This is an
                opt-in convenience for callers that always need the decision snapshot.
        """
        if context is None:
            context = Context()
        self._lock = threading.Lock()
        self.context = context
        """The context that is used for compiling rules that are specified as text."""
        self.view: SymbolView | None = None
        """The :py:class:`.SymbolView` that a :py:meth:`.derive` call applied to this chain, or ``None``."""
        self.default_value = default_value
        """The *default_value* parameter from :py:meth:`~__init__`."""
        self._receipt_default = bool(receipt)
        """Whether :py:meth:`.evaluate` returns a :py:class:`.ChainReceipt` by default."""
        self._entries: tuple[ChainEntry, ...] = ()
        if entries is not None:
            # validate every entry before compiling any of them so an invalid one doesn't add symbols to the context
            pairs = [_unpack_entry(position, entry) for position, entry in enumerate(entries)]
            self._entries = tuple(self._new_entry(rule, value) for rule, value in pairs)

    @overload
    def __getitem__(self, index: int) -> ChainEntry: ...

    @overload
    def __getitem__(self: _ChainT, index: slice) -> _ChainT: ...

    def __getitem__(self, index: int | slice) -> 'ChainEntry | Chain':
        if isinstance(index, slice):
            chain = self.__class__(
                    default_value=self.default_value,
                    context=self.context,
                    receipt=self._receipt_default
            )
            # the entries are immutable so the new chain can share them
            chain._entries = self._entries[index]
            return chain
        index = operator.index(index)
        try:
            return self._entries[index]
        except IndexError:
            raise IndexError('chain index out of range') from None

    def __getstate__(self) -> dict[str, Any]:
        return {
                'context': self.context,
                'default_value': self.default_value,
                'entries': self._entries,
                'receipt': self._receipt_default,
                'view': self.view
        }

    def __iter__(self) -> Iterator[ChainEntry]:
        # return the tuple's iterator directly so the entries are captured when iter() is called
        return iter(self._entries)

    def __len__(self) -> int:
        return len(self._entries)

    def __repr__(self) -> str:
        return "<{0} entries={1} default_value={2!r} >".format(
                self.__class__.__name__,
                len(self._entries),
                self.default_value
        )

    def __setstate__(self, state: dict[str, Any]) -> None:
        self.context = state['context']
        self.default_value = state['default_value']
        self._entries = state['entries']
        self._receipt_default = state.get('receipt', False)
        self.view = state.get('view')
        # recreate the lock which can not be pickled
        self._lock = threading.Lock()

    def _new_entry(self, rule: Rule | str, value: Any) -> ChainEntry:
        _check_rule(rule)
        if isinstance(rule, str):
            rule = Rule(rule, context=self.context)
        return ChainEntry(rule, value)

    def derive(self: _ChainT, view: SymbolView) -> _ChainT:
        """
        Derive a trial chain that reinterprets the shared context's symbols through *view*.

        The original chain is never modified. Rules that were compiled against :py:attr:`.context` and that reference
        a symbol bound by *view* are recompiled in the derived context; prebuilt :py:class:`.Rule` instances keep
        their own context. If any recompile fails, the exception propagates and this chain remains usable as it was.

        :param view: The local symbol interpretation to apply.
        :type view: :py:class:`.SymbolView`
        :return: A new chain with the same entries, order and default value.
        """
        if not isinstance(view, SymbolView):
            raise TypeError('view must be a SymbolView instance, not {0}'.format(type(view).__name__))
        derived_context = make_view_context(self.context, view)
        bound_symbols = view.symbols
        derived_entries: list[ChainEntry] = []
        for entry in self._entries:
            rule = entry.rule
            if rule.context is self.context and bound_symbols.intersection(iter_rule_symbols(rule)):
                rule = rule.__class__(rule.text, context=derived_context)
            derived_entries.append(ChainEntry(rule, entry.value))
        derived = self.__class__(
                default_value=self.default_value,
                context=derived_context,
                receipt=self._receipt_default
        )
        derived._entries = tuple(derived_entries)
        derived.view = view
        return derived

    def append(self, rule: Rule | str, value: Any) -> ChainEntry:
        """
        Add a new entry to the end of the chain, like ``iptables --append``.

        :param rule: The rule for the new entry, either a :py:class:`.Rule` instance or the text of one, which will be
                compiled using :py:attr:`.context`.
        :param value: The value to return when *rule* matches.
        :return: The new entry.
        :rtype: :py:class:`.ChainEntry`
        """
        entry = self._new_entry(rule, value)
        with self._lock:
            self._entries = self._entries + (entry,)
        return entry

    def delete(self, index: int) -> ChainEntry:
        """
        Remove the entry at *index* from the chain, like ``iptables --delete``. Indexes start at 0 and negative indexes
        count from the end of the chain.

        :param int index: The index of the entry to remove.
        :return: The entry that was removed.
        :rtype: :py:class:`.ChainEntry`
        :raises IndexError: There is no entry at *index*.
        """
        index = operator.index(index)
        with self._lock:
            entries = list(self._entries)
            try:
                entry = entries.pop(index)
            except (IndexError, OverflowError):
                raise IndexError('chain index out of range') from None
            self._entries = tuple(entries)
        return entry

    def evaluate(
            self,
            thing: Any,
            receipt: bool | None = None,
            *,
            with_receipt: bool = False,
            include_receipt: bool = False,
            return_receipt: bool = False,
            return_details: bool = False,
            detail: bool = False,
            detailed: bool = False,
            details: bool = False,
            with_details: bool = False,
            include_details: bool = False,
            explain: bool = False,
            explanation: bool = False,
            with_explanation: bool = False,
            trace: bool = False,
            with_trace: bool = False,
            with_evidence: bool = False,
            include_evidence: bool = False,
            record: bool = False,
            with_record: bool = False,
            report: bool = False,
            decision: bool = False,
            with_decision: bool = False
    ) -> Any:
        """
        Evaluate *thing* against each rule in the chain and return the value of the first one that matches. If no rule
        matches, the :py:attr:`.default_value` is returned.

        :param thing: The object on which to apply the rules.
        :param bool receipt: Return a :py:class:`.ChainReceipt` instead of the bare business value. The receipt is a
                snapshot that also records the matching entry, its position, whether the default was used and the
                fields that were resolved. The aliases *with_receipt*, *detailed*, *with_details*, *explain* and
                *trace* do the same thing.
        :return: The value of the first matching rule, or the default value.
        :return: A :py:class:`.ChainReceipt` when a receipt was requested.
        :raises ChainExhaustedError: No rule matched and :py:attr:`.default_value` is
                :py:data:`~rule_engine.errors.UNDEFINED`.
        """
        want_receipt = self._receipt_default if receipt is None else receipt
        if any((
                want_receipt,
                with_receipt,
                include_receipt,
                return_receipt,
                return_details,
                detail,
                detailed,
                details,
                with_details,
                include_details,
                explain,
                explanation,
                with_explanation,
                trace,
                with_trace,
                with_evidence,
                include_evidence,
                record,
                with_record,
                report,
                decision,
                with_decision
        )):
            return self.evaluate_receipt(thing)
        default_value = self.default_value
        entry = self.find(thing)
        if entry is not None:
            return entry.value
        if default_value is errors.UNDEFINED:
            raise errors.ChainExhaustedError(thing=thing)
        return default_value

    def evaluate_receipt(self, thing: Any, *, apply_default: bool = True) -> ChainReceipt:
        """
        Evaluate *thing* once and return a :py:class:`.ChainReceipt` describing the decision.

        The entry position and default value are captured from the same snapshot that is evaluated. Resolutions are
        cached for the duration of this call, so a field that one rule has already read is not reinterpreted by a
        later rule if a provider or directory changes mid-evaluation. Reading the returned receipt never evaluates a
        rule or calls a provider again.

        :param thing: The object on which to apply the rules.
        :return: The decision snapshot.
        :rtype: :py:class:`.ChainReceipt`
        """
        entries = self._entries
        default_value = self.default_value
        session = EvaluationSession()
        with evaluation_session(session):
            for index, entry in enumerate(entries):
                with session.rule(entry, index):
                    if entry.rule.matches(thing):
                        return ChainReceipt(
                                value=entry.value,
                                entry=entry,
                                index=index,
                                matched=True,
                                used_default=False,
                                default_value=default_value,
                                entries=entries,
                                evidence=tuple(session.traces),
                                fields=tuple(session.fields)
                        )
        if not apply_default:
            return ChainReceipt(
                    value=errors.UNDEFINED,
                    entry=None,
                    index=None,
                    matched=False,
                    used_default=False,
                    default_value=default_value,
                    entries=entries,
                    evidence=tuple(session.traces),
                    fields=tuple(session.fields)
            )
        if default_value is errors.UNDEFINED:
            raise errors.ChainExhaustedError(thing=thing)
        return ChainReceipt(
                value=default_value,
                entry=None,
                index=None,
                matched=False,
                used_default=True,
                default_value=default_value,
                entries=entries,
                evidence=tuple(session.traces),
                fields=tuple(session.fields)
        )

    def evaluate_with_receipt(self, thing: Any) -> ChainReceipt:
        """Alias for :py:meth:`.evaluate_receipt`."""
        return self.evaluate_receipt(thing)

    def evaluate_with_evidence(self, thing: Any) -> ChainReceipt:
        """Alias for :py:meth:`.evaluate_receipt`."""
        return self.evaluate_receipt(thing)

    def evaluate_detailed(self, thing: Any) -> ChainReceipt:
        """Alias for :py:meth:`.evaluate_receipt`."""
        return self.evaluate_receipt(thing)

    def evaluate_with_details(self, thing: Any) -> ChainReceipt:
        """Alias for :py:meth:`.evaluate_receipt`."""
        return self.evaluate_receipt(thing)

    def decide(self, thing: Any) -> ChainReceipt:
        """Alias for :py:meth:`.evaluate_receipt`."""
        return self.evaluate_receipt(thing)

    def decision(self, thing: Any) -> ChainReceipt:
        """Alias for :py:meth:`.evaluate_receipt`."""
        return self.evaluate_receipt(thing)

    def receipt(self, thing: Any) -> ChainReceipt:
        """Alias for :py:meth:`.evaluate_receipt`."""
        return self.evaluate_receipt(thing)

    def check(self, thing: Any) -> ChainReceipt:
        """Alias for :py:meth:`.evaluate_receipt`."""
        return self.evaluate_receipt(thing)

    def record(self, thing: Any) -> ChainReceipt:
        """Alias for :py:meth:`.evaluate_receipt`."""
        return self.evaluate_receipt(thing)

    def find(
            self,
            thing: Any,
            receipt: bool | None = None,
            *,
            with_receipt: bool = False,
            detailed: bool = False,
            with_details: bool = False,
            explain: bool = False
    ) -> ChainEntry | ChainReceipt | None:
        """
        Evaluate *thing* against each rule in the chain and return the first entry that matches. Unlike
        :py:meth:`.evaluate`, the default value is not used. This can be used to determine which rule matched, and
        :py:meth:`.index` can then be used to determine its position.

        :param thing: The object on which to apply the rules.
        :param bool receipt: Return a :py:class:`.ChainReceipt` describing the decision instead of the bare entry.
                When no rule matches, the receipt is still returned but its value is
                :py:data:`~rule_engine.errors.UNDEFINED` because :py:meth:`find` does not apply the chain default.
        :return: The first matching :py:class:`.ChainEntry`, or ``None`` if no rule matched.
        """
        if receipt or with_receipt or detailed or with_details or explain:
            return self.evaluate_receipt(thing, apply_default=False)
        for entry in self._entries:
            if entry.rule.matches(thing):
                return entry
        return None

    def flush(self) -> None:
        """
        Remove all entries from the chain, like ``iptables --flush``. The :py:attr:`.default_value` is unchanged.
        """
        with self._lock:
            entries, self._entries = self._entries, ()
        # release the old entries after the lock so any finalizers they trigger can modify the chain
        del entries

    def index(self, entry: ChainEntry | ChainReceipt) -> int:
        """
        Return the index of *entry* in the chain, such as an entry that was returned by :py:meth:`.find`. Entries are
        compared as tuples and a rule is only equal to itself, so an entry is only found in a chain that contains the
        same rule, like the chain it came from or a slice of it.

        :param entry: The entry to look up. A :py:class:`.ChainReceipt` returns its snapshot position.
        :type entry: :py:class:`.ChainEntry`
        :return: The index of the first entry that is equal to *entry*.
        :rtype: int
        :raises ValueError: *entry* is not in the chain.
        """
        if isinstance(entry, ChainReceipt):
            if entry.index is None:
                raise ValueError('entry is not in the chain')
            return entry.index
        # compare the entries here instead of using tuple.index so an error raised while comparing two values isn't
        # mistaken for the entry being missing
        for position, other in enumerate(self._entries):
            if other is entry or other == entry:
                return position
        raise ValueError('entry is not in the chain')

    def insert(self, index: int, rule: Rule | str, value: Any) -> ChainEntry:
        """
        Insert a new entry into the chain before *index*, like ``iptables --insert``. Indexes start at 0 and negative
        indexes count from the end of the chain. This follows the semantics of :py:meth:`list.insert`, so an *index*
        past either end of the chain adds the entry to that end.

        :param int index: The index to insert the new entry before.
        :param rule: The rule for the new entry, either a :py:class:`.Rule` instance or the text of one, which will be
                compiled using :py:attr:`.context`.
        :param value: The value to return when *rule* matches.
        :return: The new entry.
        :rtype: :py:class:`.ChainEntry`
        """
        # clamp the index to the range list.insert supports, it then clamps it again to the ends of the chain
        index = max(-sys.maxsize - 1, min(operator.index(index), sys.maxsize))
        entry = self._new_entry(rule, value)
        with self._lock:
            entries = list(self._entries)
            entries.insert(index, entry)
            self._entries = tuple(entries)
        return entry
