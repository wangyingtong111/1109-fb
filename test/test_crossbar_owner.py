#
# This file is part of LiteSPI.
#
# Copyright (c) 2026 Florent Kermarrec <florent@enjoy-digital.fr>
# SPDX-License-Identifier: BSD-2-Clause

import unittest

from migen import *
from migen.sim import run_simulation

from litex.soc.interconnect import stream

from litespi.common import spi_core2phy_layout, spi_phy2core_layout
from litespi.crossbar import LiteSPICrossbar


# Delayed PHY --------------------------------------------------------------------------------------

class _DelayedPHY(Module):
    """One ordered answer per accepted transfer, held ``delay`` clock cycles before answering.

    The answer stays valid until the crossbar reads it (standard stream back-pressure), so the
    testbench never has to hit a narrow timing window. Transfers and answers are strictly ordered
    with one answer per accepted transfer.
    """
    def __init__(self, delay=8):
        self.sink   = stream.Endpoint(spi_core2phy_layout)
        self.source = stream.Endpoint(spi_phy2core_layout)
        self.cs     = Signal()

        busy      = self.busy      = Signal()
        answered  = self.answered  = Signal()
        timer     = self.timer     = Signal(8)
        data      = self.data      = Signal(32)

        self.comb += [
            self.sink.ready.eq(~busy),
            self.source.valid.eq(busy & answered),
            self.source.data.eq(data),
        ]

        self.sync += [
            If(~busy,
                If(self.sink.valid,
                    busy.eq(1),
                    answered.eq(0),
                    timer.eq(delay),
                    data.eq(self.sink.data),
                )
            ).Elif(~answered,
                If(timer == 0,
                    answered.eq(1),
                ).Else(
                    timer.eq(timer - 1),
                )
            ).Elif(self.source.ready,
                # Answer consumed: ready for the next ordered transfer.
                busy.eq(0),
                answered.eq(0),
            )
        ]


# DUT ----------------------------------------------------------------------------------------------

class _CrossbarDUT(Module):
    """Two request ports sharing one crossbar/PHY, optionally with a separate PHY clock domain."""
    def __init__(self, cd="sys", delay=8):
        if cd != "sys":
            self.clock_domains.cd_spi = ClockDomain()

        self.submodules.crossbar = crossbar = LiteSPICrossbar(cd, cs_width=2)

        phy = _DelayedPHY(delay=delay)
        if cd != "sys":
            phy = ClockDomainsRenamer(cd)(phy)
        self.submodules.phy = phy

        self.ports = []
        for index in range(2):
            cs = Signal(2)
            self.comb += cs[index].eq(1)
            request = Signal()
            port = crossbar.get_port(cs, request)
            self.ports.append((port, request))

        if cd == "sys":
            self.comb += [
                crossbar.master.source.connect(phy.sink),
                phy.source.connect(crossbar.master.sink),
            ]
        else:
            self.comb += [
                crossbar.phy_source.connect(phy.sink),
                phy.source.connect(crossbar.phy_sink),
            ]


def _send(port, request, data):
    """Present one transfer and block until the crossbar accepts it."""
    yield request.eq(1)
    yield port.sink.valid.eq(1)
    yield port.sink.data.eq(data)
    yield port.sink.len.eq(32)
    yield
    while not (yield port.sink.ready):
        yield
    yield port.sink.valid.eq(0)
    yield request.eq(0)


def _recv(port):
    """Block until the port gets an answer and return its data."""
    yield port.source.ready.eq(1)
    for _ in range(10000):
        if (yield port.source.valid):
            data = yield port.source.data
            yield port.source.ready.eq(0)
            return data
        yield
    raise RuntimeError("answer timeout")


class TestCrossbarOwnerRouting(unittest.TestCase):
    def _run(self, cd, sys_period=10, spi_period=10, delay=8):
        dut               = _CrossbarDUT(cd=cd, delay=delay)
        port_a, request_a = dut.ports[0]
        port_b, request_b = dut.ports[1]
        got_a, got_b      = [], []

        # Both ports use 0xA0 first: an identical in-flight request must not re-home A's answer.
        seq_a = [0xA0, 0xA1, 0xA2]
        seq_b = [0xA0, 0xB1, 0xB2]

        def make_request(port, request, value):
            yield from _send(port, request, value)

        def stimulus():
            for value_a, value_b in zip(seq_a, seq_b):
                # A's transfer is accepted by the PHY and its answer starts the in-flight delay.
                yield from make_request(port_a, request_a, value_a)

                # While A's answer is in flight, B raises its request and becomes the live
                # arbitration candidate without driving a transfer (so the PHY accepts nothing
                # from B and no owner tag is consumed). It stays asserted until A is answered.
                yield request_b.eq(1)

                # A's answer must return to A even though B is now the arbitration candidate.
                got_a.append((yield from _recv(port_a)))
                yield request_b.eq(0)

                # Now the PHY is free: B runs its own ordered transfer and gets its own answer.
                yield from make_request(port_b, request_b, value_b)
                got_b.append((yield from _recv(port_b)))

        generators = {"sys": [stimulus()]}
        clocks     = {"sys": sys_period}
        if cd != "sys":
            generators["spi"] = []
            clocks["spi"]     = spi_period
        run_simulation(dut, generators=generators, clocks=clocks)
        return got_a, got_b, seq_a, seq_b

    def _check(self, cd, sys_period, spi_period):
        got_a, got_b, seq_a, seq_b = self._run(cd, sys_period, spi_period)
        # Every answer reaches the port whose accepted transfer produced it, in order, including
        # the identical 0xA0 value present on both ports.
        self.assertEqual(got_a, seq_a)
        self.assertEqual(got_b, seq_b)

    def test_owner_routing_same_clock(self):
        self._check("sys", sys_period=10, spi_period=10)

    def test_owner_routing_phy_slower(self):
        self._check("spi", sys_period=10, spi_period=37)

    def test_owner_routing_phy_same_speed(self):
        self._check("spi", sys_period=10, spi_period=10)

    def test_owner_routing_phy_faster(self):
        self._check("spi", sys_period=37, spi_period=10)


if __name__ == "__main__":
    unittest.main()
