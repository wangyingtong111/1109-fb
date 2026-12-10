from pathlib import Path

from pantograph.server import Server

from dual_channel.store import ClaimStore
from dual_channel.verifier import Verifier


def main() -> None:
    artifacts = Path("work/artifacts")
    store = ClaimStore(artifacts / "claims.json")

    # Brand new Pantograph process: restore the environment snapshot, with an
    # automatic replay fallback when env.load is unsupported by the build.
    server = Server(imports=["Init"])
    verifier = Verifier(server=server)
    verifier.load_environment(artifacts / "env.bin")

    # Re-prove every stored claim from its saved statement and tactic.
    for record in store.all_records():
        claim = verifier.prove(record.claim_id)
        assert claim.proved, (record.claim_id, claim.error)
        print("re-check:", claim.status.value, claim.claim_id)

    # The stored record still points at the exact marker and original sequence.
    record = store.get("reverse_marker_at_head")
    assert record is not None
    print("depends on events:", record.events_repr, "marker:", record.marker_repr)
    print("digest:", record.batch_digest[:16], "...")

    verifier.close()

    # A second, independent server mirrors a later session: the declaration
    # block alone is enough to fully compile the model without saved state.
    fresh = Verifier()
    errors = fresh.compile_model()
    print("compile errors:", errors)
    assert not errors
    fresh.close()
    print("replayed model compiles with zero errors")


if __name__ == "__main__":
    main()
