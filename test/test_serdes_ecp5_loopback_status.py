#
# This file is part of LiteICLink.
#
# Copyright (c) 2026 Florent Kermarrec <florent@enjoy-digital.fr>
# SPDX-License-Identifier: BSD-2-Clause

import unittest

from migen import *

from litex.gen import *
from litex.soc.interconnect.csr import CSRStatus

from liteiclink.serdes.serdes_ecp5 import SerDesECP5, SerDesECP5LoopbackStatus

# Loopback Status ----------------------------------------------------------------------------------

class StatusDUT(Module):
    def __init__(self):
        self.loopback = Signal(3)
        self.rx_los   = Signal()
        self.ready    = Signal()
        self.submodules.dut = SerDesECP5LoopbackStatus(self.loopback, self.rx_los, self.ready)


class TestSerDesECP5LoopbackStatus(unittest.TestCase):
    def sim(self, generator):
        dut = StatusDUT()
        run_simulation(dut, generator(dut), clocks={"sys": 10})

    def test_local_scope_only_near_end(self):
        # Only the Near-End serial modes (0b001/0b010) are local self-tests: Far-End modes keep the
        # RX watching the link partner and normal operation (0b000) is not a loopback.
        results = {}
        def generator(dut):
            for mode in [0b000, 0b001, 0b010, 0b100, 0b110]:
                yield dut.loopback.eq(mode)
                yield
                yield
                results[mode] = (yield dut.dut.local_loopback)
        self.sim(generator)
        self.assertEqual(results, {0b000: 0, 0b001: 1, 0b010: 1, 0b100: 0, 0b110: 0})

    def test_remote_signal_is_the_real_pins(self):
        # The remote signal is the physical RX loss of signal, independent of the loopback mode:
        # the pins never change while the local loopback is active.
        results = {}
        def generator(dut):
            for los in [1, 0, 1]:
                yield dut.rx_los.eq(los)
                yield dut.loopback.eq(0b010)  # Local loopback active the whole time.
                for _ in range(4):
                    yield
                results[los] = (yield dut.dut.remote_signal)
        self.sim(generator)
        # remote_signal = not los, resynchronized (two registers).
        self.assertEqual(results, {1: 0, 0: 1, 1: 0})

    def test_self_test_pass_distinguishes_from_remote(self):
        # A ready observed in the local loopback latches the self-test result but never makes a
        # remote state valid: the two successes stay distinguishable even with identical reads.
        results = {}
        def generator(dut):
            yield dut.rx_los.eq(1)
            yield dut.loopback.eq(0b010)
            yield
            yield dut.ready.eq(1)
            for _ in range(6):
                yield
            results["self_test_passed"] = (yield dut.dut.self_test_passed)
            results["remote_valid"]     = (yield dut.dut.remote_valid)
            results["remote_armed"]     = (yield dut.dut.remote_armed)
        self.sim(generator)
        self.assertEqual(results, {"self_test_passed": 1, "remote_valid": 0, "remote_armed": 0})

    def test_self_test_held_without_backend_read(self):
        # The local diagnostic keeps its value after the ready drops and is not changed by simply
        # running (a backend stopping its reads does not alter the captured scope).
        value = {}
        def generator(dut):
            yield dut.loopback.eq(0b010)
            yield dut.ready.eq(1)
            for _ in range(4):
                yield
            yield dut.ready.eq(0)
            for _ in range(8):
                yield
            value["held"] = (yield dut.dut.self_test_passed)
        self.sim(generator)
        self.assertEqual(value, {"held": 1})

    def test_no_self_test_without_ready(self):
        value = {}
        def generator(dut):
            yield dut.rx_los.eq(1)
            yield dut.loopback.eq(0b010)
            for _ in range(8):
                yield
            value["self_test_passed"] = (yield dut.dut.self_test_passed)
        self.sim(generator)
        self.assertEqual(value, {"self_test_passed": 0})

    def test_old_loopback_data_not_first_remote(self):
        # Leaving the local loopback invalidates the previous observation: remote_valid stays clear
        # until the first armed observation, the loopback data is never reported as the first remote.
        trace = []
        def generator(dut):
            yield dut.rx_los.eq(1)
            yield dut.loopback.eq(0b010)
            yield dut.ready.eq(1)
            for _ in range(4):
                yield
            yield dut.loopback.eq(0b000)  # Leave loopback, pins still LOS (no real signal yet).
            yield dut.ready.eq(0)
            for _ in range(2):
                yield
                trace.append((yield dut.dut.remote_valid))  # Still invalid: no armed observation yet.
            self.assertEqual(set(trace), {0})
        self.sim(generator)

    def test_first_remote_state_latency_and_pulse(self):
        # After leaving the loopback, the first explicit remote state is reported within three
        # system cycles and marked by a single first_remote_valid pulse.
        trace = []
        def generator(dut):
            yield dut.loopback.eq(0b010)
            for _ in range(3):
                yield
            yield dut.loopback.eq(0b000)  # Clear the loopback on this cycle.
            yield
            for cycle in range(5):
                yield
                trace.append((
                    (yield dut.dut.remote_armed),
                    (yield dut.dut.recovering),
                    (yield dut.dut.remote_valid),
                    (yield dut.dut.first_remote_valid),
                ))
        self.sim(generator)
        first_pulse = [i for i, (_, _, _, pulse) in enumerate(trace) if pulse]
        self.assertEqual(len(first_pulse), 1)
        self.assertLessEqual(first_pulse[0], 3)  # At most three system cycles.
        # Valid sets on the same step or one before the registered pulse.
        self.assertEqual(trace[first_pulse[0]][2], 1)
        # Recovering clears once the first remote state is valid.
        self.assertEqual(trace[-1][1], 0)

    def test_recovering_while_waiting(self):
        # Recovering is set only after the loopback clears and until the first remote observation.
        trace = []
        def generator(dut):
            yield dut.loopback.eq(0b010)
            for _ in range(3):
                yield
                trace.append((yield dut.dut.recovering))
            yield dut.loopback.eq(0b000)
            for _ in range(4):
                yield
                trace.append((yield dut.dut.recovering))
        self.sim(generator)
        self.assertEqual(trace[0], 0)               # Not recovering inside the loopback.
        self.assertIn(1, trace)                     # Recovering after leaving it.
        self.assertEqual(trace[-1], 0)              # Cleared after the first remote state.

    def test_normal_operation_keeps_signal_direction(self):
        # Without any loopback (ordinary use), the remote path stays armed/valid and the local
        # self-test result is never asserted: existing stable-mode signal direction is preserved.
        results = {}
        def generator(dut):
            yield dut.loopback.eq(0b000)
            yield dut.rx_los.eq(0)  # Real remote partner sending.
            for _ in range(6):
                yield
            results.update({
                "local_loopback":   (yield dut.dut.local_loopback),
                "remote_armed":     (yield dut.dut.remote_armed),
                "remote_valid":     (yield dut.dut.remote_valid),
                "remote_signal":    (yield dut.dut.remote_signal),
                "self_test_passed": (yield dut.dut.self_test_passed),
            })
        self.sim(generator)
        self.assertEqual(results, {
            "local_loopback":   0,
            "remote_armed":     1,
            "remote_valid":     1,
            "remote_signal":    1,
            "self_test_passed": 0,
        })

    def test_short_switch_re_enters_recovery(self):
        # A short loopback on/off switch close to a valid external link re-arms the capture: the
        # accepted state is the one observed after the switch, not the pre-switch one.
        valid_trace = []
        def generator(dut):
            yield dut.loopback.eq(0b000)
            yield dut.rx_los.eq(0)
            for _ in range(4):
                yield
            valid_trace.append((yield dut.dut.remote_valid))
            yield dut.loopback.eq(0b010)  # Short local switch.
            yield
            yield
            valid_trace.append((yield dut.dut.remote_valid))  # Disarmed during the loopback.
            yield dut.loopback.eq(0b000)
            yield
            for _ in range(4):
                yield
            valid_trace.append((yield dut.dut.remote_valid))
        self.sim(generator)
        self.assertEqual(valid_trace, [1, 0, 1])


class TestSerDesECP5LoopbackStatusIntegration(unittest.TestCase):
    def ecp5_serdes(self, **kwargs):
        class PLL:
            refclk = Signal()
            config = {"m": 20, "d": 1, "linerate": 3e9}

        class Pads:
            def __init__(self):
                self.p = Signal()
                self.n = Signal()

        serdes = SerDesECP5(PLL(), Pads(), Pads(), **kwargs)
        serdes.do_finalize = lambda: None  # No DCUA instance in simulation.
        return serdes

    def test_status_module_present_for_both_inits(self):
        # The status tracker is part of the wrapper in both the default and OOB init variants.
        for with_oob in [False, True]:
            serdes = self.ecp5_serdes(with_oob=with_oob)
            self.assertIsInstance(serdes.loopback_status, SerDesECP5LoopbackStatus)

    def test_status_tracks_wrapper_loopback_and_pins(self):
        # End-to-end through the wrapper: near-end loopback + ready gives a self-test, never a
        # remote-valid state, while the physical RX pins keep reporting loss of signal.
        serdes  = self.ecp5_serdes()
        status  = serdes.loopback_status
        rx_los  = serdes.serdes_params["o_CHX_FFS_RLOS"]
        tx_lol  = serdes.serdes_params["o_D_FFS_PLOL"]
        rx_lol  = serdes.serdes_params["o_CHX_FFS_RLOL"]
        results = {}
        def generator():
            # TX PLL and RX CDR locked; the physical RX pins still report loss of signal.
            yield tx_lol.eq(0)
            yield rx_lol.eq(0)
            yield rx_los.eq(1)
            yield serdes.loopback.eq(0b010)
            # The init FSM reaches READY through the loopback (the LOS is masked): three 1024-cycle
            # timer stages.
            for _ in range(3200):
                yield
            self.assertEqual((yield serdes.init.ready), 1)
            results["self_test_passed"] = (yield status.self_test_passed)
            results["remote_valid"]     = (yield status.remote_valid)
            results["local_loopback"]   = (yield status.local_loopback)
            results["remote_signal"]    = (yield status.remote_signal)
        clocks = {cd: 10 for cd in ["sys", "tx", "rx", "tx_full", "rx_full"]}
        run_simulation(serdes, generator(), clocks=clocks)
        self.assertEqual(results, {
            "self_test_passed": 1,
            "remote_valid":     0,
            "local_loopback":   1,
            "remote_signal":    0,
        })

    def test_csr_status_fields(self):
        # The status is exposed as read-only CSR fields once add_loopback_status() is selected.
        serdes = self.ecp5_serdes()
        serdes.add_loopback_status()
        self.assertIsInstance(serdes._loopback_status, CSRStatus)
        for name in [
            "local_loopback", "self_test_passed", "remote_signal", "remote_armed",
            "remote_valid", "first_remote_valid", "recovering"]:
            self.assertTrue(hasattr(serdes._loopback_status.fields, name))


if __name__ == "__main__":
    unittest.main()
