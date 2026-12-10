"""Kernel-checked proof tests driven through PyPantograph."""

import pytest

from dual_channel.channel import Direction, ProofStatus
from dual_channel.lean_spec import (
    FORWARD_CLAIMS,
    REVERSE_CLAIMS,
    SHARED_CLAIMS,
    THEOREM_STATEMENTS,
    THEOREM_TACTICS,
)
from dual_channel.verifier import Verifier


ALL_CLAIMS = FORWARD_CLAIMS + REVERSE_CLAIMS + SHARED_CLAIMS


@pytest.fixture(scope="module")
def verifier():
    engine = Verifier()
    yield engine
    engine.close()


def test_model_compiles_without_errors(verifier):
    assert verifier.compile_model() == []


@pytest.mark.parametrize("claim_id", ALL_CLAIMS)
def test_each_claim_is_kernel_proved(verifier, claim_id):
    claim = verifier.prove(claim_id)
    assert claim.status is ProofStatus.PROVED, claim.error
    assert claim.proof_root
    assert "sorry" not in claim.proof_root


def test_forward_and_reverse_claim_sets_are_disjoint():
    forward = set(FORWARD_CLAIMS) | set(SHARED_CLAIMS)
    reverse = set(REVERSE_CLAIMS)
    assert forward.isdisjoint(reverse)


def test_every_statement_has_a_matching_tactic():
    assert set(THEOREM_STATEMENTS) == set(THEOREM_TACTICS)
    assert set(THEOREM_STATEMENTS) == set(ALL_CLAIMS)


def test_direction_independence_one_side_only(verifier, tmp_path):
    from dual_channel.store import ClaimStore

    store = ClaimStore(tmp_path / "claims.json")
    forward = verifier.prove_direction(
        Direction.FORWARD, store=store, events=(1, 9, 2), marker=9)
    assert all(claim.proved for claim in forward.values())
    # The reverse direction has not been attempted: no reverse claim exists.
    assert store.by_direction(Direction.REVERSE) == []
    for claim_id in REVERSE_CLAIMS:
        assert not store.is_proved(claim_id)
    # Completing the reverse side afterwards leaves the forward records intact.
    before = {record.claim_id: record.proof_root
              for record in store.by_direction(Direction.FORWARD)}
    reverse = verifier.prove_direction(
        Direction.REVERSE, store=store, events=(1, 9, 2), marker=9)
    assert all(claim.proved for claim in reverse.values())
    after = {record.claim_id: record.proof_root
             for record in store.by_direction(Direction.FORWARD)}
    assert before == after
