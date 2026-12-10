#
# This file is part of LiteSPI.
#
# Copyright (c) 2026 Florent Kermarrec <florent@enjoy-digital.fr>
# SPDX-License-Identifier: BSD-2-Clause

import unittest

from migen import *

from litespi.cscontrol import LiteSPICSControl


class _LiteSPICSControlDUT(Module):
    def __init__(self, cs_delay=4):
        self.pads = pads = Record([
            ("cs_n", 2),
        ])
        self.cs = cs = Signal(2)

        self.submodules.cs_control = LiteSPICSControl(
            pads        = pads,
            cs          = cs,
            cs_delay    = cs_delay,
            with_sdr_cs = False,
        )


class TestLiteSPICSControl(unittest.TestCase):
    def test_first_selection_stays_asserted(self):
        for cs, cs_n in [(0b01, 0b10), (0b10, 0b01)]:
            with self.subTest(cs=cs):
                dut = _LiteSPICSControlDUT()

                def generator():
                    yield dut.cs.eq(cs)
                    for _ in range(8):
                        yield
                        self.assertEqual((yield dut.pads.cs_n), cs_n)

                run_simulation(dut, generator())

    def test_different_selection_stays_asserted(self):
        for first_cs, second_cs, second_cs_n in [
            (0b01, 0b10, 0b01),
            (0b10, 0b01, 0b10),
        ]:
            with self.subTest(first_cs=first_cs, second_cs=second_cs):
                dut = _LiteSPICSControlDUT()

                def generator():
                    # Complete a transfer and start the inter-transfer delay.
                    yield dut.cs.eq(first_cs)
                    for _ in range(8):
                        yield
                    yield dut.cs.eq(0)
                    yield

                    # A different chip can be selected immediately and must remain selected.
                    yield dut.cs.eq(second_cs)
                    for _ in range(8):
                        yield
                        self.assertEqual((yield dut.pads.cs_n), second_cs_n)

                run_simulation(dut, generator())

    def test_same_selection_observes_delay(self):
        dut = _LiteSPICSControlDUT()

        def generator():
            yield dut.cs.eq(0b01)
            for _ in range(8):
                yield
            yield dut.cs.eq(0)
            yield

            yield dut.cs.eq(0b01)
            yield
            self.assertEqual((yield dut.pads.cs_n), 0b11)

            for _ in range(8):
                yield
            self.assertEqual((yield dut.pads.cs_n), 0b10)

        run_simulation(dut, generator())

    def test_each_device_keeps_its_own_cooldown(self):
        # The two devices have independent timers: re-selecting device 0 waits, but a request to
        # device 1 issued in the middle of that wait is accepted immediately and does not inherit
        # device 0's remaining cooldown.
        dut = _LiteSPICSControlDUT(cs_delay=4)

        def generator():
            # Complete a transfer on device 0.
            yield dut.cs.eq(0b01)
            for _ in range(6):
                yield
            yield dut.cs.eq(0)
            yield

            # Re-request device 0 too early: still deselected.
            yield dut.cs.eq(0b01)
            yield
            self.assertEqual((yield dut.pads.cs_n), 0b11)

            # Switch to device 1 while device 0 is cooling down: accepted at once.
            yield dut.cs.eq(0b10)
            yield
            self.assertEqual((yield dut.pads.cs_n), 0b01)
            for _ in range(6):
                yield
                self.assertEqual((yield dut.pads.cs_n), 0b01)

        run_simulation(dut, generator())

    def test_cooldown_high_time_is_within_limit_plus_one(self):
        cs_delay = 4
        dut = _LiteSPICSControlDUT(cs_delay=cs_delay)
        high_cycles = []

        def generator():
            yield dut.cs.eq(0b01)
            for _ in range(6):
                yield
            yield dut.cs.eq(0)
            yield  # one release cycle

            # Re-request immediately and stay requesting; count the deselected (cs_n high) time.
            yield dut.cs.eq(0b01)
            high = 0
            for _ in range(cs_delay + 3):
                yield
                if (yield dut.pads.cs_n) == 0b11:
                    high += 1
            high_cycles.append(high)
            # The extra wait never exceeds the declared limit plus one system cycle, and the
            # minimum cooldown is always honored.
            self.assertGreaterEqual(high, cs_delay)
            self.assertLessEqual(high, cs_delay + 1)

        run_simulation(dut, generator())

    def test_continuous_same_device_request_is_not_interrupted(self):
        # An already-legal, continuously held selection keeps the original timing: the physical
        # chip-select stays asserted for the whole transfer without any extra de-assertion.
        dut = _LiteSPICSControlDUT(cs_delay=4)

        def generator():
            yield dut.cs.eq(0b01)
            for _ in range(12):
                yield
                self.assertEqual((yield dut.pads.cs_n), 0b10)

        run_simulation(dut, generator())

    def test_physical_chip_selects_never_overlap(self):
        dut = _LiteSPICSControlDUT(cs_delay=4)

        def generator():
            sequence = [0b01, 0b10, 0b11, 0b00, 0b10, 0b01, 0b00, 0b01]
            for value in sequence:
                yield dut.cs.eq(value)
                yield
                cs_n = yield dut.pads.cs_n
                # Active-low, one-hot: at most one physical chip-select may be low at any time.
                self.assertIn(cs_n, (0b11, 0b10, 0b01))

        run_simulation(dut, generator())

    def test_withdrawn_unaccepted_request_leaves_no_selection(self):
        dut = _LiteSPICSControlDUT(cs_delay=4)

        def generator():
            # Complete a device 0 transfer.
            yield dut.cs.eq(0b01)
            for _ in range(6):
                yield
            yield dut.cs.eq(0)
            yield

            # Re-request device 0 during its cooldown, then withdraw before it is accepted.
            yield dut.cs.eq(0b01)
            yield
            self.assertEqual((yield dut.pads.cs_n), 0b11)
            yield dut.cs.eq(0)
            for _ in range(8):
                yield
                self.assertEqual((yield dut.pads.cs_n), 0b11)

        run_simulation(dut, generator())
