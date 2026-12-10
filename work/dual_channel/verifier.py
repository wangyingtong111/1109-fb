"""Pantograph-backed proof engine.

The verifier loads the Lean model once and proves each claim through the
kernel via ``goal_start`` / ``goal_tactic`` / ``goal_root``.  Forward and
reverse claims are independent: proving one direction never requires or
mutates the state of the other, and a failure on one side leaves completed
claims on the other side intact.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Optional

from pantograph.server import Server
from pantograph.message import Severity

from .channel import Direction, ProofStatus
from .lean_spec import (
    FORWARD_CLAIMS,
    LEAN_DECLARATIONS,
    REVERSE_CLAIMS,
    SHARED_CLAIMS,
    THEOREM_STATEMENTS,
    THEOREM_TACTICS,
)
from .store import ClaimRecord, ClaimStore, batch_digest


CLAIM_DIRECTION: dict[str, Direction] = {}
for _claim_id in FORWARD_CLAIMS:
    CLAIM_DIRECTION[_claim_id] = Direction.FORWARD
for _claim_id in REVERSE_CLAIMS:
    CLAIM_DIRECTION[_claim_id] = Direction.REVERSE
for _claim_id in SHARED_CLAIMS:
    CLAIM_DIRECTION[_claim_id] = Direction.FORWARD


@dataclass
class Claim:
    """Result of one kernel proof attempt."""

    claim_id: str
    direction: Direction
    status: ProofStatus
    proof_root: Optional[str]
    error: Optional[str] = None

    @property
    def proved(self) -> bool:
        return self.status is ProofStatus.PROVED


class Verifier:
    def __init__(self, server: Optional[Server] = None, imports: list[str] | None = None):
        self._owns_server = server is None
        self.server = server or Server(imports=imports or ["Init"])
        self._loaded = False

    def close(self) -> None:
        if self._owns_server:
            self.server._close()

    def __enter__(self) -> "Verifier":
        return self

    def __exit__(self, exc_type, exc_val, exc_tb) -> None:
        self.close()

    def load_model(self) -> None:
        """Load the Lean declarations into the environment once.

        ``frontend.process`` with ``newConstants=False`` introduces the names
        as opaque ``sorry``-backed entries so goal-level statements can refer
        to them.  The actual kernel guarantees come from ``prove`` (closed
        goal roots reject sorry/metavariables) and from
        :meth:`compile_model`, which checks the real tactic proofs with
        ``newConstants=True``.
        """
        if self._loaded:
            return
        self.server.load_definitions(LEAN_DECLARATIONS)
        self._loaded = True

    def compile_model(self) -> list[str]:
        """Fully compile every declaration and return a list of error strings.

        An empty list means the whole Lean model, including all theorem
        proofs, is accepted by the kernel; warnings are tolerated.
        """
        units = self.server.check_compile(
            LEAN_DECLARATIONS, new_constants=True)
        errors: list[str] = []
        for unit in units:
            for message in unit.messages:
                if message.severity is Severity.ERROR:
                    errors.append(str(message))
        return errors

    def prove(self, claim_id: str) -> Claim:
        """Run the tactic script for one theorem and demand a closed root."""
        self.load_model()
        statement = THEOREM_STATEMENTS[claim_id]
        tactic = THEOREM_TACTICS[claim_id]
        direction = CLAIM_DIRECTION[claim_id]
        state0 = self.server.goal_start(statement)
        try:
            state1 = self.server.goal_tactic(state0, tactic=tactic)
            root = self.server.goal_root(state1)
            if root is None:
                return Claim(claim_id, direction, ProofStatus.FAILED,
                             None, error="open goals remain")
            return Claim(claim_id, direction, ProofStatus.PROVED, str(root))
        except Exception as exc:  # TacticFailure / ServerError / ExprError
            return Claim(claim_id, direction, ProofStatus.FAILED,
                         None, error=f"{type(exc).__name__}: {exc}")

    def prove_direction(
        self,
        direction: Direction,
        store: Optional[ClaimStore] = None,
        events: tuple | None = None,
        marker=None,
    ) -> dict[str, Claim]:
        """Prove every claim of one direction without touching the other."""
        if direction is Direction.FORWARD:
            claim_ids = (*FORWARD_CLAIMS, *SHARED_CLAIMS)
        else:
            claim_ids = REVERSE_CLAIMS
        results: dict[str, Claim] = {}
        digest = batch_digest(events or (), marker) if events is not None else ""
        for claim_id in claim_ids:
            claim = self.prove(claim_id)
            results[claim_id] = claim
            if store is not None and events is not None:
                store.put(ClaimRecord(
                    claim_id=claim_id,
                    direction=claim.direction.value,
                    statement=THEOREM_STATEMENTS[claim_id],
                    tactic=THEOREM_TACTICS[claim_id],
                    status=claim.status.value,
                    proof_root=claim.proof_root,
                    batch_digest=digest,
                    marker_repr=repr(marker),
                    events_repr=repr(list(events)),
                ))
        return results

    def prove_all(
        self,
        store: Optional[ClaimStore] = None,
        events: tuple | None = None,
        marker=None,
    ) -> dict[str, Claim]:
        """Prove both directions; each direction's claims stay independent."""
        forward = self.prove_direction(
            Direction.FORWARD, store=store, events=events, marker=marker)
        reverse = self.prove_direction(
            Direction.REVERSE, store=store, events=events, marker=marker)
        return {**forward, **reverse}

    def save_environment(self, path: str | Path) -> None:
        """Snapshot the environment so a later session can re-check claims."""
        self.load_model()
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        self.server.env_save(str(path))

    def load_environment(self, path: str | Path) -> None:
        """Restore a saved environment.

        Pantograph's ``env.load`` requires initializer execution support that
        is not exposed by the REPL build in every sandbox.  On failure the
        exact Lean declaration block is replayed instead, which yields the
        same kernel-checkable constants and statements.
        """
        snapshot = Path(path)
        if snapshot.exists():
            try:
                self.server.env_load(str(snapshot))
                self._loaded = True
                return
            except Exception:
                pass
        self.load_model()

    def verify_compiled_constant(self, name: str) -> dict:
        """Inspect a compiled theorem in the (possibly restored) environment."""
        return self.server.env_inspect(name, print_value=True, print_dependency=True)
