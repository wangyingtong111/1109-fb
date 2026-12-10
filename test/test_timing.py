#
# This file is part of LiteDRAM.
#
# Copyright (c) 2019 Florent Kermarrec <florent@enjoy-digital.fr>
# SPDX-License-Identifier: BSD-2-Clause

import unittest
import random

from migen import *

from litedram.common import tXXDController, tFAWController


def c2bool(c):
    return {"-": 1, "_": 0}[c]


class DynamicTXXDDUT(Module):
    """tXXDController with a runtime-reconfigurable txxd Signal, driven as in the multiplexer:
    a command is only accepted while ready is high (valid = ready & want)."""
    def __init__(self, txxd_init, width=5, want_init=1):
        self.txxd = Signal(width, reset=txxd_init)
        self.want = Signal(reset=want_init)
        self.submodules.txxdcon = tXXDController(self.txxd)
        self.comb += self.txxdcon.valid.eq(self.txxdcon.ready & self.want)


def run_dynamic(dut, ncycles, txxd_values=None, want_values=None):
    accepted = []

    def generator(dut):
        for cycle in range(ncycles):
            if txxd_values is not None:
                yield dut.txxd.eq(txxd_values(cycle))
            if want_values is not None:
                yield dut.want.eq(want_values(cycle))
            yield
            if (yield dut.txxdcon.valid):
                accepted.append(cycle)

    run_simulation(dut, generator(dut))
    return accepted


def gaps(accepted):
    return [b - a for a, b in zip(accepted, accepted[1:])]


class TestTiming(unittest.TestCase):
    def txxd_controller_test(self, txxd, valids, readys):
        def generator(dut):
            dut.errors = 0
            for valid, ready in zip(valids, readys):
                yield dut.valid.eq(c2bool(valid))
                yield
                if (yield dut.ready) != c2bool(ready):
                    dut.errors += 1

        dut = tXXDController(txxd)
        run_simulation(dut, [generator(dut)])
        self.assertEqual(dut.errors, 0)

    def test_txxd_controller(self):
        txxd = 1
        valids = "__-______"
        readys = "_--------"
        self.txxd_controller_test(txxd, valids, readys)

        txxd = 2
        valids = "__-______"
        readys = "_--_-----"
        self.txxd_controller_test(txxd, valids, readys)

        txxd = 3
        valids = "____-______"
        readys = "___--__----"
        self.txxd_controller_test(txxd, valids, readys)

        txxd = 4
        valids = "____-______"
        readys = "___--___---"
        self.txxd_controller_test(txxd, valids, readys)

    def txxd_controller_random_test(self, txxd, loops):
        def generator(dut, valid_rand):
            prng = random.Random(42)
            for l in range(loops):
                while prng.randrange(100) < valid_rand:
                    yield
                yield dut.valid.eq(1)
                yield
                yield dut.valid.eq(0)

        @passive
        def checker(dut):
            dut.ready_gaps = []
            while True:
                while (yield dut.ready) != 0:
                    yield
                ready_gap = 1
                while (yield dut.ready) != 1:
                    ready_gap += 1
                    yield
                dut.ready_gaps.append(ready_gap)

        dut = tXXDController(txxd)
        run_simulation(dut, [generator(dut, valid_rand=90), checker(dut)])
        self.assertEqual(min(dut.ready_gaps), txxd)

    def test_txxd_controller_random(self):
        for txxd in range(2, 32):
            with self.subTest(txxd=txxd):
                self.txxd_controller_random_test(txxd, 512)


    def tfaw_controller_test(self, txxd, valids, readys):
        def generator(dut):
            dut.errors = 0
            for valid, ready in zip(valids, readys):
                yield dut.valid.eq(c2bool(valid))
                yield
                if (yield dut.ready) != c2bool(ready):
                    dut.errors += 1

        dut = tFAWController(txxd)
        run_simulation(dut, [generator(dut)])
        self.assertEqual(dut.errors, 0)

    def test_tfaw_controller(self):
        # ready is low exactly while 4 ACTIVATEs were issued in the last tfaw-1 cycles.
        tfaw = 8
        valids = "_----___________"
        readys = "-----____-------"
        with self.subTest(tfaw=tfaw, valids=valids, readys=readys):
            self.tfaw_controller_test(tfaw, valids, readys)

        tfaw = 8
        valids = "_-_-_-_-________"
        readys = "--------_-------"
        with self.subTest(tfaw=tfaw, valids=valids, readys=readys):
            self.tfaw_controller_test(tfaw, valids, readys)

        tfaw = 8
        valids = "_-_-___-_-______"
        readys = "----------------"
        with self.subTest(tfaw=tfaw, valids=valids, readys=readys):
            self.tfaw_controller_test(tfaw, valids, readys)

        tfaw = 8
        valids = "_-_-____-_-______"
        readys = "-----------------"
        with self.subTest(tfaw=tfaw, valids=valids, readys=readys):
            self.tfaw_controller_test(tfaw, valids, readys)

    def test_tfaw_controller_exact_spacing(self):
        # With a same-cycle valid/ready handshake (as in the multiplexer) and continuous requests,
        # the 5th ACTIVATE is accepted exactly tfaw cycles after the 1st, never earlier.
        class DUT(Module):
            def __init__(self, tfaw):
                self.submodules.tfawcon = tFAWController(tfaw)
                self.want = Signal()
                self.comb += self.tfawcon.valid.eq(self.tfawcon.ready & self.want)

        for tfaw in [2, 4, 5, 6, 8, 9, 12]:
            with self.subTest(tfaw=tfaw):
                dut = DUT(tfaw)
                accepted = []

                def generator(dut):
                    yield dut.want.eq(1)
                    yield
                    for cycle in range(64):
                        if (yield dut.tfawcon.valid):
                            accepted.append(cycle)
                        yield

                run_simulation(dut, generator(dut))
                for i in range(len(accepted) - 4):
                    self.assertEqual(accepted[i + 4] - accepted[i], max(tfaw, 4))


class TestDynamicTXXDController(unittest.TestCase):
    def test_constant_signal_matches_integer(self):
        # A dynamic txxd held constant gives the exact same cadence as the integer configuration,
        # including the original per-cycle throughput for txxd=1.
        for txxd in [1, 2, 3, 5, 8]:
            with self.subTest(txxd=txxd):
                accepted = run_dynamic(DynamicTXXDDUT(txxd), 80)
                self.assertTrue(accepted)
                self.assertTrue(all(g == txxd for g in gaps(accepted)))

    def test_txxd_zero_is_back_to_back(self):
        # txxd driven to 0 (or 1) means one command per cycle at most and must never wrap.
        for txxd in (0, 1):
            with self.subTest(txxd=txxd):
                accepted = run_dynamic(
                    DynamicTXXDDUT(txxd), 32, txxd_values=lambda c: txxd)
                self.assertEqual(gaps(accepted), [1] * (len(accepted) - 1))

    def test_slowdown_extends_spacing(self):
        # Reconfigure 1 -> 4 at cycle 4: the accept at the reconfiguring edge runs under t=4, all
        # later accepts are spaced by exactly 4.
        accepted = run_dynamic(
            DynamicTXXDDUT(1), 40, txxd_values=lambda c: 4 if c >= 4 else 1)
        for a, b in zip(accepted, accepted[1:]):
            self.assertEqual(b - a, 4 if a >= 4 else 1)

    def test_speedup_first_access_wait(self):
        # Reconfigure 4 -> 1 at cycle 5: the command accepted before the change finishes its t=4
        # wait; the first command under the new setting adds no more than 2 cycles, after which the
        # commands are back-to-back.
        accepted = run_dynamic(
            DynamicTXXDDUT(4), 30, txxd_values=lambda c: 1 if c >= 5 else 4)
        g = gaps(accepted)
        self.assertEqual(g[0], 4)
        self.assertLessEqual(g[1], 2)
        self.assertTrue(all(x == 1 for x in g[1:]))

    def test_accepted_command_keeps_latched_setting(self):
        # A command accepted before a txxd shrink completes with the setting it was accepted with,
        # even though the txxd Signal changes during its wait; only later commands use the new value.
        accepted = run_dynamic(
            DynamicTXXDDUT(5), 30, txxd_values=lambda c: 1 if c >= 5 else 5)
        # First accept is at cycle 4 (t=5 countdown), the shrink is presented at cycle 5: the next
        # accept must still be exactly 5 cycles after the first, then back-to-back.
        self.assertEqual(accepted[1] - accepted[0], 5)
        self.assertTrue(all(g == 1 for g in gaps(accepted)[1:]))

    def test_single_write_is_enough(self):
        # Writing the new value once (held) reconfigures the controller; no second write of the same
        # value is needed to make it effective.
        accepted = run_dynamic(
            DynamicTXXDDUT(1), 40, txxd_values=lambda c: 3 if c >= 2 else 1)
        for a, b in zip(accepted, accepted[1:]):
            self.assertEqual(b - a, 3 if a >= 2 else 1)

    def test_instances_are_independent(self):
        # Two controllers with similar initial settings: reconfiguring/stalling one must not change
        # the cadence or the responses of the other.
        class TwoDUT(Module):
            def __init__(self):
                self.t1 = Signal(5, reset=1)
                self.t2 = Signal(5, reset=3)
                self.want1 = Signal(reset=1)
                self.submodules.a = tXXDController(self.t1)
                self.submodules.b = tXXDController(self.t2)
                self.comb += [
                    self.a.valid.eq(self.a.ready & self.want1),
                    self.b.valid.eq(self.b.ready),
                ]

        dut = TwoDUT()
        a_accepted, b_accepted = [], []

        def generator(dut):
            for cycle in range(24):
                # Pause A's requests for a window; B keeps requesting with its own t=3 setting.
                yield dut.want1.eq(0 if 6 <= cycle <= 12 else 1)
                yield
                if (yield dut.a.valid):
                    a_accepted.append(cycle)
                if (yield dut.b.valid):
                    b_accepted.append(cycle)

        run_simulation(dut, generator(dut))
        self.assertTrue(all(g == 3 for g in gaps(b_accepted)))
        # A resumes with its own t=1 cadence; its gap across the pause is only its own stall.
        self.assertTrue(all(g == 1 for g in gaps(a_accepted) if g < 4))

    def test_integer_and_none_unchanged(self):
        # The static elaboration-time configurations (integer txxd, and None for always-ready) keep
        # their original behavior, including ready out of reset for None.
        none_dut = tXXDController(None)
        self.assertEqual(none_dut.ready.reset.value, 1)

        int_dut = tXXDController(3)
        self.assertEqual(int_dut.ready.reset.value, 0)
        for txxd in [1, 2, 3, 4]:
            with self.subTest(txxd=txxd):
                class StaticDUT(Module):
                    def __init__(self, t):
                        self.submodules.con = tXXDController(t)
                        self.comb += self.con.valid.eq(self.con.ready)
                static_dut = StaticDUT(txxd)
                accepted = []

                def generator(dut):
                    for cycle in range(40):
                        yield
                        if (yield dut.con.valid):
                            accepted.append(cycle)

                run_simulation(static_dut, generator(static_dut))
                self.assertTrue(all(g == txxd for g in gaps(accepted)))
