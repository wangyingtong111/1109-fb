"""Behavioural tests for the guarded SECDED link receiver.

Run with the repository virtualenv::

    python -m pytest example/link_rx -q -p no:cacheprovider
"""

import os
import sys

from myhdl import (
    block,
    always,
    instance,
    delay,
    Simulation,
    StopSimulation,
    Signal,
    intbv,
    ResetSignal,
)

sys.path.insert(0, os.path.dirname(__file__))

from ecc import (  # noqa: E402
    CODEWORD_BITS,
    PAYLOAD_BITS,
    STATUS_CLEAN,
    STATUS_CORRECTED,
    STATUS_CHECK_FIX,
    STATUS_UNCORRECTABLE,
    encode_hamming,
    decode_hamming,
    parity12,
)
from link_receiver import (  # noqa: E402
    FIFO_DEPTH,
    RX_FRESH,
    RX_REPAIRED,
    RX_CHECK_REPAIR,
    RX_DROPPED,
    RX_PENDING,
    link_receiver,
)

PERIOD = 10
SOURCE_BITS = 4


def flip(codeword, index):
    return codeword ^ (1 << index)


def double_flip(codeword, index_a, index_b):
    return flip(flip(codeword, index_a), index_b)


def make_dut():
    clk = Signal(False)
    reset_n = ResetSignal(1, active=0, isasync=True)
    rx_codeword = Signal(intbv(0)[CODEWORD_BITS:])
    rx_valid = Signal(False)
    rx_source = Signal(intbv(0)[SOURCE_BITS:])
    tx_codeword = Signal(intbv(0)[CODEWORD_BITS:])
    tx_payload = Signal(intbv(0)[PAYLOAD_BITS:])
    tx_source = Signal(intbv(0)[SOURCE_BITS:])
    tx_status = Signal(intbv(0)[3:])
    tx_valid = Signal(False)
    tx_ready = Signal(False)
    link_confirmed = Signal(True)
    repair_position = Signal(intbv(0)[4:])
    repair_valid = Signal(False)
    dropped_position = Signal(intbv(0)[4:])
    dropped_valid = Signal(False)
    fifo_count = Signal(intbv(0)[3:])

    dut = link_receiver(
        clk,
        reset_n,
        rx_codeword,
        rx_valid,
        rx_source,
        tx_codeword,
        tx_payload,
        tx_source,
        tx_status,
        tx_valid,
        tx_ready,
        link_confirmed,
        repair_position,
        repair_valid,
        dropped_position,
        dropped_valid,
        fifo_count,
    )
    signals = dict(
        clk=clk,
        reset_n=reset_n,
        rx_codeword=rx_codeword,
        rx_valid=rx_valid,
        rx_source=rx_source,
        tx_codeword=tx_codeword,
        tx_payload=tx_payload,
        tx_source=tx_source,
        tx_status=tx_status,
        tx_valid=tx_valid,
        tx_ready=tx_ready,
        link_confirmed=link_confirmed,
        repair_position=repair_position,
        repair_valid=repair_valid,
        dropped_position=dropped_position,
        dropped_valid=dropped_valid,
        fifo_count=fifo_count,
    )
    return dut, signals


@block
def harness(signals, sequence, results, snapshot, consumer_gap=0, hold_pulses=0):
    clk = signals["clk"]
    reset_n = signals["reset_n"]
    rx_codeword = signals["rx_codeword"]
    rx_valid = signals["rx_valid"]
    rx_source = signals["rx_source"]
    tx_codeword = signals["tx_codeword"]
    tx_payload = signals["tx_payload"]
    tx_source = signals["tx_source"]
    tx_status = signals["tx_status"]
    tx_valid = signals["tx_valid"]
    tx_ready = signals["tx_ready"]

    @always(delay(PERIOD // 2))
    def clockgen():
        clk.next = not clk

    @instance
    def driver():
        reset_n.next = 0
        rx_valid.next = 0
        yield clk.negedge
        yield clk.negedge
        reset_n.next = 1
        yield clk.negedge

        for source, codeword in sequence:
            while signals["fifo_count"] == FIFO_DEPTH:
                yield clk.negedge
            rx_codeword.next = codeword
            rx_source.next = source
            rx_valid.next = 1
            yield clk.negedge
            rx_valid.next = 0
            for _ in range(consumer_gap):
                yield clk.negedge
        while len(results) < len(sequence):
            yield clk.negedge
        raise StopSimulation

    @instance
    def consumer():
        tx_ready.next = 0
        yield reset_n.negedge
        yield reset_n.posedge
        delivered = 0
        held_down = 0
        while True:
            yield clk.posedge
            yield delay(1)
            if held_down > 0:
                held_down -= 1
            if tx_valid and tx_ready:
                results.append(
                    (
                        int(tx_codeword),
                        int(tx_payload),
                        int(tx_source),
                        int(tx_status),
                    )
                )
                delivered += 1
                tx_ready.next = 0
                if hold_pulses and delivered == 1:
                    held_down = hold_pulses
                if delivered == len(sequence):
                    snapshot["repair_valid"] = int(signals["repair_valid"])
                    snapshot["repair_position"] = int(
                        signals["repair_position"]
                    )
                    snapshot["dropped_valid"] = int(signals["dropped_valid"])
                    snapshot["dropped_position"] = int(
                        signals["dropped_position"]
                    )
                    snapshot["link_confirmed"] = int(
                        signals["link_confirmed"]
                    )
                    snapshot["fifo_count"] = int(signals["fifo_count"])
            elif held_down == 0 and delivered < len(sequence):
                tx_ready.next = 1

    return clockgen, driver, consumer


def run(sequence, consumer_gap=0, hold_pulses=0):
    dut, signals = make_dut()
    results = []
    snapshot = {}
    bench = harness(
        signals,
        sequence,
        results,
        snapshot,
        consumer_gap=consumer_gap,
        hold_pulses=hold_pulses,
    )
    sim = Simulation(dut, bench)
    sim.run(quiet=True)
    return snapshot, results


def test_codec_reference_matches_itself():
    for payload in range(256):
        codeword = encode_hamming(payload)
        status, decoded, position = decode_hamming(codeword)
        assert status == STATUS_CLEAN
        assert decoded == payload
        assert position == -1


def test_every_single_error_is_correctable():
    for payload in (0, 1, 0x55, 0xAA, 0xFF):
        codeword = encode_hamming(payload)
        for index in range(CODEWORD_BITS):
            status, decoded, position = decode_hamming(flip(codeword, index))
            assert decoded == payload
            assert position == index
            if index in (0, 1, 3, 7, 12):
                assert status == STATUS_CHECK_FIX
            else:
                assert status == STATUS_CORRECTED


def test_double_errors_are_uncorrectable():
    codeword = encode_hamming(0x3C)
    for index_a in range(CODEWORD_BITS):
        for index_b in range(index_a + 1, CODEWORD_BITS):
            status, _, _ = decode_hamming(
                double_flip(codeword, index_a, index_b)
            )
            assert status == STATUS_UNCORRECTABLE


def test_clean_headers_accepted_every_beat():
    sequence = [
        (index & 0xF, encode_hamming(0x10 + index)) for index in range(6)
    ]
    _, results = run(sequence)
    assert len(results) == 6
    for index, (codeword, payload, source, status) in enumerate(results):
        assert codeword == sequence[index][1]
        assert payload == 0x10 + index
        assert source == index
        assert status == RX_FRESH


def test_single_payload_error_repaired_while_confirmed():
    good = encode_hamming(0x47)
    damaged = flip(good, 2)  # position 3 is a payload bit
    assert decode_hamming(damaged)[0] == STATUS_CORRECTED
    sequence = [(1, good), (2, damaged), (3, good)]
    snapshot, results = run(sequence)
    statuses = [entry[3] for entry in results]
    assert statuses == [RX_FRESH, RX_REPAIRED, RX_FRESH]
    assert results[1][1] == 0x47
    assert results[1][0] == damaged
    assert snapshot["repair_valid"] == 1
    assert snapshot["repair_position"] == 2
    assert snapshot["link_confirmed"] == 1


def test_check_byte_error_is_distinct_from_payload_error():
    good = encode_hamming(0x61)
    check_damage = flip(good, 0)  # check bit at hamming position 1
    payload_damage = flip(good, 4)  # hamming position 5 is payload bit
    assert decode_hamming(check_damage)[0] == STATUS_CHECK_FIX
    assert decode_hamming(payload_damage)[0] == STATUS_CORRECTED

    # A clean header between the two anomalies re-confirms the boundary so
    # each single error is judged while the link is in the confirmed state.
    sequence = [(1, check_damage), (2, good), (3, payload_damage)]
    _, results = run(sequence)
    assert results[0][3] == RX_CHECK_REPAIR
    assert results[0][1] == 0x61
    assert results[1][3] == RX_FRESH
    assert results[2][3] == RX_REPAIRED
    assert results[2][1] == 0x61


def test_consecutive_anomalies_with_same_class_second_one_rejected():
    # The narrative failure: first single error is correctly repaired, then
    # a continuously disturbed header with the very same syndrome class must
    # not be accepted as another repair.
    first_good = encode_hamming(0x2A)
    first_damage = flip(first_good, 2)

    disturbed_good = encode_hamming(0x71)
    # Two flipped bits can land on a syndrome that looks like a single
    # payload error once the overall parity is ignored by a naive receiver.
    disturbed = double_flip(disturbed_good, 2, 12)
    assert decode_hamming(disturbed)[0] == STATUS_UNCORRECTABLE

    clean_again = encode_hamming(0x9E)
    sequence = [
        (1, first_good),
        (2, first_damage),
        (3, disturbed),
        (4, clean_again),
    ]
    snapshot, results = run(sequence)
    statuses = [entry[3] for entry in results]
    assert statuses == [
        RX_FRESH,
        RX_REPAIRED,
        RX_DROPPED,
        RX_FRESH,
    ]
    # The disturbed header must never masquerade as the true sample.
    assert results[2][3] == RX_DROPPED
    assert snapshot["dropped_valid"] == 1
    # Clean header re-confirms the boundary and normal flow resumes.
    assert results[3][3] == RX_FRESH
    assert results[3][1] == 0x9E
    assert snapshot["link_confirmed"] == 1


def test_uncorrectable_while_disturbed_keeps_boundary_unconfirmed():
    good_a = encode_hamming(0x11)
    good_b = encode_hamming(0x22)
    broken = double_flip(encode_hamming(0x33), 1, 5)
    single_after = flip(encode_hamming(0x44), 2)
    good_c = encode_hamming(0x55)
    sequence = [
        (1, good_a),
        (2, broken),
        (3, single_after),
        (4, good_b),
        (5, good_c),
    ]
    _, results = run(sequence)
    statuses = [entry[3] for entry in results]
    assert statuses == [
        RX_FRESH,
        RX_DROPPED,
        RX_PENDING,
        RX_FRESH,
        RX_FRESH,
    ]


def test_single_error_after_disturbance_is_pending_not_repaired():
    # Two consecutive anomalous headers share the same syndrome class.  Only
    # the first, while the boundary was still confirmed, may be delivered as a
    # repair; the next one during the disturbed period must stay pending.
    first = flip(encode_hamming(0x37), 2)
    second = flip(encode_hamming(0x82), 2)
    clean = encode_hamming(0x9E)
    sequence = [(1, first), (2, second), (3, clean)]
    _, results = run(sequence)
    statuses = [entry[3] for entry in results]
    assert statuses == [RX_REPAIRED, RX_PENDING, RX_FRESH]
    # The pending header is not delivered as a corrected payload.
    assert results[1][3] == RX_PENDING
    assert results[2][1] == 0x9E


def test_held_output_is_immune_to_new_samples():
    good = encode_hamming(0x88)
    damaged = flip(good, 2)
    sequence = [
        (1, good),
        (2, damaged),
        (3, encode_hamming(0x99)),
        (4, encode_hamming(0xAA)),
    ]
    snapshot, results = run(sequence, hold_pulses=8)
    # All four samples are eventually delivered, in order, with the
    # statuses that were qualified at their arrival beat.
    assert [entry[3] for entry in results] == [
        RX_FRESH,
        RX_REPAIRED,
        RX_FRESH,
        RX_FRESH,
    ]
    assert [entry[2] for entry in results] == [1, 2, 3, 4]
    assert results[1][1] == 0x88
    # The FIFO never exceeded its fixed capacity.
    assert snapshot["fifo_count"] <= FIFO_DEPTH


def test_fifo_has_fixed_capacity():
    assert FIFO_DEPTH == 4


def test_repair_and_drop_evidence_coexist():
    # A genuine repair and an indeterminate header must both remain
    # observable through independent fixed-capacity status registers.
    repaired = flip(encode_hamming(0x3A), 2)
    dropped = double_flip(encode_hamming(0xC5), 1, 5)
    clean = encode_hamming(0x0F)
    sequence = [(1, repaired), (2, dropped), (3, clean)]
    snapshot, results = run(sequence)
    assert [entry[3] for entry in results] == [
        RX_REPAIRED,
        RX_DROPPED,
        RX_FRESH,
    ]
    assert snapshot["repair_valid"] == 1
    assert snapshot["repair_position"] == 2
    assert snapshot["dropped_valid"] == 1


def test_backpressure_holds_published_conclusion():
    # Flood the receiver while the consumer keeps ready low.  The FIFO caps
    # at its fixed depth, the already published word stays frozen and no
    # accepted sample is silently rewritten once draining resumes.
    sequence = [
        (index & 0xF, encode_hamming(index)) for index in range(8)
    ]
    snapshot, results = run(sequence, hold_pulses=12)
    # The first sample was published and held; the rest drain in order.
    assert results[0][2] == 0
    assert results[0][3] == RX_FRESH
    sources = [entry[2] for entry in results]
    assert sources == list(range(8))
    assert all(entry[3] == RX_FRESH for entry in results)
    assert snapshot["fifo_count"] <= FIFO_DEPTH


def test_parity_helper():
    assert parity12(0) == 0
    assert parity12(1) == 1
    assert parity12(0xFFF) == 0  # twelve ones -> even parity


def test_randomized_stream_matches_reference_model():
    import random

    rng = random.Random(20261210)
    sequence = []
    expected = []
    confirmed = True
    for source in range(60):
        payload = rng.randrange(256)
        codeword = encode_hamming(payload)
        roll = rng.randrange(10)
        if roll < 6:
            status, decoded, _ = decode_hamming(codeword)
            injected = codeword
        elif roll < 9:
            index = rng.randrange(CODEWORD_BITS)
            injected = flip(codeword, index)
            status, decoded, _ = decode_hamming(injected)
        else:
            index_a = rng.randrange(CODEWORD_BITS)
            index_b = (index_a + 1 + rng.randrange(CODEWORD_BITS - 1)) % (
                CODEWORD_BITS
            )
            injected = double_flip(codeword, index_a, index_b)
            status, decoded, _ = decode_hamming(injected)
        sequence.append((source & 0xF, injected))

        if status == STATUS_CLEAN:
            expected.append((RX_FRESH, payload))
            confirmed = True
        elif confirmed and status in (
            STATUS_CORRECTED,
            STATUS_CHECK_FIX,
        ):
            expected_status = (
                RX_CHECK_REPAIR
                if status == STATUS_CHECK_FIX
                else RX_REPAIRED
            )
            expected.append((expected_status, decoded))
            confirmed = False
        elif status == STATUS_UNCORRECTABLE:
            expected.append((RX_DROPPED, decoded))
            confirmed = False
        else:
            expected.append((RX_PENDING, decoded))
            confirmed = False

    _, results = run(sequence)
    assert len(results) == len(expected)
    for index, (record, (exp_status, exp_payload)) in enumerate(
        zip(results, expected)
    ):
        assert record[3] == exp_status, (index, record[3], exp_status)
        if exp_status in (RX_FRESH, RX_REPAIRED, RX_CHECK_REPAIR):
            assert record[1] == exp_payload
