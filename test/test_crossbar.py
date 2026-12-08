#
# This file is part of LiteSPI.
#
# Copyright (c) 2026 LiteSPI Developers
# SPDX-License-Identifier: BSD-2-Clause

import unittest

from migen import *
from migen.sim import run_simulation

from litespi.crossbar import LiteSPICrossbar


class _CrossbarDUT(Module):
    def __init__(self):
        self.cs0  = Signal(2)
        self.cs1  = Signal(2)
        self.req0 = Signal()
        self.req1 = Signal()
        self.rel0 = Signal()
        self.rel1 = Signal()

        self.submodules.crossbar = crossbar = LiteSPICrossbar("sys", cs_width=2)
        self.p0 = crossbar.get_port(self.cs0, self.req0, self.rel0)
        self.p1 = crossbar.get_port(self.cs1, self.req1, self.rel1)

        self.comb += [
            self.p0.source.ready.eq(1),
            self.p1.source.ready.eq(1),
            crossbar.master.source.ready.eq(1),
        ]


class _CrossbarResetDUT(Module):
    def __init__(self):
        self.cs0  = Signal(2)
        self.req0 = Signal()

        crossbar = LiteSPICrossbar("sys", cs_width=2)
        self.submodules.crossbar = self.crossbar = ResetInserter()(crossbar)
        self.p0 = crossbar.get_port(self.cs0, self.req0)

        self.comb += [
            self.p0.source.ready.eq(1),
            self.crossbar.master.source.ready.eq(1),
        ]


class TestLiteSPICrossbar(unittest.TestCase):
    def _start_user(self, dut, user, cycles=8):
        cs  = dut.cs0 if user == 0 else dut.cs1
        req = dut.req0 if user == 0 else dut.req1
        yield cs.eq(0b01 if user == 0 else 0b10)
        yield req.eq(1)
        for _ in range(cycles):
            if (yield dut.crossbar.grant_valid) and (yield dut.crossbar.grant) == user:
                return
            yield
        self.fail(f"user {user} was not granted")

    def _send_transfer(self, dut, port, data, cycles=8):
        yield port.sink.data.eq(data)
        yield port.sink.len.eq(8)
        yield port.sink.width.eq(1)
        yield port.sink.mask.eq(1)
        yield port.sink.valid.eq(1)
        yield
        for _ in range(cycles):
            if (yield port.sink.ready):
                yield port.sink.valid.eq(0)
                yield
                return
            yield
        self.fail("transfer was not accepted")

    def _send_response(self, dut, data, cycles=8):
        yield dut.crossbar.master.sink.data.eq(data)
        yield dut.crossbar.master.sink.valid.eq(1)
        yield
        for _ in range(cycles):
            if (yield dut.crossbar.master.sink.ready):
                yield dut.crossbar.master.sink.valid.eq(0)
                yield
                return
            yield
        self.fail("response was not accepted")

    def test_same_cycle_requests_are_deterministic(self):
        for cs1 in [0b10, 0b01]:
            with self.subTest(cs1=cs1):
                dut = _CrossbarDUT()
                grants = []

                def generator():
                    yield dut.cs0.eq(0b01)
                    yield dut.cs1.eq(cs1)
                    yield dut.req0.eq(1)
                    yield dut.req1.eq(1)
                    for _ in range(8):
                        if (yield dut.crossbar.grant_valid):
                            grants.append((yield dut.crossbar.grant))
                            break
                        yield
                    yield dut.req0.eq(0)
                    yield dut.cs0.eq(0)
                    yield
                    for _ in range(8):
                        if (yield dut.crossbar.grant_valid) and (yield dut.crossbar.grant) == 1:
                            grants.append((yield dut.crossbar.grant))
                            break
                        yield

                run_simulation(dut, generator())
                self.assertEqual(grants, [0, 1])

    def test_pause_holds_grant_and_explicit_release_hands_over(self):
        dut = _CrossbarDUT()

        def generator():
            yield from self._start_user(dut, 0)
            yield from self._send_transfer(dut, dut.p0, 0x11)
            yield from self._send_response(dut, 0xaa)

            # The direct source pauses its transfer feed for an arbitrary time, but CS remains
            # active. The other source asks for a different chip and must keep waiting.
            yield dut.req0.eq(0)
            yield dut.cs1.eq(0b10)
            yield dut.req1.eq(1)
            for _ in range(64):
                self.assertEqual((yield dut.crossbar.grant), 0)
                self.assertEqual((yield dut.crossbar.grant_valid), 1)
                self.assertEqual((yield dut.crossbar.cs), 0b01)
                self.assertEqual((yield dut.p0.grant), 1)
                self.assertEqual((yield dut.p1.grant), 0)
                yield

            # Pausing is not a cancellation. A source can end the command explicitly.
            yield dut.rel0.eq(1)
            for _ in range(8):
                if (yield dut.crossbar.grant_valid) and (yield dut.crossbar.grant) == 1:
                    break
                yield
            yield dut.rel0.eq(0)
            yield dut.cs0.eq(0)
            yield dut.req0.eq(0)
            self.assertEqual((yield dut.crossbar.grant), 1)
            for _ in range(8):
                self.assertEqual((yield dut.crossbar.cs), 0b10)
                self.assertEqual((yield dut.p1.grant), 1)
                yield

        run_simulation(dut, generator())

    def test_release_waits_for_outstanding_response(self):
        dut = _CrossbarDUT()

        def generator():
            yield from self._start_user(dut, 0)
            yield from self._send_transfer(dut, dut.p0, 0x11)

            # CS and request are released in the same cycle as the TX handshake. The response is
            # still outstanding: neither the grant nor the RX destination may move yet.
            yield dut.req0.eq(0)
            yield dut.cs0.eq(0)
            yield dut.cs1.eq(0b10)
            yield dut.req1.eq(1)
            yield
            for _ in range(16):
                self.assertEqual((yield dut.crossbar.grant), 0)
                self.assertEqual((yield dut.crossbar.pending), 1)
                self.assertEqual((yield dut.crossbar.cs), 0)
                yield

            yield from self._send_response(dut, 0xa5)
            for _ in range(8):
                if (yield dut.crossbar.grant_valid) and (yield dut.crossbar.grant) == 1:
                    break
                yield
            self.assertEqual((yield dut.crossbar.grant), 1)
            for _ in range(8):
                self.assertEqual((yield dut.crossbar.cs), 0b10)
                self.assertEqual((yield dut.p1.grant), 1)
                yield

        run_simulation(dut, generator())

    def test_rx_follows_transaction_owner(self):
        dut = _CrossbarDUT()
        rx0 = []
        rx1 = []

        def generator():
            yield from self._start_user(dut, 0)
            yield from self._send_transfer(dut, dut.p0, 0x11)
            yield dut.req0.eq(0)
            yield dut.cs0.eq(0)
            yield dut.cs1.eq(0b10)
            yield dut.req1.eq(1)

            yield dut.crossbar.master.sink.data.eq(0x5a)
            yield dut.crossbar.master.sink.valid.eq(1)
            for _ in range(8):
                if (yield dut.p0.source.valid) and (yield dut.p0.source.ready):
                    rx0.append((yield dut.p0.source.data))
                    break
                yield
            yield dut.crossbar.master.sink.valid.eq(0)

            for _ in range(8):
                if (yield dut.crossbar.grant_valid) and (yield dut.crossbar.grant) == 1:
                    break
                yield

            yield from self._send_transfer(dut, dut.p1, 0x22)
            yield dut.crossbar.master.sink.data.eq(0xa5)
            yield dut.crossbar.master.sink.valid.eq(1)
            for _ in range(8):
                if (yield dut.p1.source.valid) and (yield dut.p1.source.ready):
                    rx1.append((yield dut.p1.source.data))
                    break
                yield
            yield dut.crossbar.master.sink.valid.eq(0)

        run_simulation(dut, generator())
        self.assertEqual(rx0, [0x5a])
        self.assertEqual(rx1, [0xa5])

    def test_single_source_has_no_inserted_wait(self):
        dut = _CrossbarDUT()

        def generator():
            yield from self._start_user(dut, 0)
            yield dut.p0.sink.data.eq(0x33)
            yield dut.p0.sink.len.eq(8)
            yield dut.p0.sink.width.eq(1)
            yield dut.p0.sink.mask.eq(1)
            yield dut.p0.sink.valid.eq(1)
            yield
            cycles = 0
            for _ in range(8):
                if (yield dut.p0.sink.valid) and (yield dut.p0.sink.ready):
                    break
                cycles += 1
                yield
            self.assertEqual(cycles, 0)
            yield dut.p0.sink.valid.eq(0)
            for _ in range(32):
                self.assertEqual((yield dut.crossbar.grant), 0)
                self.assertEqual((yield dut.crossbar.grant_valid), 1)
                self.assertEqual((yield dut.crossbar.cs), 0b01)
                yield

        run_simulation(dut, generator())

    def test_reset_clears_unfinished_command_and_cs(self):
        dut = _CrossbarResetDUT()

        def generator():
            yield dut.cs0.eq(0b01)
            yield dut.req0.eq(1)
            for _ in range(8):
                if (yield dut.crossbar.grant_valid):
                    break
                yield
            yield dut.p0.sink.data.eq(0x44)
            yield dut.p0.sink.len.eq(8)
            yield dut.p0.sink.width.eq(1)
            yield dut.p0.sink.mask.eq(1)
            yield dut.p0.sink.valid.eq(1)
            for _ in range(8):
                if (yield dut.p0.sink.valid) and (yield dut.p0.sink.ready):
                    break
                yield
            yield dut.p0.sink.valid.eq(0)
            yield
            self.assertEqual((yield dut.crossbar.pending), 1)

            yield dut.crossbar.reset.eq(1)
            yield dut.req0.eq(0)
            yield dut.cs0.eq(0)
            yield
            yield dut.crossbar.reset.eq(0)
            yield
            for _ in range(16):
                self.assertEqual((yield dut.crossbar.grant_valid), 0)
                self.assertEqual((yield dut.crossbar.pending), 0)
                self.assertEqual((yield dut.crossbar.cs), 0)
                yield

        run_simulation(dut, generator())


if __name__ == "__main__":
    unittest.main()
