#
# This file is part of LiteSPI
#
# Copyright (c) 2026 Florent Kermarrec <florent@enjoy-digital.fr>
# SPDX-License-Identifier: BSD-2-Clause

from migen import *

from litex.gen import *
from litex.soc.interconnect import stream
from litex.soc.interconnect.stream import layout_len


class LiteSPIObservationFIFO(LiteXModule):
    """Latch-free observation FIFO that never back-pressures the observed channel.

    The write side (``sink``) is always ready: a record presented together with ``sink.valid`` is
    captured every cycle, including back-to-back and identical payloads, so observing the main
    channel never stalls it or makes it drop a beat. Records that do not fit because the FIFO is
    full are dropped and flagged deterministically through ``overflow`` (a sticky status cleared
    by ``overflow_clear``); the depth, the per-record layout and the retained count are therefore
    independent of how slowly the read side drains the FIFO.

    The read side (``source``) is a normal stream handshake: valid data stays put until
    ``source.ready`` and records come out in write order. ``level`` is the number of retained
    records and shares the same synchronous time base as the data.
    """
    def __init__(self, layout, depth):
        if depth < 1:
            raise ValueError("LiteSPIObservationFIFO depth must be at least 1")
        self.depth = depth

        self.sink   = sink   = stream.Endpoint(layout)
        self.source = source = stream.Endpoint(layout)
        self.overflow_clear  = Signal()
        self.overflow        = Signal()
        self.level           = Signal(max=depth + 1)

        # # #

        addr_bits   = bits_for(depth - 1)
        data_width  = layout_len(stream.Endpoint(layout).description.payload_layout)
        storage     = Array(Signal(data_width) for _ in range(depth))
        write_ptr   = Signal(addr_bits)
        read_ptr    = Signal(addr_bits)
        write_event = Signal()
        read_event  = Signal()
        next_level  = Signal(max=depth + 1)

        # The observed channel is never blocked: every accepted write is stored when room exists.
        self.comb += [
            sink.ready.eq(1),
            read_event.eq(source.valid & source.ready),
            source.valid.eq(self.level != 0),
            source.payload.raw_bits().eq(storage[read_ptr]),
        ]

        # A write is stored whenever a slot is available at the clock edge. A simultaneous read
        # frees a slot first, so a full FIFO with a concurrent read still accepts the write.
        self.comb += write_event.eq(sink.valid & ((self.level != depth) | read_event))

        # Deterministic, sticky overflow indication only for writes with no slot and no read.
        drop_event = sink.valid & (self.level == depth) & ~read_event

        self.sync += [
            If(write_event,
                storage[write_ptr].eq(sink.payload.raw_bits()),
                write_ptr.eq(write_ptr + 1),
            ),
            If(read_event,
                read_ptr.eq(read_ptr + 1),
            ),
            self.level.eq(next_level),
            If(self.overflow_clear,
                self.overflow.eq(0),
            ).Elif(drop_event,
                self.overflow.eq(1),
            ).Else(
                self.overflow.eq(self.overflow),
            ),
        ]

        self.comb += next_level.eq(self.level + write_event - read_event)
