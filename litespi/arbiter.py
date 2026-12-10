#
# This file is part of LiteSPI
#
# Copyright (c) 2026 Florent Kermarrec <florent@enjoy-digital.fr>
# SPDX-License-Identifier: BSD-2-Clause

from migen import *

from litex.gen import *


class LiteSPIPathArbiter(LiteXModule):
    """Latch-free two-request arbiter with independent per-path availability.

    Each of the two requesters drives a ``request`` and an ``available`` (its path is usable).
    A request is eligible only while its own ``available`` is asserted, so a path that is
    temporarily unavailable never wins or holds the shared resource; the other eligible path
    still gets its own, separately visible ``grant``/``selected`` status. Simultaneous requests,
    identical repeated requests, and the withdrawal of a not-yet-accepted request all keep the
    physical selections mutually exclusive.

    The grant is registered and recomputed from the current eligible inputs every cycle. It is
    held only while the granted request stays eligible; once that request is withdrawn or its
    path becomes unavailable the old grant is cleared and is never reused as evidence that a new
    round already happened.
    """
    def __init__(self):
        self.request   = request   = Signal(2)
        self.available = available = Signal(2, reset=0b11)
        self.grant     = grant     = Signal(2)
        self.selected  = selected  = Signal(2)

        # # #

        eligible = Signal(2)
        self.comb += [
            eligible.eq(request & available),
            # Fixed priority, fully combinational selection: at most one path is selected and the
            # decision is based solely on the current eligible requests (no held state).
            selected[0].eq(eligible[0]),
            selected[1].eq(eligible[1] & ~eligible[0]),
        ]

        # Registered grant: follows the current combinational decision while a request is
        # eligible and clears the instant eligibility is lost, so an old grant is never reused as
        # evidence that a new round has happened.
        self.sync += If(eligible == 0,
            grant.eq(0),
        ).Else(
            grant.eq(selected),
        )
