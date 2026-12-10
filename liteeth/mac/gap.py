#
# This file is part of LiteEth.
#
# Copyright (c) 2015-2021 Florent Kermarrec <florent@enjoy-digital.fr>
# Copyright (c) 2015-2017 Sebastien Bourdeauducq <sb@m-labs.hk>
# Copyright (c) 2018 whitequark <whitequark@whitequark.org>
# SPDX-License-Identifier: BSD-2-Clause

import math

from liteeth.common import *

# MAC Gap ------------------------------------------------------------------------------------------

class LiteEthMACGap(Module):
    """Inter-frame gap insertion anchored to the physical output.

    The gap is enforced on the source side of this stage (the words handed to the PHY), not on the
    sink side. A PHY pipelines accepted words before they reach the pin, so after the last word is
    handed over the line is still busy for ``drain`` cycles. Those drain cycles empty the pipeline
    while the gap counter is held, so still-transmitting content is never mistaken for idle. Once
    the drain has elapsed the module counts the remaining ``cycles - drain`` genuine idle cycles.

    The drain therefore overlaps the inter-frame window instead of being appended: the source stays
    idle for the same total ``cycles`` window as a non-pipelined PHY, preserving throughput, while
    the physical on-wire gap never falls below the standard minimum even on a deep or backpressured
    pipeline. An upstream stall before the final handshake never touches the published end position,
    and every completed frame gets its own independently timed gap.

    Parameters
    ----------
    dw : int
        Data width in bits.
    cycles : int or Signal, optional
        Total source-side inter-frame window in cycles, defaults to the standard 12-byte
        inter-packet gap for the data width. The PHY drain overlaps the start of this window.
    drain : int or Signal, optional
        PHY pipeline depth in cycles between accepting the last source word and the line going
        idle. Defaults to 0 for a PHY with no extra output register.
    """
    def __init__(self, dw, cycles=None, drain=None):
        self.sink   = sink   = stream.Endpoint(eth_phy_description(dw))
        self.source = source = stream.Endpoint(eth_phy_description(dw))

        # # #

        if cycles is None:
            cycles = math.ceil(eth_interpacket_gap/(dw//8))
        if drain is None:
            drain = 0
        has_drain = isinstance(drain, Signal) or drain > 0

        def _width(value):
            return len(value) if isinstance(value, Signal) else bits_for(value)

        def _timer(value, width):
            # A Signal carries its own width; a constant needs one extra bit to load the value.
            return Signal(max=2**width, reset_less=True)

        # Genuine idle cycles are the configured window minus the overlapping drain. The window is
        # always wide enough for real PHYs (drain <= 2 vs a 12+ cycle gap); width it for the full
        # window and clamp at one idle cycle so the state machine always terminates.
        window_width = max(_width(cycles), _width(drain)) + 1
        if isinstance(cycles, Signal) or isinstance(drain, Signal):
            idle_cycles = Signal(max=2**window_width, reset_less=True)
            # Clamp at one idle cycle: a drain deeper than the window simply consumes it fully and
            # leaves a single terminating idle cycle, never an underflowed counter.
            self.comb += idle_cycles.eq(Mux(cycles > drain, cycles - drain, 1))
        else:
            idle_cycles = max(cycles - drain, 1)
        gap_counter   = _timer(idle_cycles, window_width)
        drain_counter = _timer(drain, _width(drain)) if has_drain else None

        # Diagnostics, bounded and only asserted while the corresponding boundary is defined:
        # - draining: the last word was handed over but the PHY pipeline is still transmitting it.
        # - idle    : the source is held idle for the enforced inter-frame gap.
        # - gap     : count of genuine idle cycles presented for the current inter-frame gap.
        self.draining = Signal()
        self.idle     = Signal()
        self.gap      = Signal(max=2**window_width, reset_less=True)

        self.submodules.fsm = fsm = FSM(reset_state="COPY")
        fsm.act("COPY",
            sink.connect(source),
            If(sink.valid & sink.last & sink.ready,
                NextValue(gap_counter, idle_cycles),
                NextValue(self.gap, 0),
                NextState("GAP"),
                *( [NextValue(drain_counter, drain)] if has_drain else []),
            )
        )
        # GAP keeps the source idle. While the PHY pipeline is still draining, only the drain
        # counter advances; the gap counter is held so transmission cycles never consume idle.
        # Once drained, each cycle decrements the gap counter and increments the bounded diagnostic
        # until the full inter-frame gap has been presented.
        gap_statements = [
            NextValue(gap_counter, gap_counter - 1),
            NextValue(self.gap, self.gap + 1),
            If(gap_counter == 1,
                NextState("COPY")
            ),
        ]
        if has_drain:
            fsm.act("GAP",
                sink.ready.eq(0),
                source.valid.eq(0),
                If(drain_counter != 0,
                    NextValue(drain_counter, drain_counter - 1),
                ).Else(*gap_statements)
            )
        else:
            fsm.act("GAP",
                sink.ready.eq(0),
                source.valid.eq(0),
                *gap_statements,
            )

        in_gap = fsm.ongoing("GAP")
        if has_drain:
            self.comb += [
                self.draining.eq(in_gap & (drain_counter != 0)),
                self.idle.eq(in_gap & (drain_counter == 0)),
            ]
        else:
            self.comb += [
                self.draining.eq(0),
                self.idle.eq(in_gap),
            ]
