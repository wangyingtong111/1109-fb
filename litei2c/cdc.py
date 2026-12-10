#
# This file is part of LiteI2C.
#
# Copyright (c) 2026 Florent Kermarrec <florent@enjoy-digital.fr>
# SPDX-License-Identifier: BSD-2-Clause

from migen import *
from migen.genlib.cdc import MultiReg, GrayCounter

from litex.gen import *

from litex.soc.interconnect import stream


# Register-based Asynchronous FIFO -----------------------------------------------------------------

class _RegisterAsyncFIFO(Module):
    """Asynchronous FIFO built from flip-flops (no dual-clock ``Memory``).

    The write and read interfaces live in two independent clock domains (``write`` and ``read``).
    Storage is an array of plain registers indexed by Gray-coded pointers, and the pointers cross
    domains through ``MultiReg`` synchronizers. Unlike a dual-clock RAM this lowers without any
    latch or shared-memory special, so the design both synthesizes to real clock ports and runs in
    the behavioral simulator. Data words stay stable in their slot until consumed, so a stalled
    read domain never exposes a half-updated word.
    """
    def __init__(self, width, depth):
        self.we       = Signal()
        self.writable = Signal()
        self.din      = Signal(width, reset_less=True)
        self.re       = Signal()
        self.readable = Signal()
        self.dout     = Signal(width, reset_less=True)
        self.width    = width
        self.depth    = depth

        # # #

        depth_bits = log2_int(depth, True)

        # Pointers (one extra bit distinguishes full from empty), each in its own clock domain.
        produce = ClockDomainsRenamer("write")(GrayCounter(depth_bits + 1))
        consume = ClockDomainsRenamer("read")(GrayCounter(depth_bits + 1))
        self.submodules += produce, consume
        self.comb += [
            produce.ce.eq(self.we & self.writable),
            consume.ce.eq(self.re & self.readable),
        ]

        # Pointer crossing through multi-stage synchronizers (Gray code: one bit changes per step).
        produce_rdomain = Signal(depth_bits + 1)
        produce.q.attr.add("no_retiming")
        self.specials += MultiReg(produce.q, produce_rdomain, "read")
        consume_wdomain = Signal(depth_bits + 1)
        consume.q.attr.add("no_retiming")
        self.specials += MultiReg(consume.q, consume_wdomain, "write")

        # Full (write domain) and empty (read domain) flags from the synchronized pointers.
        self.comb += self.writable.eq(~(
            (produce.q[-1] != consume_wdomain[-1]) &
            (produce.q[-2] != consume_wdomain[-2]) &
            (produce.q[:-2] == consume_wdomain[:-2])))
        self.comb += self.readable.eq(consume.q != produce_rdomain)

        # Register storage: written in the write domain, combinationally read in the read domain.
        storage = Array(Signal(width, reset_less=True) for _ in range(depth))
        self.sync.write += Case(produce.q_binary[:-1], {
            i: If(produce.ce, storage[i].eq(self.din)) for i in range(depth)
        })
        self.comb += self.dout.eq(storage[consume.q_binary[:-1]])


class LiteI2CAsyncFIFO(LiteXModule):
    """Asynchronous stream FIFO between two clock domains.

    Exposes a stream :class:`Endpoint` on each side. Instantiate with
    ``ClockDomainsRenamer({"write": <src_cd>, "read": <dst_cd>})``. Each accepted word keeps its
    payload, ``first`` and ``last`` together and is delivered in order, so a status can never be
    paired with another request's data.
    """
    def __init__(self, layout, depth=4):
        depth = 4 if depth is None else depth
        assert depth >= 4
        self.sink   = sink   = stream.Endpoint(layout)
        self.source = source = stream.Endpoint(layout)

        # # #

        fifo_layout = [
            ("payload", sink.description.payload_layout),
            ("param",   sink.description.param_layout),
            ("first",   1),
            ("last",    1),
        ]
        self.fifo = fifo = _RegisterAsyncFIFO(stream.layout_len(fifo_layout), depth)
        fifo_in  = Record(fifo_layout)
        fifo_out = Record(fifo_layout)
        self.comb += [
            fifo.din.eq(fifo_in.raw_bits()),
            fifo_out.raw_bits().eq(fifo.dout),

            sink.ready.eq(fifo.writable),
            fifo.we.eq(sink.valid),
            fifo_in.first.eq(sink.first),
            fifo_in.last.eq(sink.last),
            fifo_in.payload.eq(sink.payload),
            fifo_in.param.eq(sink.param),

            source.valid.eq(fifo.readable),
            source.first.eq(fifo_out.first),
            source.last.eq(fifo_out.last),
            source.payload.eq(fifo_out.payload),
            source.param.eq(fifo_out.param),
            fifo.re.eq(source.ready),
        ]
        self.depth = depth
