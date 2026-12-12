#
# This file is part of LiteSPI.
#
# Copyright (c) 2026 Florent Kermarrec <florent@enjoy-digital.fr>
# SPDX-License-Identifier: BSD-2-Clause

import unittest

from migen import *
from migen.fhdl.specials import Instance
from migen.sim import run_simulation

from litespi.clkgen import LiteSPIClkGen
from litespi.phy.generic_sdr import (
    LiteSPISDRPHYCore,
    SPI_REQUEST_ACTIVE,
    SPI_REQUEST_DONE,
    SPI_REQUEST_IDLE,
    SPI_REQUEST_PENDING,
)
from litespi.phy.lattice import LiteSPIECP5USRMCLK


class _SPIPads:
    def __init__(self):
        self.cs_n = Signal(reset=1)
        self.mosi = Signal()
        self.miso = Signal()


class _ClockPads:
    def __init__(self):
        self.clk = Signal()


class _LiteSPISDRPHYDUT(Module):
    def __init__(self, device="xc7a35t", cs_delay=10):
        self.clock_domains.cd_sys = ClockDomain()
        self.pads = _SPIPads()
        self.submodules.phy = LiteSPISDRPHYCore(
            pads            = self.pads,
            flash           = None,
            device          = device,
            clock_domain    = "sys",
            default_divisor = 8,
            cs_delay        = cs_delay,
        )


class _IgnoreInstance:
    @staticmethod
    def lower(instance):
        return Module()


class TestLiteSPISDRPHY(unittest.TestCase):
    def test_startup_cycles_validation(self):
        for startup_cycles in [-1, 0.5]:
            with self.subTest(startup_cycles=startup_cycles):
                with self.assertRaisesRegex(ValueError, "non-negative integer"):
                    LiteSPIClkGen(
                        pads           = _ClockPads(),
                        device         = None,
                        startup_cycles = startup_cycles,
                    )

    def test_startup_status_covers_ready_handoff(self):
        dut = Module()
        dut.submodules.clkgen = LiteSPIClkGen(
            pads           = _ClockPads(),
            device         = "xc7a35t",
            startup_cycles = 3,
        )

        transitions = []

        def generator():
            previous = None
            for _ in range(80):
                startup = yield dut.clkgen.startup
                ready   = yield dut.clkgen.ready
                self.assertFalse(startup and ready)
                current = (startup, ready)
                if current != previous:
                    transitions.append(current)
                    previous = current
                yield

        run_simulation(
            dut,
            generator(),
            special_overrides = {Instance : _IgnoreInstance},
        )
        self.assertEqual(transitions, [(1, 0), (0, 1)])

    def test_startup_ready_without_backend(self):
        for device in ["xc7a35t", "LFE5U-45F"]:
            with self.subTest(device=device):
                dut = Module()
                dut.submodules.clkgen = LiteSPIClkGen(
                    pads   = _ClockPads(),
                    device = device,
                )

                def generator():
                    self.assertEqual((yield dut.clkgen.ready), 1)
                    yield
                    self.assertEqual((yield dut.clkgen.ready), 1)

                run_simulation(
                    dut,
                    generator(),
                    special_overrides = {Instance : _IgnoreInstance},
                )

    def test_clock_period_up_to_max_divisor(self):
        for div in [2, 8, 1022, 1023]:
            with self.subTest(div=div):
                dut = Module()
                dut.submodules.clkgen = clkgen = LiteSPIClkGen(
                    pads      = _ClockPads(),
                    device    = None,
                    div_width = 10,
                )
                posedges = []

                def generator():
                    yield clkgen.div.eq(div)
                    yield clkgen.en.eq(1)
                    for cycle in range(4*1024):
                        if (yield clkgen.posedge):
                            posedges.append(cycle)
                        yield

                run_simulation(dut, generator())
                periods = {b - a for a, b in zip(posedges, posedges[1:])}
                self.assertEqual(periods, {2*((div + 1)//2)})

    def test_ecp5_clock_backend_selection(self):
        dut = Module()
        dut.submodules.phy = LiteSPISDRPHYCore(
            pads         = _SPIPads(),
            flash        = None,
            device       = "LFE5U-45F",
            clock_domain = "sys",
            cs_delay     = 0,
        )
        fragment = dut.get_fragment()

        self.assertIsInstance(dut.phy.clk_io, LiteSPIECP5USRMCLK)
        instances = [
            special for special in fragment.specials
            if isinstance(special, Instance) and special.of == "USRMCLK"
        ]
        self.assertEqual(len(instances), 1)

        ports = {
            item.name: item.expr
            for item in instances[0].items
            if hasattr(item, "expr")
        }
        self.assertIs(ports["USRMCLKI"], dut.phy.clk_io.clk)

    @staticmethod
    def _run_first_transfer(idle_cycles):
        dut       = _LiteSPISDRPHYDUT()
        completed = []

        def generator():
            yield dut.phy.clk_divisor.storage.eq(8)
            yield dut.phy.source.ready.eq(1)
            for _ in range(idle_cycles):
                yield

            yield dut.phy.cs.eq(1)
            yield dut.phy.sink.data.eq(0x9f)
            yield dut.phy.sink.len.eq(8)
            yield dut.phy.sink.width.eq(1)
            yield dut.phy.sink.mask.eq(1)
            yield dut.phy.sink.valid.eq(1)

            accepted = False
            for cycle in range(200):
                if (yield dut.phy.sink.ready):
                    accepted = True
                    yield dut.phy.sink.valid.eq(0)

                if (yield dut.phy.source.valid):
                    completed.append((accepted, cycle))
                    break
                yield

        run_simulation(
            dut,
            generator(),
            special_overrides = {Instance : _IgnoreInstance},
        )
        return completed

    def test_first_transfer_waits_for_startup(self):
        # Sweep the first request across startup and an entire SCK period. This includes the
        # boundary where transfer start previously coincided with the last STARTUPE2 edge.
        for idle_cycles in range(64):
            with self.subTest(idle_cycles=idle_cycles):
                completed = self._run_first_transfer(idle_cycles)
                self.assertTrue(completed)
                self.assertTrue(completed[0][0])

    def test_cs_stays_inactive_during_startup(self):
        dut          = _LiteSPISDRPHYDUT()
        accepted     = []
        cs_errors    = []
        ready_errors = []

        def generator():
            yield dut.phy.clk_divisor.storage.eq(8)
            yield dut.phy.cs.eq(1)
            yield dut.phy.sink.data.eq(0x9f)
            yield dut.phy.sink.len.eq(8)
            yield dut.phy.sink.width.eq(1)
            yield dut.phy.sink.mask.eq(1)
            yield dut.phy.sink.valid.eq(1)

            for cycle in range(64):
                startup_ready = yield dut.phy.clkgen.ready
                if not startup_ready and not (yield dut.pads.cs_n):
                    cs_errors.append(cycle)
                if (yield dut.phy.sink.ready):
                    accepted.append(cycle)
                    if not startup_ready:
                        ready_errors.append(cycle)
                    break
                yield

        run_simulation(
            dut,
            generator(),
            special_overrides = {Instance : _IgnoreInstance},
        )
        self.assertTrue(accepted)
        self.assertEqual(cs_errors, [])
        self.assertEqual(ready_errors, [])

    def test_first_request_latency_is_independent_of_status_tracking(self):
        expected = {0: 80, 3: 77, 24: 66, 63: 66}
        for idle_cycles, expected_cycles in expected.items():
            with self.subTest(idle_cycles=idle_cycles):
                completed = self._run_first_transfer(idle_cycles)
                self.assertEqual(completed, [(True, expected_cycles)])

    def test_first_request_status_is_independent_of_physical_start(self):
        dut      = _LiteSPISDRPHYDUT(cs_delay=40)
        observed = {}

        def generator():
            yield dut.phy.clk_divisor.storage.eq(8)
            yield dut.phy.source.ready.eq(1)
            yield dut.phy.cs.eq(1)
            yield dut.phy.sink.data.eq(0x9f)
            yield dut.phy.sink.len.eq(8)
            yield dut.phy.sink.width.eq(1)
            yield dut.phy.sink.mask.eq(1)
            yield dut.phy.sink.valid.eq(1)

            for cycle in range(200):
                startup = yield dut.phy.clkgen.startup
                ready   = yield dut.phy.startup_ready
                pending = yield dut.phy.request_pending
                status  = yield dut.phy.request_status

                if cycle == 0:
                    self.assertEqual(status, SPI_REQUEST_IDLE)
                if pending:
                    observed.setdefault("pending", cycle)
                    if not ready:
                        self.assertEqual(status, SPI_REQUEST_PENDING)
                        self.assertEqual((yield dut.pads.cs_n), 1)
                if ready and pending:
                    observed.setdefault("ready_with_pending", cycle)
                if (yield dut.phy.sink.ready):
                    observed["accepted"] = cycle
                    observed["start"]    = (yield dut.phy.clkgen.start)
                    self.assertTrue(ready)
                    self.assertTrue(pending)
                    self.assertEqual(status, SPI_REQUEST_ACTIVE)
                    yield dut.phy.sink.valid.eq(0)
                if ("accepted" in observed) and not pending and not (yield dut.phy.source.valid):
                    self.assertEqual(status, SPI_REQUEST_ACTIVE)
                if (yield dut.phy.source.valid):
                    observed["done"] = cycle
                    self.assertEqual(status, SPI_REQUEST_DONE)
                    break
                yield

        run_simulation(
            dut,
            generator(),
            special_overrides = {Instance : _IgnoreInstance},
        )
        self.assertLess(observed["pending"], observed["ready_with_pending"])
        self.assertEqual(observed["start"], 1)
        self.assertGreater(observed["accepted"], observed["ready_with_pending"])
        self.assertGreater(observed["done"], observed["accepted"])

    def test_warm_reset_cancels_request_already_high_during_reset(self):
        dut      = _LiteSPISDRPHYDUT(cs_delay=0)
        observed = {"starts": []}

        def generator():
            yield dut.phy.clk_divisor.storage.eq(8)
            yield dut.phy.source.ready.eq(1)
            yield dut.phy.cs.eq(1)
            yield dut.phy.sink.data.eq(0xa5)
            yield dut.phy.sink.len.eq(8)
            yield dut.phy.sink.width.eq(1)
            yield dut.phy.sink.mask.eq(1)
            yield dut.phy.sink.valid.eq(1)

            while not (yield dut.phy.request_pending):
                yield

            # Keep valid high across reset: this request belongs to the canceled round and must
            # not start after the new startup completes.
            yield dut.cd_sys.rst.eq(1)
            yield
            yield
            yield dut.cd_sys.rst.eq(0)
            for _ in range(48):
                if (yield dut.phy.clkgen.start):
                    observed["starts"].append("stale")
                yield

            # A fresh valid edge after withdrawal is a new request.
            yield dut.phy.sink.valid.eq(0)
            yield
            yield
            yield dut.phy.sink.data.eq(0x03)
            yield dut.phy.sink.valid.eq(1)
            for _ in range(160):
                if (yield dut.phy.clkgen.start) and not observed["starts"]:
                    observed["starts"].append("fresh")
                if (yield dut.phy.source.valid):
                    observed["done"] = True
                    break
                yield

        run_simulation(
            dut,
            generator(),
            special_overrides = {Instance : _IgnoreInstance},
        )
        self.assertEqual(observed["starts"], ["fresh"])
        self.assertTrue(observed.get("done"))

    def test_no_startup_device_never_enters_pending_state(self):
        dut      = _LiteSPISDRPHYDUT(device="LFE5U-45F", cs_delay=0)
        observed = {"pending": 0, "ready": []}

        def generator():
            yield dut.phy.clk_divisor.storage.eq(8)
            yield dut.phy.source.ready.eq(1)
            yield dut.phy.cs.eq(1)
            yield dut.phy.sink.data.eq(0x9f)
            yield dut.phy.sink.len.eq(8)
            yield dut.phy.sink.width.eq(1)
            yield dut.phy.sink.mask.eq(1)
            yield dut.phy.sink.valid.eq(1)

            for _ in range(100):
                observed["pending"] += bool((yield dut.phy.request_pending))
                observed["ready"].append((yield dut.phy.startup_ready))
                if (yield dut.phy.source.valid):
                    break
                yield

        run_simulation(
            dut,
            generator(),
            special_overrides = {Instance : _IgnoreInstance},
        )
        self.assertEqual(observed["pending"], 0)
        self.assertEqual(set(observed["ready"]), {1})

    def test_two_devices_keep_stable_beat_after_short_clock_stop(self):
        for device in ("xc7a35t", "LFE5U-45F"):
            with self.subTest(device=device):
                dut       = _LiteSPISDRPHYDUT(device=device, cs_delay=0)
                results   = []
                quiet_edges = []

                def generator():
                    yield dut.phy.clk_divisor.storage.eq(8)
                    yield dut.phy.source.ready.eq(1)

                    for request_index, data in enumerate((0x9F, 0x03)):
                        while not (yield dut.phy.startup_ready):
                            yield
                        for _ in range(8):
                            yield

                        yield dut.phy.cs.eq(1)
                        yield dut.phy.sink.data.eq(data)
                        yield dut.phy.sink.len.eq(8)
                        yield dut.phy.sink.width.eq(1)
                        yield dut.phy.sink.mask.eq(1)
                        yield dut.phy.sink.clk_div.eq(8)
                        yield dut.phy.sink.valid.eq(1)

                        cycles           = 0
                        accepted         = False
                        cs_seen_low      = False
                        pending_samples  = 0
                        while True:
                            if (yield dut.phy.sink.ready):
                                accepted = True
                                yield dut.phy.sink.valid.eq(0)
                            if (yield dut.pads.cs_n) == 0:
                                cs_seen_low = True
                            if (yield dut.phy.request_pending):
                                pending_samples += 1
                            if (yield dut.phy.source.valid):
                                results.append({
                                    "request": request_index,
                                    "cycles": cycles,
                                    "accepted": accepted,
                                    "cs_low": cs_seen_low,
                                    "pending": pending_samples,
                                })
                                break
                            yield
                            cycles += 1

                        yield dut.phy.cs.eq(0)
                        for _ in range(20):
                            if (yield dut.pads.cs_n) == 1:
                                break
                            yield

                        # The short idle/stop interval must leave the registered clock at its
                        # mode-0 idle level and must not create another startup sequence.
                        for _ in range(12):
                            quiet_edges.append(bool((yield dut.phy.clkgen.posedge)))
                            self.assertEqual((yield dut.phy.clk_io.clk), 0)
                            yield

                run_simulation(
                    dut,
                    generator(),
                    special_overrides = {Instance : _IgnoreInstance},
                )
                self.assertEqual([result["request"] for result in results], [0, 1])
                self.assertTrue(all(result["accepted"] and result["cs_low"] for result in results))
                self.assertEqual([result["cycles"] for result in results], [66, 66])
                self.assertEqual(sum(result["pending"] for result in results), 0)
                self.assertEqual(quiet_edges, [False] * (12 * len(results)))
