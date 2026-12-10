import random
from collections import deque

from myhdl import Signal, Simulation, StopSimulation, delay, intbv

from state_event_journal import (
    KIND_ABANDONED,
    KIND_ACCEPTED,
    KIND_REENTERED,
    StateEventJournal,
)


def make_journal(depth=8):
    signals = {
        "clk": Signal(bool(0)),
        "reset_n": Signal(bool(1)),
        "event_valid": Signal(bool(0)),
        "event_accepted": Signal(bool(0)),
        "event_from": Signal(intbv(0)[3:]),
        "event_to": Signal(intbv(0)[3:]),
        "event_epoch": Signal(intbv(0)[4:]),
        "event_error": Signal(bool(0)),
        "pop": Signal(bool(0)),
        "head_valid": Signal(bool(0)),
        "head_id": Signal(intbv(0)[8:]),
        "head_kind": Signal(intbv(0)[2:]),
        "head_from": Signal(intbv(0)[3:]),
        "head_to": Signal(intbv(0)[3:]),
        "head_epoch": Signal(intbv(0)[4:]),
        "head_error": Signal(bool(0)),
        "published_valid": Signal(bool(0)),
        "published_id": Signal(intbv(0)[8:]),
        "published_kind": Signal(intbv(0)[2:]),
        "published_from": Signal(intbv(0)[3:]),
        "published_to": Signal(intbv(0)[3:]),
        "published_epoch": Signal(intbv(0)[4:]),
        "occupancy": Signal(intbv(0)[4:]),
        "empty": Signal(bool(0)),
        "full": Signal(bool(0)),
        "push_ready": Signal(bool(0)),
        "reject": Signal(bool(0)),
        "overflow": Signal(bool(0)),
        "accepted_count": Signal(intbv(0)[16:]),
        "abandoned_count": Signal(intbv(0)[16:]),
        "reentered_count": Signal(intbv(0)[16:]),
        "last_accepted_valid": Signal(bool(0)),
        "last_accepted_id": Signal(intbv(0)[8:]),
        "last_accepted_from": Signal(intbv(0)[3:]),
        "last_accepted_to": Signal(intbv(0)[3:]),
        "last_abandoned_valid": Signal(bool(0)),
        "last_abandoned_id": Signal(intbv(0)[8:]),
        "last_abandoned_from": Signal(intbv(0)[3:]),
        "last_abandoned_to": Signal(intbv(0)[3:]),
        "last_reentered_valid": Signal(bool(0)),
        "last_reentered_id": Signal(intbv(0)[8:]),
        "last_reentered_from": Signal(intbv(0)[3:]),
        "last_reentered_to": Signal(intbv(0)[3:]),
    }
    dut = StateEventJournal(**signals, depth=depth)
    return signals, dut


def clock_generator(clk):
    while True:
        yield delay(5)
        clk.next = not clk


def reset_sequence(signals):
    reset_n = signals["reset_n"]
    reset_n.next = 1
    yield delay(10)
    reset_n.next = 0
    yield delay(10)
    reset_n.next = 1
    yield signals["clk"].posedge


def drive_event(signals, accepted, source, destination, epoch=0, error=0):
    clk = signals["clk"]
    yield clk.negedge
    signals["event_valid"].next = 1
    signals["event_accepted"].next = 1 if accepted else 0
    signals["event_from"].next = source
    signals["event_to"].next = destination
    signals["event_epoch"].next = epoch
    signals["event_error"].next = error
    yield clk.posedge
    yield delay(1)
    signals["event_valid"].next = 0
    signals["event_accepted"].next = 0
    signals["event_error"].next = 0


def pop_record(signals):
    clk = signals["clk"]
    yield clk.negedge
    signals["pop"].next = 1
    yield clk.posedge
    yield delay(1)
    signals["pop"].next = 0


def test_same_destination_records_keep_distinct_identity_and_attribution():
    signals, dut = make_journal()

    def scenario():
        yield delay(0)
        yield from reset_sequence(signals)

        yield from drive_event(
            signals, accepted=True, source=1, destination=0, epoch=7
        )
        assert signals["published_valid"] == 1
        assert int(signals["published_id"]) == 0
        assert int(signals["published_kind"]) == KIND_ACCEPTED
        assert int(signals["published_from"]) == 1
        assert int(signals["published_to"]) == 0
        assert int(signals["published_epoch"]) == 7
        assert signals["head_valid"] == 1
        assert int(signals["head_id"]) == 0
        assert int(signals["head_from"]) == 1
        assert int(signals["head_to"]) == 0

        for _ in range(3):
            yield signals["clk"].negedge
        assert int(signals["published_id"]) == 0
        assert int(signals["head_id"]) == 0

        yield from drive_event(
            signals, accepted=False, source=4, destination=0, epoch=8
        )
        assert int(signals["published_id"]) == 1
        assert int(signals["published_kind"]) == KIND_ABANDONED
        assert int(signals["published_from"]) == 4
        assert int(signals["published_to"]) == 0
        assert int(signals["published_epoch"]) == 8

        assert int(signals["accepted_count"]) == 1
        assert int(signals["abandoned_count"]) == 1
        assert int(signals["reentered_count"]) == 0

        yield from pop_record(signals)
        assert int(signals["head_id"]) == 1
        assert int(signals["head_kind"]) == KIND_ABANDONED
        assert int(signals["head_from"]) == 4
        assert int(signals["head_to"]) == 0
        assert int(signals["head_epoch"]) == 8

        yield from drive_event(
            signals, accepted=True, source=2, destination=2, epoch=9
        )
        assert int(signals["published_id"]) == 2
        assert int(signals["published_kind"]) == KIND_REENTERED
        assert int(signals["reentered_count"]) == 1
        assert signals["last_reentered_valid"] == 1
        assert int(signals["last_reentered_id"]) == 2

        yield from pop_record(signals)
        assert int(signals["head_id"]) == 2
        assert int(signals["head_kind"]) == KIND_REENTERED

        yield from pop_record(signals)
        assert signals["head_valid"] == 0
        assert signals["empty"] == 1
        assert int(signals["occupancy"]) == 0

        assert signals["last_accepted_valid"] == 1
        assert int(signals["last_accepted_id"]) == 0
        assert signals["last_abandoned_valid"] == 1
        assert int(signals["last_abandoned_id"]) == 1
        assert signals["last_reentered_valid"] == 1
        assert int(signals["last_reentered_id"]) == 2

        raise StopSimulation

    Simulation(dut, clock_generator(signals["clk"]), scenario()).run()


def test_fixed_capacity_rejects_without_overwrite_and_isolates_record_errors():
    signals, dut = make_journal(depth=4)

    def scenario():
        yield from reset_sequence(signals)
        events = [
            (True, 1, 0, 0, False),
            (False, 1, 0, 1, True),
            (True, 4, 0, 2, False),
            (True, 2, 2, 3, False),
        ]
        for accepted, source, destination, epoch, error in events:
            yield from drive_event(
                signals,
                accepted=accepted,
                source=source,
                destination=destination,
                epoch=epoch,
                error=error,
            )
            assert int(signals["occupancy"]) == epoch + 1
            assert signals["full"] == (epoch == 3)
            assert int(signals["head_id"]) == 0

        yield from drive_event(
            signals, accepted=True, source=7, destination=7, epoch=4
        )
        assert signals["reject"] == 1
        assert signals["overflow"] == 1
        assert signals["full"] == 1
        assert int(signals["occupancy"]) == 4
        assert int(signals["published_id"]) == 3
        assert int(signals["head_id"]) == 0

        yield signals["clk"].negedge
        signals["pop"].next = 1
        signals["event_valid"].next = 1
        signals["event_accepted"].next = 1
        signals["event_from"].next = 7
        signals["event_to"].next = 7
        signals["event_epoch"].next = 4
        signals["event_error"].next = 0
        yield signals["clk"].posedge
        yield delay(1)
        signals["pop"].next = 0
        signals["event_valid"].next = 0
        signals["event_accepted"].next = 0

        assert int(signals["occupancy"]) == 4
        assert signals["full"] == 1
        assert int(signals["head_id"]) == 1
        assert signals["head_error"] == 1

        expected = [
            (1, True, KIND_ABANDONED),
            (2, False, KIND_ACCEPTED),
            (3, False, KIND_REENTERED),
            (4, False, KIND_REENTERED),
        ]
        for expected_id, expected_error, expected_kind in expected:
            assert int(signals["head_id"]) == expected_id
            assert signals["head_error"] == (1 if expected_error else 0)
            assert int(signals["head_kind"]) == expected_kind
            yield from pop_record(signals)

        assert signals["head_valid"] == 0
        assert signals["empty"] == 1
        assert int(signals["accepted_count"]) == 2
        assert int(signals["abandoned_count"]) == 1
        assert int(signals["reentered_count"]) == 2
        assert signals["overflow"] == 1

        raise StopSimulation

    Simulation(dut, clock_generator(signals["clk"]), scenario()).run()


def test_framer_like_duplicate_search_destination_preserves_both_provenance():
    search = 1
    confirm = 2
    sync = 4
    signals, dut = make_journal()

    def scenario():
        yield delay(0)
        yield signals["clk"].posedge
        yield from reset_sequence(signals)

        events = [
            (True, search, confirm, 0),
            (False, confirm, search, 1),
            (True, search, confirm, 2),
            (True, confirm, sync, 3),
            (False, sync, search, 4),
        ]
        for accepted, source, destination, epoch in events:
            yield from drive_event(
                signals,
                accepted=accepted,
                source=source,
                destination=destination,
                epoch=epoch,
            )

        expected = [
            (0, KIND_ACCEPTED, search, confirm, 0),
            (1, KIND_ABANDONED, confirm, search, 1),
            (2, KIND_ACCEPTED, search, confirm, 2),
            (3, KIND_ACCEPTED, confirm, sync, 3),
            (4, KIND_ABANDONED, sync, search, 4),
        ]
        for event_id, kind, source, destination, epoch in expected:
            assert int(signals["head_id"]) == event_id
            assert int(signals["head_kind"]) == kind
            assert int(signals["head_from"]) == source
            assert int(signals["head_to"]) == destination
            assert int(signals["head_epoch"]) == epoch
            yield from pop_record(signals)

        assert signals["empty"] == 1
        assert int(signals["accepted_count"]) == 3
        assert int(signals["abandoned_count"]) == 2
        assert int(signals["reentered_count"]) == 0
        assert int(signals["last_abandoned_id"]) == 4
        assert int(signals["last_abandoned_from"]) == sync
        assert int(signals["last_abandoned_to"]) == search
        raise StopSimulation

    Simulation(dut, clock_generator(signals["clk"]), scenario()).run()


def test_idle_dwell_does_not_emit_or_change_published_identity():
    signals, dut = make_journal()

    def scenario():
        yield from reset_sequence(signals)
        yield from drive_event(
            signals, accepted=True, source=3, destination=5, epoch=2
        )
        published_id = int(signals["published_id"])

        for _ in range(6):
            yield signals["clk"].posedge
            yield delay(1)
            assert signals["event_valid"] == 0
            assert int(signals["published_id"]) == published_id
            assert int(signals["published_from"]) == 3
            assert int(signals["published_to"]) == 5
            assert int(signals["accepted_count"]) == 1

        assert int(signals["occupancy"]) == 1
        assert signals["head_valid"] == 1
        raise StopSimulation

    Simulation(dut, clock_generator(signals["clk"]), scenario()).run()


def test_random_sequence_matches_reference_journal():
    rng = random.Random(145)
    depth = 4
    signals, dut = make_journal(depth=depth)

    def scenario():
        yield delay(0)
        yield signals["clk"].posedge
        yield from reset_sequence(signals)

        reference = deque()
        next_id = 0
        counts = {
            KIND_ACCEPTED: 0,
            KIND_ABANDONED: 0,
            KIND_REENTERED: 0,
        }
        latest = {kind: None for kind in counts}
        published = None
        overflow = False

        for _ in range(240):
            yield signals["clk"].negedge
            event_valid = rng.random() < 0.72
            accepted = rng.random() < 0.75
            source = rng.randrange(8)
            destination = rng.randrange(8)
            epoch = rng.randrange(16)
            error = rng.randrange(2)
            pop = rng.random() < 0.45

            signals["event_valid"].next = 1 if event_valid else 0
            signals["event_accepted"].next = 1 if accepted else 0
            signals["event_from"].next = source
            signals["event_to"].next = destination
            signals["event_epoch"].next = epoch
            signals["event_error"].next = error
            signals["pop"].next = 1 if pop else 0

            yield signals["clk"].posedge
            yield delay(1)

            pop_accepted = pop and bool(reference)
            push_accepted = event_valid and (len(reference) < depth or pop_accepted)
            rejected = event_valid and not push_accepted
            if rejected:
                overflow = True

            if pop_accepted:
                reference.popleft()

            if push_accepted:
                if not accepted:
                    kind = KIND_ABANDONED
                elif source == destination:
                    kind = KIND_REENTERED
                else:
                    kind = KIND_ACCEPTED
                record = (next_id, kind, source, destination, epoch, error)
                reference.append(record)
                next_id = (next_id + 1) % 256
                counts[kind] += 1
                latest[kind] = record
                published = record

            assert int(signals["occupancy"]) == len(reference)
            assert signals["empty"] == (1 if not reference else 0)
            assert signals["full"] == (1 if len(reference) == depth else 0)
            assert signals["head_valid"] == (1 if reference else 0)
            assert signals["reject"] == (1 if rejected else 0)
            assert signals["overflow"] == (1 if overflow else 0)

            if reference:
                record_id, kind, source_state, destination_state, boundary_epoch, record_error = reference[0]
                assert int(signals["head_id"]) == record_id
                assert int(signals["head_kind"]) == kind
                assert int(signals["head_from"]) == source_state
                assert int(signals["head_to"]) == destination_state
                assert int(signals["head_epoch"]) == boundary_epoch
                assert signals["head_error"] == (1 if record_error else 0)

            if published is None:
                assert signals["published_valid"] == 0
            else:
                record_id, kind, source_state, destination_state, boundary_epoch, _ = published
                assert signals["published_valid"] == 1
                assert int(signals["published_id"]) == record_id
                assert int(signals["published_kind"]) == kind
                assert int(signals["published_from"]) == source_state
                assert int(signals["published_to"]) == destination_state
                assert int(signals["published_epoch"]) == boundary_epoch

            assert int(signals["accepted_count"]) == counts[KIND_ACCEPTED]
            assert int(signals["abandoned_count"]) == counts[KIND_ABANDONED]
            assert int(signals["reentered_count"]) == counts[KIND_REENTERED]

            for kind, signal_prefix in (
                (KIND_ACCEPTED, "last_accepted"),
                (KIND_ABANDONED, "last_abandoned"),
                (KIND_REENTERED, "last_reentered"),
            ):
                record = latest[kind]
                valid_signal = signals[f"{signal_prefix}_valid"]
                if record is None:
                    assert valid_signal == 0
                else:
                    record_id, _, source_state, destination_state, _, _ = record
                    assert valid_signal == 1
                    assert int(signals[f"{signal_prefix}_id"]) == record_id
                    assert int(signals[f"{signal_prefix}_from"]) == source_state
                    assert int(signals[f"{signal_prefix}_to"]) == destination_state

        raise StopSimulation

    Simulation(dut, clock_generator(signals["clk"]), scenario()).run()
