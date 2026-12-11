#
# This file is part of LiteEth.
#
# Copyright (c) 2026 LiteEth contributors
# SPDX-License-Identifier: BSD-2-Clause
#

import unittest
from pathlib import Path

from migen import Signal, run_simulation

from litex.soc.interconnect.stream import Record

from liteeth.phy.parallel.xgmii import (
    LiteEthPHYXGMIIRX,
    LiteEthPHYXGMIIRXBoundaryObserver,
)
from test.test_xgmii_phy import XGMII64bCSVReader
from test.test_stream import stream_collector


IDLE = 0x07
START = 0xFB
END = 0xFD
IDLE_WORD = 0x0707070707070707
CANONICAL_START_WORD = 0xD5555555555555FB


def lanes_word(lanes):
    """Encode (value, is_control) pairs; lane 0 is the low byte."""
    ctl = 0
    data = 0
    for lane, (value, is_control) in enumerate(lanes):
        data |= value << (8 * lane)
        if is_control:
            ctl |= 1 << lane
    return ctl, data


def control_lane(value):
    return value, True


def data_lane(value):
    return value, False


def run_observer(words, settle=12, trace=False):
    ctl = Signal(8)
    data = Signal(64)
    dut = LiteEthPHYXGMIIRXBoundaryObserver(ctl, data)
    results = []
    samples = []
    diagnostics = []

    def stimulus():
        yield ctl.eq(0xFF)
        yield data.eq(IDLE_WORD)
        yield
        for word_ctl, word_data in words:
            yield ctl.eq(word_ctl)
            yield data.eq(word_data)
            yield
        for _ in range(settle):
            yield ctl.eq(0xFF)
            yield data.eq(IDLE_WORD)
            yield

    def monitor():
        for _ in range(len(words) + settle + 40):
            yield
            if (yield dut.readback.done):
                rb = dut.readback
                results.append((
                    (yield rb.valid),
                    (yield rb.done),
                    (yield rb.count),
                    (yield rb.start_slot),
                    (yield rb.start_slot_index),
                    (yield rb.end_column),
                    (yield rb.last_valid_column),
                    (yield rb.byte_count),
                    (yield rb.error),
                ))
            if trace:
                rb = dut.readback
                live = dut.live
                events = dut.events
                samples.append((
                    (yield rb.count),
                    (yield rb.byte_count),
                    (yield live.active),
                    (yield live.start_slot),
                    (yield live.byte_count),
                    (yield events.aborted),
                    (yield events.orphan_end),
                ))

        dg = dut.diagnostics
        diagnostics.append((
            (yield dg.aborted_count),
            (yield dg.orphan_end_count),
            (yield dg.invalid_control_count),
            (yield dg.mismatch_count),
        ))

    run_simulation(dut, [stimulus(), monitor()])
    return dut, results, samples, diagnostics[0]


class TestXGMIIRXSlotBoundary(unittest.TestCase):
    def test_capture_length_32_and_1526_physical_slots(self):
        csv_file = Path(__file__).parent / "assets" / "xgmii_bus_capture.csv"
        expected = [
            (4, 2, 1, 1526),
            (4, 2, 1, 1526),
            (0, 6, 5, 1526),
            (0, 6, 5, 1526),
            (4, 2, 1, 1526),
            (4, 2, 1, 1526),
            (0, 6, 5, 1526),
            (0, 6, 5, 1526),
            (4, 2, 1, 1526),
            (4, 2, 1, 1526),
            (0, 6, 5, 1526),
            (0, 6, 5, 1526),
            (4, 2, 1, 1526),
            (4, 2, 1, 1526),
            (0, 0, 7, 32),
        ]

        for with_pipelining in (False, True):
            with self.subTest(with_pipelining=with_pipelining):
                reader = XGMII64bCSVReader(
                    csv_file.resolve(), complete_trailing_transaction=True
                )
                interface = Record([("rx_ctl", 8), ("rx_data", 64)])
                dut = LiteEthPHYXGMIIRX(
                    interface, 64, with_pipelining=with_pipelining
                )
                packets = []
                boundaries = []

                def boundary_monitor():
                    for _ in range(5000):
                        yield
                        if (yield dut.boundary.done):
                            rb = dut.boundary
                            boundaries.append((
                                (yield rb.count),
                                (yield rb.start_slot),
                                (yield rb.end_column),
                                (yield rb.last_valid_column),
                                (yield rb.byte_count),
                                (yield rb.error),
                                (yield rb.valid),
                            ))
                            if len(boundaries) == len(expected):
                                return

                run_simulation(dut, [
                    reader.inject(interface),
                    stream_collector(
                        dut.source,
                        dest=packets,
                        stop_cond=reader.done,
                        seed=42,
                        debug_print=False,
                        ready_rand=0,
                    ),
                    boundary_monitor(),
                ])

                self.assertEqual(len(packets), 15)
                self.assertEqual(
                    [len(packet.data) for packet in packets],
                    [1526] * 14 + [32],
                )
                self.assertEqual(len(boundaries), 15)

                for index, (boundary, expected_boundary, packet) in enumerate(
                        zip(boundaries, expected, packets)):
                    count, start_slot, end_column, last_column, byte_count, error, valid = boundary
                    exp_start, exp_end, exp_last, exp_bytes = expected_boundary
                    self.assertEqual(valid, 1, msg=index)
                    self.assertEqual(count, index + 1, msg=index)
                    self.assertEqual(start_slot, exp_start, msg=index)
                    self.assertEqual(end_column, exp_end, msg=index)
                    self.assertEqual(last_column, exp_last, msg=index)
                    self.assertEqual(byte_count, exp_bytes, msg=index)
                    self.assertEqual(byte_count, len(packet.data), msg=index)
                    self.assertEqual(error, 0, msg=index)

    def test_same_beat_tail_and_next_start_are_separate_frames(self):
        start_word = (0x01, CANONICAL_START_WORD)
        payload_word = lanes_word([
            data_lane(0x11), data_lane(0x22), data_lane(0x33), data_lane(0x44),
            data_lane(0x55), data_lane(0x66), data_lane(0x77), data_lane(0x88),
        ])

        # One word contains the old frame's final data byte (0xA5) and END in
        # column 2, an IDLE in column 3, and the next SOP in legal column 4.
        mixed_word = lanes_word([
            data_lane(0x01),
            data_lane(0xA5),
            control_lane(END),
            control_lane(IDLE),
            control_lane(START),
            data_lane(0x55),
            data_lane(0x55),
            data_lane(0x55),
        ])

        shifted_preamble_and_next_payload = lanes_word([
            data_lane(0x55), data_lane(0x55), data_lane(0x55), data_lane(0xD5),
            data_lane(0xA5),  # First payload byte of next frame equals old tail.
            data_lane(0x01), data_lane(0x02), data_lane(0x03),
        ])
        next_payload = lanes_word([
            data_lane(x) for x in (0x10, 0x11, 0x12, 0x13, 0x14, 0x15, 0x16, 0x17)
        ])
        next_end = lanes_word([
            data_lane(0x20), data_lane(0x21), data_lane(0x22),
            data_lane(0x23), data_lane(0x24), data_lane(0x25),
            control_lane(END),
            control_lane(IDLE),
        ])

        _, results, _, diagnostics = run_observer([
            start_word,
            payload_word,
            mixed_word,
            shifted_preamble_and_next_payload,
            next_payload,
            next_end,
        ])

        self.assertEqual(len(results), 2)
        # valid, done, count, start_slot, start_index, end_column,
        # last_valid_column, byte_count, error.
        self.assertEqual(results[0], (1, 1, 1, 0, 0, 2, 1, 18, 0))
        self.assertEqual(results[1], (1, 1, 2, 4, 1, 6, 5, 26, 0))
        self.assertEqual(diagnostics, (0, 0, 0, 0))

    def test_control_valued_data_bytes_are_not_controls(self):
        start_word = (0x01, CANONICAL_START_WORD)
        control_valued_payload = lanes_word([
            data_lane(START),
            data_lane(END),
            data_lane(IDLE),
            data_lane(0x10), data_lane(0x20), data_lane(0x30),
            data_lane(0x40), data_lane(0x50),
        ])
        end_word = lanes_word([
            data_lane(0x60), data_lane(0x61), data_lane(0x62), data_lane(0x63),
            control_lane(END),
            control_lane(IDLE),
            control_lane(IDLE),
            control_lane(IDLE),
        ])

        _, results, _, diagnostics = run_observer([
            start_word, control_valued_payload, end_word
        ])
        self.assertEqual(len(results), 1)
        self.assertEqual(results[0], (1, 1, 1, 0, 0, 4, 3, 20, 0))
        self.assertEqual(diagnostics[2], 0)  # No unrecognized control lane.
        self.assertEqual(diagnostics[3], 0)  # No boundary mismatch.

    def test_tail_readback_visible_within_two_interface_beats(self):
        ctl = Signal(8)
        data = Signal(64)
        dut = LiteEthPHYXGMIIRXBoundaryObserver(ctl, data)
        eop_cycles = []
        done_cycles = []

        words = [
            (0x01, CANONICAL_START_WORD),
            lanes_word([data_lane(x) for x in range(8)]),
            lanes_word([
                data_lane(0x60), data_lane(0x61), data_lane(0x62), data_lane(0x63),
                control_lane(END),
                control_lane(IDLE), control_lane(IDLE), control_lane(IDLE),
            ]),
        ]

        def stimulus():
            yield ctl.eq(0xFF)
            yield data.eq(IDLE_WORD)
            yield
            for word_ctl, word_data in words:
                yield ctl.eq(word_ctl)
                yield data.eq(word_data)
                yield
            for _ in range(8):
                yield ctl.eq(0xFF)
                yield data.eq(IDLE_WORD)
                yield

        def monitor():
            cycle = 0
            for _ in range(30):
                yield
                cycle += 1
                current_ctl = (yield ctl)
                current_data = (yield data)
                has_end = any(
                    ((current_ctl >> lane) & 1) and
                    ((current_data >> (8 * lane)) & 0xFF == END)
                    for lane in range(8)
                )
                if has_end:
                    eop_cycles.append(cycle)
                if (yield dut.readback.done):
                    done_cycles.append(cycle)

        run_simulation(dut, [stimulus(), monitor()])
        self.assertEqual(len(eop_cycles), 1)
        self.assertEqual(len(done_cycles), 1)
        self.assertLessEqual(done_cycles[0] - eop_cycles[0], 2)

    def test_incomplete_frame_does_not_clear_previous_accepted_result(self):
        first_start = (0x01, CANONICAL_START_WORD)
        first_payload = lanes_word([data_lane(x) for x in range(8)])
        first_end = lanes_word([
            data_lane(0xF7), data_lane(0x9C),
            control_lane(END),
            control_lane(IDLE), control_lane(IDLE),
            control_lane(IDLE), control_lane(IDLE),
            control_lane(IDLE),
        ])

        incomplete_shifted_start = (0x1F, 0x555555FB07070707)
        incomplete_data = lanes_word([data_lane(x) for x in range(0x40, 0x48)])

        next_start = (0x01, CANONICAL_START_WORD)
        next_payload = lanes_word([data_lane(x) for x in range(0x80, 0x88)])
        next_end = lanes_word([
            data_lane(x) for x in range(0x90, 0x96)
        ] + [
            control_lane(END),
            control_lane(IDLE),
        ])

        _, results, samples, diagnostics = run_observer([
            first_start, first_payload, first_end,
            incomplete_shifted_start, incomplete_data,
            next_start, next_payload, next_end,
        ], trace=True)

        self.assertEqual(len(results), 2)
        self.assertEqual(results[0][2:8], (1, 0, 0, 2, 1, 18))
        self.assertEqual(results[1][2:8], (2, 0, 0, 6, 5, 22))
        self.assertEqual(diagnostics[0], 1)  # One incomplete frame aborted.
        self.assertEqual(diagnostics[1], 0)
        self.assertEqual(diagnostics[2], 0)
        self.assertEqual(diagnostics[3], 0)

        # While the incomplete shifted frame is live, the last committed legal
        # frame remains readable and the live context reports slot 4.
        self.assertTrue(any(
            sample[0] == 1 and sample[1] == 18 and
            sample[2] == 1 and sample[3] == 4
            for sample in samples
        ), samples)

    def test_observer_can_be_disabled_without_changing_source(self):
        interface = Record([("rx_ctl", 8), ("rx_data", 64)])
        dut = LiteEthPHYXGMIIRX(
            interface, 64, with_pipelining=False,
            with_boundary_observer=False,
        )
        self.assertIsNone(dut.boundary)
        self.assertIsNone(dut.boundary_observer)
        self.assertEqual(len(dut.source.data), 64)


if __name__ == "__main__":
    unittest.main()
