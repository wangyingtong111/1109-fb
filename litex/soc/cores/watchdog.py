#
# This file is part of LiteX.
#
# Copyright (c) 2024 Fin Maaß <f.maass@vogl-electronic.com>
# SPDX-License-Identifier: BSD-2-Clause

from migen import *

from litex.gen import *
from litex.gen.genlib.misc import WaitTimer

from litex.soc.interconnect.csr import *
from litex.soc.interconnect.csr_eventmanager import *

# Watchdog --------------------------------------------------------------------------------------------

class Watchdog(LiteXModule):
    """Watchdog

    Provides a generic Watchdog core.

    If ``initial_cycles`` is non-zero, the watchdog comes out of reset enabled, in reset mode and
    paused while the CPU is halted (debugger), with a timeout of ``initial_cycles`` cycles. The
    software must then feed or disable it in time. The BIOS does neither: the timeout has to cover
    the BIOS boot (memtest, serial/network boot, time at the console) and the firmware startup,
    or the SoC resets in a loop.

    Timeout handling is split into three observable states:

    - ``execute``/``warning`` is the timeout prompt. It is set when the cycle counter reaches zero
      and is cleared by an accepted feed, so the old timeout cannot reappear on the next cycle.
    - ``cancelable`` is active while the optional reset delay is counting. A feed in this window
      reloads the counter and cancels the pending reset.
    - ``reset``/``reset_request`` is asserted after the reset delay and remains latched until the
      watchdog itself is reset. A late feed cannot withdraw an already completed reset.
    """

    def __init__(self, width=32, crg_rst=None, reset_delay=0, halted=None, initial_cycles=0):
        assert 0 <= initial_cycles < 2**width, f"initial_cycles must fit in {width} bits."

        self.enable = Signal()
        self.reset_mode = Signal()
        self.feed = Signal()
        self.halted = Signal()

        self.execute = Signal()
        self.warning = self.execute
        self.cancelable = Signal()
        self.reset_pending = self.cancelable
        self.cancellable = self.cancelable
        self.reset_latched = Signal()
        self.reset = Signal()
        self.reset_request = self.reset

        enabled_on_startup = bool(initial_cycles)

        self._control = CSRStorage(description="Watchdog Control.", fields=[
            CSRField("feed",   size=1, offset=0, pulse=True,
                     description="Watchdog feed (Write ``1`` to feed)."),
            CSRField("enable", size=1, offset=8,
                     reset=enabled_on_startup, description="Watchdog enable."),
            CSRField("reset",  size=1, offset=16, reset=enabled_on_startup,
                     description="Reset SoC when watchdog times out."),
            CSRField("pause_halted", size=1, offset=24, reset=enabled_on_startup,
                     description="Pause watchdog when CPU is halted.")
        ])

        self.comb += [
            self.enable.eq(self._control.fields.enable & ~self.halted),
            self.feed.eq(self._control.fields.feed),
            self.reset_mode.eq(self._control.fields.reset),
        ]

        if isinstance(halted, Signal):
            self.comb += self.halted.eq(halted & self._control.fields.pause_halted)

        self._cycles = cycles = CSRStorage(
            description="Watchdog cycles until timeout.", size=width, reset=initial_cycles)
        self._remaining = remaining = CSRStatus(
            description="Watchdog cycles remaining until timeout.", size=width, reset=initial_cycles)

        self._state = CSRStatus(description="Watchdog state.", fields=[
            CSRField("warning",    size=1, offset=0,
                     description="Timeout warning is active."),
            CSRField("cancelable", size=1, offset=1,
                     description="Reset delay is active; a feed can cancel the pending reset."),
            CSRField("reset",      size=1, offset=2,
                     description="Reset has reached its boundary and is latched."),
            CSRField("running",    size=1, offset=3,
                     description="Watchdog counter is enabled and the CPU is not halted."),
        ])

        self.ev      = EventManager()
        self.ev.wdt  = EventSourceProcess(edge="rising")
        self.ev.finalize()

        self.reset_timer = WaitTimer(reset_delay)
        self.comb += [
            self.reset_timer.wait.eq(self.enable & self.cancelable),
            self.reset.eq(
                self.reset_latched |
                (self.enable & self.cancelable & self.reset_timer.done & ~self.feed)
            ),
            self.ev.wdt.trigger.eq(self.execute),
            self._state.fields.warning.eq(self.execute),
            self._state.fields.cancelable.eq(self.cancelable),
            self._state.fields.reset.eq(self.reset),
            self._state.fields.running.eq(self.enable),
        ]
        if isinstance(crg_rst, Signal):
            self.comb += crg_rst.eq(self.reset)

        self.sync += [
            If(self.reset_latched,
            ).Elif(self.feed,
                remaining.status.eq(cycles.storage),
                self.execute.eq(0),
                self.cancelable.eq(0),
            ).Else(
                If(self.enable,
                    If(remaining.status != 0,
                        remaining.status.eq(remaining.status - 1)
                    ),
                    self.execute.eq(remaining.status == 0),
                    If(self.cancelable & self.reset_timer.done,
                        self.reset_latched.eq(1),
                        self.cancelable.eq(0),
                    ).Else(
                        self.cancelable.eq(self.reset_mode & (remaining.status == 0)),
                    ),
                ),
            ),
        ]
