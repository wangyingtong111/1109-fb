#
# This file is part of LiteSPI.
#
# Copyright (c) 2026 Florent Kermarrec <florent@enjoy-digital.fr>
# SPDX-License-Identifier: BSD-2-Clause

import unittest

from migen import *
from migen.sim import run_simulation

from litespi.phy.generic import LiteSPIPHY
from litespi.phy.generic_sdr import LiteSPISDRPHYCore


class _Pads:
    def __init__(self):
        self.cs_n = Signal(reset=1)
        self.clk  = Signal()
        self.mosi = Signal()
        self.miso = Signal()


class _IOBackend(Module):
    """Clockless x1 I/O backend: exposes the DQ signals so the testbench can observe the
    outgoing bits and drive MISO (the simulation does not model the pad output registers)."""
    def __init__(self, pads):
        self.pads           = pads
        self.data_width     = 1
        self.startup_cycles = 0
        self.dq_o           = Signal()
        self.dq_i           = Signal(2)
        self.dq_oe          = Signal()
        self.comb += [
            pads.mosi.eq(self.dq_o & self.dq_oe),
            self.dq_i[1].eq(pads.miso),
        ]


class _StartupPHYDUT(Module):
    """SDR PHY with a device startup phase (idle SCK edges, CS inactive) and clock-stop mode."""
    def __init__(self, startup_cycles=4, default_divisor=2, cs_delay=2):
        self.pads = pads = _Pads()
        io = _IOBackend(pads)
        self.submodules.phy = LiteSPISDRPHYCore(
            pads            = pads,
            flash           = None,
            device          = None,
            clock_domain    = "sys",
            default_divisor = default_divisor,
            startup_cycles  = startup_cycles,
            cs_delay        = cs_delay,
            io              = io,
            with_sdr_cs     = False,
        )
        self.clock_domains.cd_sys = ClockDomain("sys")


def _edge_cycles(trace):
    """Cycles with an SCK rising edge (one clkgen posedge pulse per edge)."""
    return [i for i, cycle in enumerate(trace) if cycle["edge"]]


def _idle_edges(trace):
    """SCK rising edges before the first CS assertion of the trace (CS stays inactive)."""
    edges = []
    for i, cycle in enumerate(trace):
        if cycle["cs_n"] == 0:
            break
        if cycle["edge"]:
            edges.append(i)
    return edges


def _first_cs_assertion(trace):
    """First cycle with CS active, or None."""
    for i, cycle in enumerate(trace):
        if cycle["cs_n"] == 0:
            return i
    return None


class _Harness:
    """Records the pads and stream signals of every cycle while a controller drives the PHY."""
    def __init__(self, dut, max_cycles=4096):
        self.dut        = dut
        self.max_cycles = max_cycles
        self.done       = False
        self.trace      = []

    def monitor(self):
        dut = self.dut
        for _ in range(self.max_cycles):
            if self.done:
                break
            self.trace.append({
                "edge"    : (yield dut.phy.clkgen.posedge),
                "cs_n"    : (yield dut.pads.cs_n),
                "mosi"    : (yield dut.pads.mosi),
                "rst"     : (yield dut.cd_sys.rst),
                "sleep"   : (yield dut.phy.sleep.storage),
                "ready"   : (yield dut.phy.sink.ready),
                "valid"   : (yield dut.phy.source.valid),
                "data"    : (yield dut.phy.source.data),
                "startup" : (yield dut.phy.clkgen.ready),
                "aborted" : (yield dut.phy.aborted.status),
            })
            yield

    def run(self, controller):
        run_simulation(self.dut, [self.monitor(), controller()])
        if not self.done:
            raise AssertionError("controller did not complete within max_cycles")


def _request(dut, data, length=8):
    """Drive one request on the sink until the PHY accepts it."""
    yield dut.phy.sink.data.eq(data)
    yield dut.phy.sink.len.eq(length)
    yield dut.phy.sink.width.eq(1)
    yield dut.phy.sink.mask.eq(1)
    yield dut.phy.sink.valid.eq(1)
    yield
    while not (yield dut.phy.sink.ready):
        yield
    yield dut.phy.sink.valid.eq(0)
    yield


def _transfer(dut, data, length=8):
    """One full transfer: request, then wait for the source completion."""
    yield from _request(dut, data, length)
    while not (yield dut.phy.source.valid):
        yield
    yield


class TestLiteSPIPHYStartup(unittest.TestCase):
    def test_startup_cycles_validation(self):
        for startup_cycles in [-1, 0.5]:
            with self.subTest(startup_cycles=startup_cycles):
                with self.assertRaisesRegex(ValueError, "non-negative integer"):
                    LiteSPISDRPHYCore(_Pads(), None, None, "sys", startup_cycles=startup_cycles)

    def test_startup_cycles_rejected_for_ddr(self):
        with self.assertRaises(NotImplementedError):
            LiteSPIPHY(_Pads(), None, device=None, rate="1:2", startup_cycles=4)

    def test_first_request_waits_for_startup(self):
        # Power-up: the first request is already waiting, the startup edges come first.
        for startup_cycles in [3, 8]:
            with self.subTest(startup_cycles=startup_cycles):
                dut     = _StartupPHYDUT(startup_cycles=startup_cycles)
                harness = _Harness(dut)

                def controller():
                    yield dut.pads.miso.eq(1)
                    yield dut.phy.cs.eq(1)
                    yield dut.phy.source.ready.eq(1)
                    yield from _transfer(dut, 0x9f)
                    harness.done = True

                harness.run(controller)
                trace = harness.trace

                # Exactly startup_cycles idle edges, CS inactive during the whole idle phase.
                edges = _idle_edges(trace)
                self.assertEqual(len(edges), startup_cycles)
                # No request acceptance and no completion before the last idle edge.
                for cycle in trace[:edges[-1] + 1]:
                    self.assertEqual(cycle["ready"], 0)
                    self.assertEqual(cycle["valid"], 0)
                # The waiting transfer then completes, with the bits sampled from MISO.
                valids = [c for c in trace if c["valid"]]
                self.assertEqual(len(valids), 1)
                self.assertEqual(valids[0]["data"], 0xff)

    def test_first_request_arrival_sweep(self):
        # The first request arrives before the startup completes, exactly on its last edge
        # or after it: the startup phase is always the same.
        startup_cycles = 4
        for delay in range(0, 3*startup_cycles + 6):
            with self.subTest(delay=delay):
                dut     = _StartupPHYDUT(startup_cycles=startup_cycles)
                harness = _Harness(dut)

                def controller():
                    yield dut.phy.cs.eq(1)
                    yield dut.phy.source.ready.eq(1)
                    for _ in range(delay):
                        yield
                    yield from _transfer(dut, 0x9f)
                    harness.done = True

                harness.run(controller)
                trace = harness.trace
                self.assertEqual(len(_idle_edges(trace)), startup_cycles)
                self.assertEqual(len([c for c in trace if c["valid"]]), 1)

    def test_command_byte_after_cs(self):
        # The command bits are clocked out from the first SCK edge after CS asserts.
        startup_cycles = 4
        dut     = _StartupPHYDUT(startup_cycles=startup_cycles)
        harness = _Harness(dut)

        def controller():
            yield dut.phy.cs.eq(1)
            yield dut.phy.source.ready.eq(1)
            yield from _transfer(dut, 0x9f)
            harness.done = True

        harness.run(controller)
        trace = harness.trace

        cs           = _first_cs_assertion(trace)
        edges        = _edge_cycles(trace)
        edges_before = [i for i in edges if i < cs]
        edges_after  = [i for i in edges if i > cs]
        # The startup edges all happen before CS, the 8 command bit edges after it.
        self.assertEqual(len(edges_before), startup_cycles)
        self.assertEqual(len(edges_after), 8)
        # The edges after CS sample the byte, MSB first.
        byte = 0
        for i in edges_after:
            byte = (byte << 1) | trace[i]["mosi"]
        self.assertEqual(byte, 0x9f)

    def test_sleep_aborts_transfer(self):
        # A transfer in flight when the clock stops is aborted: it is not reported as
        # completed and the first request after the resume sees a clear aborted status.
        startup_cycles = 4
        dut     = _StartupPHYDUT(startup_cycles=startup_cycles)
        harness = _Harness(dut)

        def controller():
            yield dut.phy.cs.eq(1)
            yield dut.phy.source.ready.eq(1)
            # One normal transfer: the startup phase is over.
            yield from _transfer(dut, 0x9f)
            # A long transfer, aborted by the clock stop.
            yield from _request(dut, 0xa5, length=32)
            for _ in range(8):
                yield
            yield dut.phy.sleep.storage.eq(1)
            for _ in range(24):
                yield
            yield dut.phy.sleep.storage.eq(0)
            while not (yield dut.phy.clkgen.ready):
                yield
            for _ in range(4):
                yield
            # First request after the resume.
            yield from _transfer(dut, 0x3c)
            harness.done = True

        harness.run(controller)
        trace = harness.trace

        sleep_start = next(i for i, c in enumerate(trace) if c["sleep"])
        sleep_end   = next(i for i, c in enumerate(trace) if i > sleep_start and not c["sleep"])
        # While the clock is stopped: CS inactive, no SCK edge, no request status at all.
        for cycle in trace[sleep_start + 3:sleep_end]:
            self.assertEqual(cycle["cs_n"], 1)
            self.assertEqual(cycle["ready"], 0)
            self.assertEqual(cycle["valid"], 0)
        self.assertEqual([i for i in _edge_cycles(trace) if sleep_start + 3 <= i < sleep_end], [])
        # The abort is reported and stays visible until the next request is accepted.
        self.assertEqual(trace[sleep_end]["aborted"], 1)
        # The aborted transfer never reported a completion: exactly two source beats, one
        # for the transfer before the sleep and one for the request after the wake.
        self.assertEqual(len([c for c in trace if c["valid"]]), 2)
        # The wake replays the startup edges with CS inactive.
        self.assertEqual(len(_idle_edges(trace[sleep_end:])), startup_cycles)
        # The post-resume request cleared the aborted status once accepted.
        self.assertEqual(trace[-1]["aborted"], 0)

    def test_reset_during_resume(self):
        # A reset interrupting the resume must not report the waiting request as accepted
        # or completed; the startup phase then runs again from scratch.
        startup_cycles = 6
        dut     = _StartupPHYDUT(startup_cycles=startup_cycles)
        harness = _Harness(dut)

        def controller():
            yield dut.phy.cs.eq(1)
            yield dut.phy.source.ready.eq(1)
            yield from _transfer(dut, 0x9f)
            yield dut.phy.sleep.storage.eq(1)
            for _ in range(10):
                yield
            yield dut.phy.sleep.storage.eq(0)
            for _ in range(3):
                yield
            # A request is already waiting when the reset interrupts the resume.
            yield dut.phy.sink.data.eq(0x9f)
            yield dut.phy.sink.len.eq(8)
            yield dut.phy.sink.width.eq(1)
            yield dut.phy.sink.mask.eq(1)
            yield dut.phy.sink.valid.eq(1)
            yield
            yield dut.cd_sys.rst.eq(1)
            for _ in range(6):
                yield
            yield dut.cd_sys.rst.eq(0)
            while not (yield dut.phy.sink.ready):
                yield
            yield dut.phy.sink.valid.eq(0)
            yield
            while not (yield dut.phy.source.valid):
                yield
            yield
            harness.done = True

        harness.run(controller)
        trace = harness.trace

        rst_start = next(i for i, c in enumerate(trace) if c["rst"])
        rst_end   = next(i for i, c in enumerate(trace) if i > rst_start and not c["rst"])
        # During the reset: no acceptance, no completion.
        for cycle in trace[rst_start:rst_end]:
            self.assertEqual(cycle["ready"], 0)
            self.assertEqual(cycle["valid"], 0)
        # The startup phase replays after the reset, CS inactive, before the completion.
        self.assertEqual(len(_idle_edges(trace[rst_end:])), startup_cycles)
        self.assertEqual(len([c for c in trace[rst_end:] if c["valid"]]), 1)

    def test_repeated_sleep_wake_no_extra_startup(self):
        # Each wake replays the startup phase once; consecutive normal reads after the
        # last wake do not consume the startup delay again.
        startup_cycles = 4
        dut     = _StartupPHYDUT(startup_cycles=startup_cycles)
        harness = _Harness(dut)

        def controller():
            yield dut.phy.cs.eq(1)
            yield dut.phy.source.ready.eq(1)
            for data in [0x11, 0x22, 0x33]:
                yield from _transfer(dut, data)
                yield dut.phy.sleep.storage.eq(1)
                for _ in range(8):
                    yield
                yield dut.phy.sleep.storage.eq(0)
                while not (yield dut.phy.clkgen.ready):
                    yield
                for _ in range(2):
                    yield
            # Consecutive normal reads after the last wake.
            for data in [0x44, 0x55, 0x66]:
                yield from _transfer(dut, data)
            harness.done = True

        harness.run(controller)
        trace = harness.trace

        # Every wake replays exactly startup_cycles idle edges with CS inactive.
        wakes = [i for i in range(1, len(trace)) if trace[i - 1]["sleep"] and not trace[i]["sleep"]]
        self.assertEqual(len(wakes), 3)
        for wake in wakes:
            self.assertEqual(len(_idle_edges(trace[wake:])), startup_cycles)
        # No transfer was in flight during the sleeps: no abort is reported.
        self.assertEqual([c["aborted"] for c in trace], [0]*len(trace))
        # After the last startup phase, ready never drops again: the consecutive reads do
        # not consume the startup delay another time.
        last_startup_low = max(i for i, c in enumerate(trace) if not c["startup"])
        valids           = [i for i, c in enumerate(trace) if c["valid"]]
        self.assertEqual(len(valids), 6)
        self.assertLess(last_startup_low, valids[3])

    def test_no_startup_cycles(self):
        # A device that needs no startup phase is not delayed by one, even across a
        # clock-stop/wake cycle.
        dut     = _StartupPHYDUT(startup_cycles=0)
        harness = _Harness(dut)

        def controller():
            yield dut.phy.cs.eq(1)
            yield dut.phy.source.ready.eq(1)
            yield from _transfer(dut, 0x9f)
            yield dut.phy.sleep.storage.eq(1)
            for _ in range(8):
                yield
            yield dut.phy.sleep.storage.eq(0)
            for _ in range(4):
                yield
            yield from _transfer(dut, 0x3c)
            harness.done = True

        harness.run(controller)
        trace = harness.trace
        # Ready from the first cycle on and no idle edge ever.
        self.assertEqual([c["startup"] for c in trace], [1]*len(trace))
        self.assertEqual(_idle_edges(trace), [])
        self.assertEqual(len([c for c in trace if c["valid"]]), 2)
