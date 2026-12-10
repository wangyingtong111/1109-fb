"""Persistence and claim-state monotonicity tests."""

from pathlib import Path

from pantograph.server import Server

from dual_channel.channel import Direction, ProofStatus
from dual_channel.lean_spec import FORWARD_CLAIMS, REVERSE_CLAIMS
from dual_channel.store import ClaimRecord, ClaimStore, batch_digest
from dual_channel.verifier import Verifier


def _record(claim_id: str, status: ProofStatus) -> ClaimRecord:
    return ClaimRecord(
        claim_id=claim_id,
        direction=Direction.FORWARD.value,
        statement="stmt",
        tactic="tac",
        status=status.value,
        proof_root="root" if status is ProofStatus.PROVED else None,
        batch_digest="digest",
        marker_repr="9",
        events_repr="[1, 2]",
    )


def test_pending_never_overwrites_proved(tmp_path):
    store = ClaimStore(tmp_path / "claims.json")
    store.put(_record("forward_length", ProofStatus.PROVED))
    store.put(_record("forward_length", ProofStatus.PENDING))
    store.put(_record("forward_length", ProofStatus.FAILED))
    record = store.get("forward_length")
    assert record.status == ProofStatus.PROVED.value
    assert record.proof_root == "root"


def test_records_survive_reload(tmp_path):
    path = tmp_path / "claims.json"
    store = ClaimStore(path)
    store.put(_record("forward_length", ProofStatus.PROVED))
    store.save()

    reloaded = ClaimStore(path)
    record = reloaded.get("forward_length")
    assert record.status == ProofStatus.PROVED.value
    assert record.events_repr == "[1, 2]"
    assert record.marker_repr == "9"


def test_batch_digest_distinguishes_marker_position():
    base = batch_digest((1, 9, 2), 9)
    different_marker = batch_digest((1, 9, 2), 0)
    different_order = batch_digest((2, 9, 1), 9)
    assert base != different_marker
    assert base != different_order
    assert base == batch_digest((1, 9, 2), 9)


def test_cross_session_recheck_uses_real_dependencies(tmp_path):
    events = (5, 9, 5)
    marker = 9
    store_path = tmp_path / "claims.json"
    env_path = tmp_path / "env.bin"

    with Verifier() as verifier:
        assert verifier.compile_model() == []
        verifier.prove_all(store=ClaimStore(store_path),
                           events=events, marker=marker)
        store = ClaimStore(store_path)
        store.save()
        verifier.save_environment(env_path)

    assert Path(env_path).exists()

    # New Pantograph process restores via snapshot or declaration replay and
    # re-checks every claim from its stored statement/tactic.
    server = Server(imports=["Init"])
    verifier = Verifier(server=server)
    verifier.load_environment(env_path)
    reloaded = ClaimStore(store_path)
    for record in reloaded.all_records():
        claim = verifier.prove(record.claim_id)
        assert claim.proved, (record.claim_id, claim.error)
        assert record.batch_digest == batch_digest(events, marker)
    verifier.close()


def test_partial_progress_keeps_finished_direction(tmp_path):
    store = ClaimStore(tmp_path / "claims.json")
    with Verifier() as verifier:
        verifier.prove_direction(
            Direction.FORWARD, store=store, events=(1,), marker=0)
        store.save()

    reloaded = ClaimStore(tmp_path / "claims.json")
    assert all(reloaded.is_proved(claim_id)
               for claim_id in (*FORWARD_CLAIMS, "roundtrip"))
    assert not any(reloaded.is_proved(claim_id)
                   for claim_id in REVERSE_CLAIMS)
