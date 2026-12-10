"""One direction may gain hypotheses without invalidating the other."""

from dual_channel.channel import Direction, ProofStatus
from dual_channel.store import ClaimStore
from dual_channel.verifier import Verifier


def test_failed_reverse_attempt_keeps_forward_claims(tmp_path):
    store = ClaimStore(tmp_path / "claims.json")
    with Verifier() as verifier:
        forward = verifier.prove_direction(
            Direction.FORWARD, store=store, events=(1, 2), marker=0)
        assert all(claim.proved for claim in forward.values())

        # A deliberately broken tactic represents work still missing on the
        # reverse direction.  It must not touch the completed forward claims.
        from dual_channel.lean_spec import THEOREM_TACTICS
        original = THEOREM_TACTICS["reverse_marker_at_head"]
        THEOREM_TACTICS["reverse_marker_at_head"] = "intro x; assumption"
        try:
            broken = verifier.prove("reverse_marker_at_head")
            assert broken.status is ProofStatus.FAILED
        finally:
            THEOREM_TACTICS["reverse_marker_at_head"] = original

        # The stored forward direction remains fully usable.
        for record in store.by_direction(Direction.FORWARD):
            assert record.status == ProofStatus.PROVED.value

        # Repairing the reverse side succeeds on its own.
        repaired = verifier.prove_direction(
            Direction.REVERSE, store=store, events=(1, 2), marker=0)
        assert all(claim.proved for claim in repaired.values())


def test_forward_claim_remains_provable_alone():
    with Verifier() as verifier:
        claim = verifier.prove("forward_marker_at_tail")
        assert claim.proved
        assert claim.direction is Direction.FORWARD
        # No reverse goal state was created for this standalone proof.
        assert claim.claim_id != "reverse_marker_at_head"
