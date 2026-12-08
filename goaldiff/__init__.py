"""Compare Coq proof obligations across two real annotation backends.

The package extracts subgoals with two configurations of the coq-serapi
``sertop`` REPL (which pretty-print the same obligations differently),
canonicalizes local hypothesis names and layout, diffs the resulting
fingerprints, and independently verifies completed lemmas with the batch
``sercomp`` compiler.
"""

from .comparator import ComparisonReport, compare, compare_and_compile
from .core.canonical import canonicalize
from .core.obligations import BackendResult, Obligation, Step, diff_results
from .core.tokens import tokenize

__all__ = [
    "ComparisonReport", "compare", "compare_and_compile",
    "canonicalize", "BackendResult", "Obligation", "Step", "diff_results",
    "tokenize",
]
