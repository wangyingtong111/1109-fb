#!/usr/bin/env python3

#
# This file is part of LiteICLink.
#
# Copyright (c) 2026 Florent Kermarrec <florent@enjoy-digital.fr>
# SPDX-License-Identifier: BSD-2-Clause

import unittest

from migen import *

from litex.gen import *
from litex.gen.sim import *

from liteiclink.serwb.packet import Depacketizer, PREAMBLE

# Helpers ------------------------------------------------------------------------------------------

def drive_word(sink, data):
    """Hold a word until it is accepted, leaving valid high on return (no trailing bubble)."""
    yield sink.valid.eq(1)
    yield sink.data.eq(data)
    yield
    while not (yield sink.ready):
        yield


def open_packet(dut, words=1):
    """Send preamble + header of a `words`-word payload, leaving the FSM in DATA."""
    yield from drive_word(dut.sink, PREAMBLE)
    yield from drive_word(dut.sink, ((4*words) << 8) | words)


# Test Depacketizer wait diagnostics ----------------------------------------------------------------

class TestSERWBPacketWaits(unittest.TestCase):
    def waits(self, dut):
        return (
            (yield dut.wait_counters.waiting_input),
            (yield dut.wait_counters.waiting_output),
        )

    def test_input_starvation_counted_alone(self):
        # Silence on the line while a packet is open: only input waits accumulate.
        dut     = Depacketizer(clk_freq=int(1e6), timeout=1e-3)
        results = {}
        def generator():
            yield dut.source.ready.eq(1)
            yield from open_packet(dut)
            yield dut.sink.valid.eq(0)
            for _ in range(10):
                yield
            results["during"] = yield from self.waits(dut)
            # Finish the packet with the payload word.
            yield from drive_word(dut.sink, 0xcafecafe)
            yield dut.sink.valid.eq(0)
            for _ in range(3):
                yield
            results["after"] = yield from self.waits(dut)
        run_simulation(dut, generator())
        self.assertEqual(results["during"][1], 0)       # No backpressure.
        self.assertEqual(results["after"], (10, 0))     # Exactly the 10 silent cycles.

    def test_backpressure_counted_alone(self):
        # A received word held by a non-ready downstream: only output waits accumulate, and the
        # timeout (20 cycles) must not fire even though the stall is longer than it.
        dut     = Depacketizer(clk_freq=int(1e6), timeout=20e-6)
        results = {}
        def generator():
            yield dut.source.ready.eq(0)
            yield from open_packet(dut)
            # Keep a payload word available: every held cycle is then purely a backpressure wait.
            yield dut.sink.valid.eq(1)
            yield dut.sink.data.eq(0x11111111)
            for _ in range(30):
                yield
            results["input_waits"]  = (yield dut.wait_counters.waiting_input)
            results["output_waits"] = (yield dut.wait_counters.waiting_output)
            results["timeout"]      = (yield dut.timer.done)
            results["error"]        = (yield dut.source.error)
            # Drain: the held word is delivered and the count stops growing.
            yield dut.source.ready.eq(1)
            for _ in range(5):
                yield
            results["final"] = yield from self.waits(dut)
        run_simulation(dut, generator())
        self.assertEqual(results["input_waits"], 0)
        self.assertGreaterEqual(results["output_waits"], 29)
        self.assertEqual(results["timeout"], 0)        # Not a line abort.
        self.assertEqual(results["error"], 0)
        self.assertEqual(results["final"][0], 0)
        self.assertEqual(results["final"][1], 30)

    def test_reads_do_not_change_counts(self):
        # Repeated observation of the published counters must not alter the recorded events.
        dut     = Depacketizer(clk_freq=int(1e6), timeout=1e-3)
        results = {}
        def generator():
            yield dut.source.ready.eq(1)
            yield from open_packet(dut)
            yield dut.sink.valid.eq(0)
            for _ in range(7):
                yield
            yield from drive_word(dut.sink, 0xdeadbeef)
            yield dut.sink.valid.eq(0)
            for _ in range(2):
                yield
            snapshot = yield from self.waits(dut)
            for _ in range(25):
                self.assertEqual((yield from self.waits(dut)), snapshot)
                yield
            results["snapshot"] = snapshot
        run_simulation(dut, generator())
        self.assertEqual(results["snapshot"], (7, 0))

    def test_line_abort_still_times_out(self):
        # A real line interruption (no input word) must still be reported as an error packet,
        # independently of any backpressure, and reception resynchronizes on the next preamble.
        dut      = Depacketizer(clk_freq=int(1e6), timeout=20e-6)
        received = []
        observed = {"timed_out": False}
        def generator():
            yield dut.source.ready.eq(1)
            # Truncated packet: header announces two payload words but only one is sent.
            yield from drive_word(dut.sink, PREAMBLE)
            yield from drive_word(dut.sink, (8 << 8) | 2)
            yield from drive_word(dut.sink, 0xdeadbeef)
            yield dut.sink.valid.eq(0)
            for _ in range(40):
                if (yield dut.timer.done):
                    observed["timed_out"] = True
                yield
            # New, legal packet after the truncated one.
            yield from drive_word(dut.sink, PREAMBLE)
            yield from drive_word(dut.sink, (4 << 8) | 2)
            yield from drive_word(dut.sink, 0xcafecafe)
            yield dut.sink.valid.eq(0)
            for _ in range(6):
                yield
            # The timeout fired on input starvation (never on backpressure).
            self.assertTrue(observed["timed_out"])
            self.assertEqual((yield dut.wait_counters.waiting_output), 0)
        @passive
        def checker():
            while True:
                if (yield dut.source.valid) and (yield dut.source.ready):
                    received.append(((yield dut.source.data), (yield dut.source.last),
                                     (yield dut.source.error)))
                yield
        run_simulation(dut, [generator(), checker()])
        # Error word of the truncated packet, then the independent valid packet.
        self.assertIn(1, [e for d, l, e in received])             # Truncation reported as error.
        error_word = next(d for d, l, e in received if e == 1)
        self.assertEqual(error_word, 0xdeadbeef)
        self.assertIn((0xcafecafe, 1, 0), received)

    def test_back_to_back_short_frames_no_wait(self):
        # No receive pressure: back-to-back one-word frames flow at line rate, with neither wait
        # counter moving and no inserted idle word between frames.
        dut     = Depacketizer(clk_freq=int(1e6))
        accepted, results = [], {}
        def generator():
            yield dut.source.ready.eq(1)
            words = [PREAMBLE, (4 << 8) | 1, 0xaaaa,
                     PREAMBLE, (4 << 8) | 2, 0xbbbb]
            for data in words:
                yield from drive_word(dut.sink, data)
            yield dut.sink.valid.eq(0)
            for _ in range(4):
                yield
            results["waits"] = yield from self.waits(dut)
        @passive
        def checker():
            while True:
                if (yield dut.source.valid) and (yield dut.source.ready):
                    accepted.append(((yield dut.source.data), (yield dut.source.last)))
                yield
        run_simulation(dut, [generator(), checker()])
        self.assertEqual(accepted, [(0xaaaa, 1), (0xbbbb, 1)])
        self.assertEqual(results["waits"], (0, 0))


if __name__ == "__main__":
    unittest.main()

