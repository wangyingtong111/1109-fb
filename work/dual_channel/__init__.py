"""Dual-channel event stream with a distinguished end marker.

Submodules:
  lean_spec: Lean 4 model plus theorem texts and tactic scripts.
  channel:   executable Python model with memoised endpoint reads.
  store:     cross-session persistence of proof claims.
  verifier:  Pantograph-backed proof engine for both directions.
"""

from .channel import DualChannel, ChannelRead, Direction, ProofStatus
from .store import ClaimStore
from .verifier import Verifier, Claim

__all__ = [
    "DualChannel",
    "ChannelRead",
    "Direction",
    "ProofStatus",
    "ClaimStore",
    "Verifier",
    "Claim",
]
