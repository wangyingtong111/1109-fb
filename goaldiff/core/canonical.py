"""Canonical, name-independent fingerprints for goals and hypotheses.

A proof obligation is the pair (hypothesis types, conclusion).  The *display
names* chosen by the user (``n`` vs ``k``, ``H`` vs ``Hk``) are not part of the
obligation: renaming a hypothesis rewrites every reference to it inside later
hypothesis types and the conclusion, but the logical structure is unchanged.

To compare obligations across such renamings we alpha-normalize every local
name.  Normalization is *local* to a single goal and follows the order in which
hypotheses are introduced:

1. Each hypothesis introduces one or more names (Coq groups ``n m : nat``).
2. Every name is replaced, in order, by a synthetic slot ``?h0``, ``?h1``, ...
3. The replacement is applied to the hypothesis's own type/body and, crucially,
   to every later hypothesis and the conclusion, so references follow the slot.

Because slots are assigned by introduction position rather than by the textual
name, two goals that differ only by a display rename get identical canonical
tokens, while a genuine change to a hypothesis's *type* cannot be hidden.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Dict, List, Optional, Sequence, Tuple

from .tokens import tokenize


SLOT_PREFIX = "?h"


def _replace_name(tokens: Sequence[str], name: str, slot: str) -> Tuple[str, ...]:
    """Replace whole-token occurrences of `name` with `slot`.

    Matching is on whole tokens (the tokenizer already split qualids), so the
    identifier ``n`` is replaced inside ``n > 0`` but not inside ``Sn`` or a
    qualified path such as ``Datatypes.n``.
    """
    return tuple(slot if tok == name else tok for tok in tokens)


@dataclass(frozen=True)
class CanonicalHypothesis:
    """A hypothesis after alpha-normalization of local names."""

    slots: Tuple[str, ...]
    body: Optional[Tuple[str, ...]]
    type: Tuple[str, ...]


@dataclass(frozen=True)
class CanonicalGoal:
    """A goal whose local names have been replaced by positional slots."""

    name: Optional[str]
    hypotheses: Tuple[CanonicalHypothesis, ...]
    conclusion: Tuple[str, ...]

    def fingerprint(self) -> Tuple[object, ...]:
        """A nested, hashable, layout- and name-independent fingerprint."""
        hyps = tuple(
            (h.slots, h.body, h.type) for h in self.hypotheses
        )
        return (self.name, hyps, self.conclusion)


def canonicalize(hypotheses, conclusion: str,
                 goal_name: Optional[str] = None) -> CanonicalGoal:
    """Alpha-normalize a goal's local names into positional slots.

    `hypotheses` are the alectryon ``Hypothesis`` objects (each carrying
    ``names``, optional ``body``, and ``type``), in introduction order.

    >>> from alectryon.core import Hypothesis
    >>> hyps = [Hypothesis(["n"], None, "nat"),
    ...         Hypothesis(["H"], None, "n > 0")]
    >>> a = canonicalize(hyps, "n >= 1")
    >>> hyps2 = [Hypothesis(["k"], None, "nat"),
    ...          Hypothesis(["Hk"], None, "k > 0")]
    >>> b = canonicalize(hyps2, "k >= 1")
    >>> a.fingerprint() == b.fingerprint()
    True
    """
    mapping: Dict[str, str] = {}
    next_slot = 0
    canon_hyps: List[CanonicalHypothesis] = []

    def normalize(tokens: Sequence[str]) -> Tuple[str, ...]:
        return tuple(mapping.get(tok, tok) for tok in tokens)

    for hyp in hypotheses:
        slots: List[str] = []
        # Bind this hypothesis's names first, so self- and group-references in
        # its own type resolve to the freshly allocated slots.
        for raw_name in hyp.names:
            slot = f"{SLOT_PREFIX}{next_slot}"
            next_slot += 1
            mapping[raw_name] = slot
            slots.append(slot)

        body_tokens = tokenize(hyp.body) if hyp.body is not None else None
        if body_tokens is not None:
            body_tokens = normalize(body_tokens)
        type_tokens = normalize(tokenize(hyp.type))
        canon_hyps.append(
            CanonicalHypothesis(tuple(slots), body_tokens, type_tokens))

    canon_conclusion = normalize(tokenize(conclusion))
    return CanonicalGoal(goal_name, tuple(canon_hyps), canon_conclusion)
