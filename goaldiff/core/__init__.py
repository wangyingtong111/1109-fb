"""Core, backend-independent obligation comparison primitives."""

from .canonical import CanonicalGoal, CanonicalHypothesis, canonicalize
from .obligations import BackendResult, Obligation, Step, StepDiff, diff_results
from .tokens import fingerprint, tokenize

__all__ = [
    "CanonicalGoal", "CanonicalHypothesis", "canonicalize",
    "BackendResult", "Obligation", "Step", "StepDiff", "diff_results",
    "fingerprint", "tokenize",
]
