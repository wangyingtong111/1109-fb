"""Tokenization and canonical fingerprints for pretty-printed Coq terms.

The two annotation backends share Coq's kernel but disagree on *layout*:
pp_margin, indentation, and line wrapping produce different strings for the
same proof obligation.  This module turns a pretty-printed term (a hypothesis
type, a hypothesis body, or a goal conclusion) into a layout-independent token
tuple.

The tokenizer is intentionally small and purely lexical: it does not parse Coq
grammar, it only separates identifiers, numerals, operators, parentheses, and
whitespace.  Whitespace is significant only as a separator between two tokens
that would otherwise merge, so a run of spaces/newlines collapses to nothing
whenever a non-whitespace delimiter sits on either side.
"""

from __future__ import annotations

import re
from typing import Tuple


# A token is either:
#   * a qualid / identifier:  A, n', Coq.Init.Datatypes.nat, ?x, @id
#   * a numeral:              0, 42
#   * a symbolic operator:    ->, =, /\, ++, *, ?, ::
#   * a structural bracket:   ( ) [ ] { } , : |
#
# Symbolic operators are matched greedily so that "->" never splits into "-"
# and ">", and "/\" stays a single token.
IDENT = r"[A-Za-z_][A-Za-z0-9_']*(?:\.[A-Za-z_][A-Za-z0-9_']*)*"
NUMERAL = r"[0-9]+"
OPERATOR = (
    r"(?:<->|->"
    r"|/\\|\\/"
    r"|:=|>=|<=|<>|=|::|\+\+"
    r"|[+\-*/<>:?@|!&%$#^~])+"
)
BRACKET = r"[()\[\]{},|]"
TOKEN_RE = re.compile(
    "|".join((f"(?:{OPERATOR})", f"(?:{IDENT})", f"(?:{NUMERAL})",
              f"(?:{BRACKET})"))
)

def tokenize(term: str) -> Tuple[str, ...]:
    """Return the layout-independent token tuple of a pretty-printed term.

    >>> tokenize("map f (map g xs ++ ys)")
    ('map', 'f', '(', 'map', 'g', 'xs', '++', 'ys', ')')
    >>> tokenize("map f\\n  (map g xs ++ ys) =\\nmap f ys")
    ('map', 'f', '(', 'map', 'g', 'xs', '++', 'ys', ')', '=', 'map', 'f', 'ys')
    >>> tokenize("n' + 0 = n")
    ("n'", '+', '0', '=', 'n')
    """
    tokens = tuple(m.group(0) for m in TOKEN_RE.finditer(term))
    return tokens


def fingerprint(term: str) -> Tuple[str, ...]:
    """A hashable, layout-independent fingerprint for a single term.

    >>> fingerprint("a  = b") == fingerprint("a =\\n b")
    True
    """
    return tokenize(term)
