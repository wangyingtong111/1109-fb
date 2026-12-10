#
# This file is part of LiteSPI
#
# Copyright (c) 2024 Fin Maaß <f.maass@vogl-electronic.com>
# SPDX-License-Identifier: BSD-2-Clause

from migen import *

from litex.gen import *
from litex.build.io import SDROutput


class _LineTimer(Module):
    """Per chip-select cooldown timer.

    Counts the minimum CS high (deselected) time for one device once that device has been
    released. ``start`` loads the counter on the falling edge of the request, so the wait is
    owned by the device that just finished its transfer and never blocks a different device.
    """
    def __init__(self, cs_delay):
        width   = bits_for(cs_delay)
        self.start = Signal()
        self.done  = Signal()

        # # #

        count = Signal(width, reset=0)
        self.comb += self.done.eq(count == 0)
        self.sync += [
            If(self.start,
                count.eq(cs_delay),
            ).Elif(~self.done,
                count.eq(count - 1),
            ),
        ]


class LiteSPICSControl(LiteXModule):
    def __init__(self, pads, cs, cs_delay=10, with_sdr_cs=True, **kwargs):
        self.enable = enable = Signal()
        cs_n = Signal().like(pads.cs_n)
        last_cs = Signal().like(cs)

        ncs = len(pads.cs_n)

        # One independent cooldown timer per device so a released device only delays its own
        # re-selection. Selecting another device is never held back by the previous device.
        self.timers = []
        line_ready   = Signal(ncs)
        for i in range(ncs):
            timer = _LineTimer(cs_delay)
            setattr(self.submodules, f"timer{i}", timer)
            self.timers.append(timer)
            self.comb += [
                # (Re)start the wait when this line's request falls: the end of its transfer.
                timer.start.eq((last_cs[i] != 0) & (cs[i] == 0)),
                line_ready[i].eq(timer.done),
            ]

        # Backwards-compatible alias: the single-device timer used by the one-CS configuration.
        self.timer = self.timers[0]

        self.sync += last_cs.eq(cs)

        # A request reaches the pads only when its own cooldown has elapsed. One-hot requests
        # therefore never overlap on the physical chip-selects.
        self.comb += [
            enable.eq((cs != 0) & ((cs & ~line_ready) == 0)),
        ]
        self.comb += cs_n.eq(~(Replicate(enable, len(pads.cs_n)) & cs))

        if with_sdr_cs:
            self.specials += SDROutput(
                i = cs_n,
                o = pads.cs_n
            )
        else:
            self.comb += pads.cs_n.eq(cs_n)
