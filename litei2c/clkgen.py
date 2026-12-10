#
# This file is part of LiteI2C.
#
# Copyright (c) 2024 Fin Maaß <f.maass@vogl-electronic.com>
# SPDX-License-Identifier: BSD-2-Clause

from migen import *

from litex.gen import *

import math

from litex.build.io import SDRTristate

from fractions import Fraction


# SCL low/high minimums (tLOW, tHIGH) of the I2C-bus specification (NXP UM10204), in seconds.
i2c_scl_timings = {
    100000  : (4.7e-6, 4.0e-6),  # Standard-mode.
    400000  : (1.3e-6, 0.6e-6),  # Fast-mode.
    1000000 : (0.5e-6, 0.26e-6), # Fast-mode Plus.
}

def freq_to_div(sys_clk_freq, freq):
    # Coarse quarter-period divisor, kept for the public ``div`` attribute and counter sizing.
    # The actual low/high phase counters use _period_config(), which keeps tLOW/tHIGH separate.
    t_low, t_high = i2c_scl_timings.get(freq, (0, 0))
    cycles = max(
        math.ceil(sys_clk_freq / (4*freq)),
        math.ceil(round(sys_clk_freq * t_low  / 2, 6)),
        math.ceil(round(sys_clk_freq * t_high / 2, 6)),
    )
    return cycles - 1

def _freq_to_timing(sys_clk_freq, freq):
    """Minimum low/high cycles and the nominal SCL period, as an integer fraction.

    The low and high phases have independent minimums in I2C.  Keeping them in separate
    cycle counters lets the unused part of the period go to the phase with more headroom,
    instead of adding a whole quarter period to both phases.
    """
    t_low, t_high = i2c_scl_timings.get(freq, (0, 0))
    low_min  = max(1, math.ceil(round(sys_clk_freq * t_low  , 6)))
    high_min = max(1, math.ceil(round(sys_clk_freq * t_high, 6)))

    # Fraction keeps the long-term average exact for clocks that are not an integer multiple
    # of the SCL rate.  limit_denominator() also accepts the floating point frequencies used
    # by LiteX board targets without turning their binary representation into a huge fraction.
    frequency = Fraction(sys_clk_freq).limit_denominator(1_000_000)
    period    = frequency / int(freq)
    return low_min, high_min, period.numerator, period.denominator

def _period_config(sys_clk_freq, freq):
    """Integer period dither parameters for ``freq_to_timing``."""
    low_min, high_min, period_num, period_den = _freq_to_timing(sys_clk_freq, freq)
    period_min = low_min + high_min
    period_floor = max(period_num // period_den, period_min)
    period_ceil  = max((period_num + period_den - 1) // period_den, period_min)

    if period_ceil == period_floor:
        remainder = 0
        divisor   = 1
    else:
        # Dither between the two legal periods.  If the floor period is too short for the
        # low/high minimums, there is no legal average below the ceiling: stay there.
        remainder = period_num - period_floor * period_den
        divisor   = period_den
        if remainder <= 0:
            remainder = 0
            divisor   = 1

    return low_min, high_min, period_floor, period_ceil, remainder, divisor

class LiteI2CClkGen(LiteXModule):
    """I2C Clock generator

    The ``LiteI2CClkGen`` class provides a generic I2C clock generator.

    Parameters
    ----------
    pads : Object
        I2C pads description.

    i2c_speed_mode : Signal(2), in
        I2C speed mode.
    
    sys_clk_freq : int
        System clock frequency.

    Attributes
    ----------
    en : Signal(), in
        Clock enable input, output clock will be generated if set to 1, 0 resets the core.

    tx : Signal(), out
        Strobe in the middle of the SCL low time: SDA can change (transmit).

    rx : Signal(), out
        Strobe in the SCL high time, once SCL is seen high: SDA is sampled (receive).

    keep_low : Signal(), in
        Forces the clock to be low, when the clock is disabled.

    suppress : Signal(), in
        Disables the clock output.
    """
    def __init__(self, pads, i2c_speed_mode, sys_clk_freq):
        self.tx         = tx         = Signal()
        self.rx         = rx         = Signal()
        self.en         = en         = Signal()
        self.keep_low   = keep_low   = Signal()
        self.suppress   = suppress   = Signal()
        self.scl_i      = scl_i      = Signal(reset=1)
        self.timeout    = timeout    = Signal()
    
        cnt_width = bits_for(freq_to_div(sys_clk_freq, 100000))
        stretch_timeout_cycles = max(1, math.ceil(sys_clk_freq / 40))

        mode_configs = {
            mode: _period_config(sys_clk_freq, freq)
            for mode, freq in [(0, 100000), (1, 400000), (2, 1000000)]
        }
        mode_configs[3] = mode_configs[0]

        period_width = bits_for(max(
            config[3] + 1 for config in mode_configs.values()))
        acc_width = bits_for(max(
            config[5] for config in mode_configs.values())) + 1
    
        self.div     = div     = Signal(cnt_width)
        self.cnt     = cnt     = Signal(period_width)
        self.sub_cnt = sub_cnt = Signal(2)
        self.clk     = clk     = Signal(reset=1)

        active_mode  = Signal(2)
        phase_len0   = Signal(period_width)
        phase_len1   = Signal(period_width)
        phase_len2   = Signal(period_width)
        phase_len3   = Signal(period_width)
        period_acc   = Signal(acc_width)
        en_delayed   = Signal()
        high_trimmed = Signal()

        cfg_low_min   = Signal(period_width)
        cfg_high_min  = Signal(period_width)
        cfg_period_lo = Signal(period_width)
        cfg_period_hi = Signal(period_width)
        cfg_remainder = Signal(acc_width)
        cfg_divisor   = Signal(acc_width)
        phase_len     = Signal(period_width)
        phase_end     = Signal()

        # Constant Build-Time Configuration ----------------------------------------------------

        config_signals = [cfg_low_min, cfg_high_min, cfg_period_lo, cfg_period_hi,
            cfg_remainder, cfg_divisor]
        self.comb += Case(active_mode, {
            mode: [signal.eq(value) for signal, value in zip(config_signals, config)]
            for mode, config in mode_configs.items()
        })

        def period_values(acc):
            """Return (low, high, phase lengths 0..3, next accumulator) for one SCL period."""
            acc_next = acc + cfg_remainder
            period = Signal(period_width)
            acc_out = Signal(acc_width)
            self.comb += [
                If(acc_next >= cfg_divisor,
                    period.eq(cfg_period_hi),
                    acc_out.eq(acc_next - cfg_divisor),
                ).Else(
                    period.eq(cfg_period_lo),
                    acc_out.eq(acc_next),
                ),
            ]

            low      = cfg_low_min
            high     = period - low
            low_1    = (low + 1) >> 1
            low_2    = low - low_1
            high_1   = (high + 1) >> 1
            high_2   = high - high_1
            return low_1, low_2, high_1, high_2, acc_out

        next_low1, next_low2, next_high1, next_high2, next_acc = period_values(period_acc)

        # Initial phase 0 is the tail of a high phase; the following low and high phases
        # complete the first START timing without a mixed configuration.
        first_low1, first_low2, first_high1, first_high2, _ = period_values(
            Constant(0, acc_width))
        stretch_cnt  = Signal(max=stretch_timeout_cycles + 1)
        stretching    = Signal()

        self.comb += [
            Case(i2c_speed_mode, {
                0 : div.eq(freq_to_div(sys_clk_freq, 100000)),  #  100 kHz (Standard Mode)
                1 : div.eq(freq_to_div(sys_clk_freq, 400000)),  #  400 kHz (Fast Mode)
                2 : div.eq(freq_to_div(sys_clk_freq, 1000000)), # 1000 kHz (Fast Mode Plus)
                # Reserved (3): 100 kHz (Standard Mode), slowest/safest.
                "default" : div.eq(freq_to_div(sys_clk_freq, 100000)),
            })]

        # SCL is released in phase 3 but held low by a target (clock stretching) or still rising:
        # the phase 3 counter restarts until SCL is seen high, so the SCL high time (phases 3 and 0)
        # is counted from the SCL rise.
        self.comb += [
            Case(sub_cnt, {
                0 : phase_len.eq(phase_len0),
                1 : phase_len.eq(phase_len1),
                2 : phase_len.eq(phase_len2),
                "default" : phase_len.eq(phase_len3),
            }),
            phase_end.eq((cnt == phase_len - 1) | timeout),
            tx.eq(en & (sub_cnt == 0b01) & (cnt == phase_len1 - 1)),
            rx.eq(en & (sub_cnt == 0b11) & (((cnt == phase_len3 - 1) & scl_i) | timeout)),
            stretching.eq(en & (sub_cnt == 0b11) & ~scl_i),
            timeout.eq(stretching & (stretch_cnt == stretch_timeout_cycles)),
        ]

        self.sync += [
            en_delayed.eq(en),
            If(stretching & ~timeout,
                stretch_cnt.eq(stretch_cnt + 1),
            ).Else(
                stretch_cnt.eq(0),
            ),
            If(~en,
                # The speed is captured when a transfer starts.  Loading the next period
                # while idle also makes the initial high phase valid for that speed.
                active_mode.eq(i2c_speed_mode),
                period_acc.eq(0),
                phase_len0.eq(first_high2),
                phase_len1.eq(first_low1),
                phase_len2.eq(first_low2),
                phase_len3.eq(first_high1),
                high_trimmed.eq(0),
                clk.eq(~keep_low),
                cnt.eq(0),
                sub_cnt.eq(0),
            ).Elif(en & ~en_delayed,
                # A new transfer uses one complete configuration: no SCL period can pick
                # up part of the previous speed after this edge.
                period_acc.eq(0),
                phase_len0.eq(first_high2),
                phase_len1.eq(first_low1),
                phase_len2.eq(first_low2),
                phase_len3.eq(first_high1),
                high_trimmed.eq(0),
                cnt.eq(0),
                sub_cnt.eq(0),
            ).Elif(en & (sub_cnt == 3) & ~scl_i & ~high_trimmed,
                # A zero-delay bus reads high as soon as SCL is released.  If the first
                # cycle still reads low, it is the input register (or a target stretch):
                # consume that cycle from the high phase so the pin high time is H, not
                # H + one input cycle.  The following low-read cycles start the high time
                # at the SCL rise as before.
                high_trimmed.eq(1),
                If(phase_len3 > 1,
                    phase_len3.eq(phase_len3 - 1),
                ),
                cnt.eq(0),
            ).Elif(stretching & ~timeout,
                cnt.eq(0),
            ).Elif(phase_end,
                cnt.eq(0),
                If(sub_cnt == 0,
                    clk.eq(0),
                    sub_cnt.eq(1),
                    # A new low/high pair begins at the falling edge.  The period length
                    # dithers between the two nearest integer cycle counts.
                    period_acc.eq(next_acc),
                    phase_len0.eq(next_high2),
                    phase_len1.eq(next_low1),
                    phase_len2.eq(next_low2),
                    phase_len3.eq(next_high1),
                ).Elif(sub_cnt == 1,
                    sub_cnt.eq(2),
                ).Elif(sub_cnt == 2,
                    clk.eq(1),
                    sub_cnt.eq(3),
                    high_trimmed.eq(0),
                ).Else(
                    sub_cnt.eq(0),
                ),
            ).Else(
                cnt.eq(cnt + 1),
            )
        ]

        # SCL drive handling
        self.scl_o  = Constant(0) # I2C uses Pull-ups, only drive low.
        self.scl_oe = Signal()

        self.comb += self.scl_oe.eq(~clk & ~suppress) # Drive when scl is low and not suppressed.

        if not (hasattr(pads, "scl_o") and hasattr(pads, "scl_oe")):
            # Drive SCL through SDRSTristate.
            self.specials += SDRTristate(
                io = pads.scl,
                o  = self.scl_o,
                oe = self.scl_oe,
                i  = scl_i,
            )
        else:
            # Drive SCL O/OE directly.
            self.comb += [
                pads.scl_o.eq(self.scl_o),
                pads.scl_oe.eq(self.scl_oe),
            ]
            if hasattr(pads, "scl_i"):
                self.comb += scl_i.eq(pads.scl_i)
