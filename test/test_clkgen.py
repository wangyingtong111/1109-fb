#
# This file is part of LiteI2C.
#
# Copyright (c) 2026 Florent Kermarrec <florent@enjoy-digital.fr>
# SPDX-License-Identifier: BSD-2-Clause

import unittest
import math

from migen import *

from litei2c.clkgen import LiteI2CClkGen, freq_to_div, i2c_scl_timings, _period_config


class _I2CPads:
    def __init__(self):
        self.scl_i  = Signal(reset=1)
        self.scl_o  = Signal()
        self.scl_oe = Signal()


class TestLiteI2CClkGen(unittest.TestCase):
    def speed_mode_div(self, speed_mode, sys_clk_freq=16e6):
        mode   = Signal(2)
        dut    = LiteI2CClkGen(_I2CPads(), mode, sys_clk_freq)
        values = []
        def gen():
            yield mode.eq(speed_mode)
            yield
            values.append((yield dut.div))
        run_simulation(dut, gen())
        return values[0]

    def test_speed_modes(self):
        for speed_mode, freq in [(0, 100e3), (1, 400e3), (2, 1e6)]:
            with self.subTest(speed_mode=speed_mode):
                self.assertEqual(self.speed_mode_div(speed_mode), freq_to_div(16e6, freq))

    def test_reserved_speed_mode_uses_standard_mode(self):
        # Speed mode 3 is reserved: Standard-mode (100 kHz) instead of a sys_clk_freq/4 SCL.
        self.assertEqual(self.speed_mode_div(3), freq_to_div(16e6, 100e3))

    def test_fractional_periods_cover_phase_minimums(self):
        # Both board clocks divide the three SCL rates by non-integer ratios.
        for sys_clk_freq in [12.5e6, 16e6, 25e6, 50e6, 100e6]:
            for speed_mode, freq in [(0, 100e3), (1, 400e3), (2, 1e6)]:
                low_min, high_min, period_lo, period_hi, remainder, divisor = \
                    _period_config(sys_clk_freq, freq)
                t_low, t_high = i2c_scl_timings[freq]
                with self.subTest(sys_clk_freq=sys_clk_freq, speed_mode=speed_mode):
                    self.assertGreaterEqual(low_min, math.ceil(sys_clk_freq*t_low - 1e-9))
                    self.assertGreaterEqual(high_min, math.ceil(sys_clk_freq*t_high - 1e-9))
                    self.assertGreaterEqual(period_lo, low_min + high_min)
                    self.assertGreaterEqual(period_hi, low_min + high_min)

                    # The accumulator uses period_lo for all but every divisor-th period.
                    periods = 1000
                    average_period = (period_lo*periods +
                        (periods*remainder)//divisor)/periods
                    self.assertLessEqual(abs(sys_clk_freq/average_period - freq)/freq, 0.01)

    def _waveform(self, sys_clk_freq, speed_mode, input_delay):
        pads  = _I2CPads()
        mode  = Signal(2)
        dut   = LiteI2CClkGen(pads, mode, sys_clk_freq)
        pulses = []

        if input_delay:
            top = dut
        else:
            top = Module()
            top.submodules.dut = dut
            top.comb += pads.scl_i.eq(~pads.scl_oe)

        def gen():
            yield mode.eq(speed_mode)
            for _ in range(4):
                yield
            yield dut.en.eq(1)
            for _ in range(200 + 24*_period_config(sys_clk_freq,
                    [100e3, 400e3, 1e6][speed_mode])[3]):
                if input_delay:
                    yield pads.scl_i.eq(~pads.scl_oe)
                pulses.append(((yield pads.scl_oe), (yield dut.clk)))
                yield

        run_simulation(top, gen())

        rises = []
        falls = []
        previous = pulses[0][0]
        for cycle, (scl_oe, clk) in enumerate(pulses):
            if scl_oe and not previous:
                falls.append(cycle)
            if not scl_oe and previous:
                rises.append(cycle)
            previous = scl_oe

        lows = []
        for fall in falls:
            rise = [r for r in rises if r > fall]
            if rise:
                lows.append(rise[0] - fall)
        highs = []
        for rise in rises:
            fall = [f for f in falls if f > rise]
            if fall:
                highs.append(fall[0] - rise)
        periods = [b - a for a, b in zip(rises, rises[1:])]
        return lows[3:], highs[3:], periods[3:]

    def test_fractional_waveforms_on_two_board_clocks(self):
        for sys_clk_freq in [25e6, 50e6]:
            for speed_mode, freq in [(0, 100e3), (1, 400e3), (2, 1e6)]:
                low_min, high_min, _, _, _, _ = _period_config(sys_clk_freq, freq)
                for input_delay in [False, True]:
                    lows, highs, periods = self._waveform(
                        sys_clk_freq, speed_mode, input_delay)
                    with self.subTest(sys_clk_freq=sys_clk_freq, speed_mode=speed_mode,
                            input_delay=input_delay):
                        self.assertGreaterEqual(min(lows), low_min)
                        self.assertGreaterEqual(min(highs), high_min)
                        average = sum(periods)/len(periods)
                        self.assertLessEqual(
                            abs(sys_clk_freq/average - freq)/freq, 0.01)

    def test_speed_change_is_atomic_at_transfer_boundary(self):
        pads = _I2CPads()
        mode = Signal(2)
        dut  = LiteI2CClkGen(pads, mode, 50e6)
        top  = Module()
        top.submodules.dut = dut
        top.comb += pads.scl_i.eq(~pads.scl_oe)

        trace = []
        def gen():
            yield mode.eq(0)
            yield dut.en.eq(1)
            for _ in range(800):
                trace.append((0, (yield pads.scl_oe)))
                yield

            # Change speed while the current transfer is still accepted.
            yield mode.eq(2)
            for _ in range(900):
                trace.append((1, (yield pads.scl_oe)))
                yield

            yield dut.en.eq(0)
            for _ in range(8):
                trace.append((2, (yield pads.scl_oe)))
                yield

            yield dut.en.eq(1)
            for _ in range(500):
                trace.append((3, (yield pads.scl_oe)))
                yield

        run_simulation(top, gen())

        segments = {}
        for segment in [1, 3]:
            pulses = [scl_oe for seg, scl_oe in trace if seg == segment]
            rises = [i for i in range(1, len(pulses)) if pulses[i] and not pulses[i-1]]
            falls = [i for i in range(1, len(pulses)) if not pulses[i] and pulses[i-1]]
            segments[segment] = (rises, falls)

        # The period that straddles the speed write is still Standard-mode.
        rises, falls = segments[1]
        periods = [b - a for a, b in zip(rises, rises[1:])]
        self.assertTrue(periods)
        self.assertGreaterEqual(min(periods), 4*(freq_to_div(50e6, 100e3) + 1))

        # The next transfer starts with a complete Fast-mode Plus configuration.
        rises, falls = segments[3]
        periods = [b - a for a, b in zip(rises, rises[1:])]
        self.assertTrue(periods)
        self.assertLessEqual(max(periods), _period_config(50e6, 1e6)[3] + 1)

    def test_new_timing_does_not_reduce_same_speed_throughput(self):
        for sys_clk_freq in [12.5e6, 16e6, 25e6, 50e6, 100e6]:
            for speed_mode, freq in [(0, 100e3), (1, 400e3), (2, 1e6)]:
                old_period = 4*(freq_to_div(sys_clk_freq, freq) + 1)
                low_min, high_min, period_lo, period_hi, remainder, divisor = \
                    _period_config(sys_clk_freq, freq)
                new_period = (period_lo*1000 + (1000*remainder)//divisor)/1000
                with self.subTest(sys_clk_freq=sys_clk_freq, speed_mode=speed_mode):
                    self.assertGreaterEqual(old_period/new_period, 0.95)


if __name__ == "__main__":
    unittest.main()
