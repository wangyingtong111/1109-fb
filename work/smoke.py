from pathlib import Path

from dual_channel.channel import Direction, DualChannel
from dual_channel.lean_spec import (
    FORWARD_CLAIMS,
    REVERSE_CLAIMS,
    SHARED_CLAIMS,
    THEOREM_STATEMENTS,
)
from dual_channel.store import ClaimStore
from dual_channel.verifier import Verifier


def main() -> None:
    artifacts = Path("work/artifacts")
    artifacts.mkdir(parents=True, exist_ok=True)

    channel = DualChannel.from_list([1, 9, 2, 9], marker=9)
    forward = channel.read(Direction.FORWARD)
    reverse = channel.read(Direction.REVERSE)
    print("forward:", forward.events, "marker at", forward.marker_index)
    print("reverse:", reverse.events, "marker at", reverse.marker_index)
    print("restored:", channel.restored_events())

    store = ClaimStore(artifacts / "claims.json")
    with Verifier() as verifier:
        errors = verifier.compile_model()
        assert not errors, f"Lean model has compile errors: {errors}"
        print("Lean model compiled with zero errors")

        all_ids = FORWARD_CLAIMS + REVERSE_CLAIMS + SHARED_CLAIMS
        for claim_id in all_ids:
            claim = verifier.prove(claim_id)
            print(claim.status.value, claim_id, claim.direction.value)
            assert claim.proved, f"{claim_id} failed: {claim.error}"

        verifier.prove_all(
            store=store,
            events=channel.events,
            marker=channel.marker,
        )
        store.save()
        verifier.save_environment(artifacts / "env.bin")

    print("proved ids:", sorted(store.proved_claim_ids()))
    print("total statements:", len(THEOREM_STATEMENTS))


if __name__ == "__main__":
    main()
