#!/usr/bin/env python3
# -*- coding: utf-8 -*-
#
#  rule_engine/engine/verdict.py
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

"""
Three-valued (reasoned) evaluation support.

The public :py:meth:`~rule_engine.engine.Rule.matches` API is two-valued: a rule matches or it does not, and a value
that can not be resolved raises an exception. Qualification style workflows additionally need to distinguish a rule that
is *definitely* false from one that is only undecided because an input value is missing, so that the missing values can
be requested and re-evaluated without re-judging anything already decided.

:py:meth:`~rule_engine.engine.Rule.inspect` therefore evaluates a rule using Kleene three-valued logic and reports its
outcome as a :py:class:`RuleResult`. A missing input yields :py:attr:`Verdict.INDETERMINATE` together with the
:py:class:`MissingReason` records explaining which value was absent and at which kind of expression it was accessed.
Short-circuiting is preserved, so values on a branch that was never selected are never read.
"""

from __future__ import annotations

import enum
from typing import Any, NamedTuple

from .. import errors

__all__ = (
        'AccessTrace',
        'MissingReason',
        'RuleResult',
        'Verdict',
)


class Verdict(enum.Enum):
    """
    The three-valued outcome of evaluating a rule in reasoned mode.

    .. versionadded:: 5.3.0
    """
    MATCH = 'match'
    """The rule evaluated to a truthy value; the business item can enter the accepted (pass) list."""
    NO_MATCH = 'no_match'
    """The rule evaluated to a falsy value; this is a definite rejection, not a missing value."""
    INDETERMINATE = 'indeterminate'
    """At least one value required by an expression that actually ran was unavailable, so the rule can not be decided."""


class AccessTrace(NamedTuple):
    """
    A record that a single name was resolved during a reasoned evaluation, together with where its value came from.

    The *source* is one of ``'input'`` (the custom resolver / input document), ``'assignment'`` (a local assignment
    such as a comprehension variable), ``'builtin'`` or ``'default'`` (the :py:class:`~rule_engine.engine.Context`
    *default_value*). Only accesses that actually occurred are recorded, so a name on a short-circuited, never-selected
    branch is absent from the trace.

    .. versionadded:: 5.3.0
    """
    name: str
    """The symbol name that was resolved."""
    source: str
    """Where the resolved value came from: ``'input'``, ``'assignment'``, ``'builtin'`` or ``'default'``."""


class MissingReason(NamedTuple):
    """
    An explanation of one missing value that made a reasoned evaluation :py:attr:`Verdict.INDETERMINATE`.

    The *name* is the symbol or key/attribute that could not be resolved; *node* is the AST node class at which the
    access happened (e.g. ``'SymbolExpression'``, ``'GetItemExpression'``); *error* is the original, location-bearing
    :py:class:`~rule_engine.errors.EngineError` that the resolver raised, preserving its original position information so
    callers can map the missing value back to their input document.

    .. versionadded:: 5.3.0
    """
    name: str
    """The symbol, attribute or item key that could not be resolved."""
    node: str
    """The AST node class at which the missing value was accessed."""
    error: errors.EngineError
    """The original error raised by the resolver, retaining its location information."""

    def __str__(self) -> str:
        return "missing value for {0!r} at {1} ({2})".format(self.name, self.node, self.error.message)


class RuleResult(NamedTuple):
    """
    The outcome of :py:meth:`~rule_engine.engine.Rule.inspect` for a single business item.

    .. versionadded:: 5.3.0
    """
    verdict: Verdict
    """The three-valued verdict."""
    value: Any
    """The value the rule evaluated to, or :py:data:`~rule_engine.errors.UNDEFINED` when it is indeterminate."""
    reasons: tuple[MissingReason, ...]
    """The missing-value reasons; non-empty exactly when *verdict* is :py:attr:`Verdict.INDETERMINATE`."""
    accesses: tuple[AccessTrace, ...]
    """Every name that was actually resolved during the evaluation and where its value came from."""

    @property
    def matches(self) -> bool:
        """Whether the rule definitely matched; equivalent to ``verdict is Verdict.MATCH``."""
        return self.verdict is Verdict.MATCH

    @property
    def undetermined(self) -> bool:
        """Whether the rule could not be decided because of one or more missing values."""
        return self.verdict is Verdict.INDETERMINATE
