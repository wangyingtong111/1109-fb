#
# This file is part of LiteHyperBus
#
# SPDX-License-Identifier: BSD-2-Clause

from migen import *
from migen.fhdl.bitcontainer import log2_int

# RingFIFO -----------------------------------------------------------------------------------------

class RingFIFO(Module):
    """First-word-fall-through FIFO built from a register ring.

    Exposes the same ``din``/``we``/``writable`` and ``dout``/``re``/``readable``/``level``
    interface as ``migen.genlib.fifo.SyncFIFO`` but stores its entries in a register array instead
    of a ``Memory``.

    The entry at the consume pointer is driven combinationally onto ``dout``, giving genuine
    first-word-fall-through behaviour: ``dout`` is valid whenever ``readable`` is asserted and
    pulsing ``re`` advances the consume pointer (and therefore ``dout``) on the next clock edge.

    Parameters
    ----------
    width : int
        Width in bits of one entry.
    depth : int
        Number of entries (power of two).
    """

    def __init__(self, width, depth):
        if depth <= 0 or (depth & (depth - 1)) != 0:
            raise ValueError("RingFIFO depth must be a positive power of two.")
        self.width = width
        self.depth = depth

        self.din      = Signal(width, reset_less=True)
        self.we       = Signal()
        self.writable = Signal()
        self.dout     = Signal(width, reset_less=True)
        self.re       = Signal()
        self.readable = Signal()
        self.level    = Signal(max=depth + 1)

        # # #

        addr_bits = log2_int(depth)
        produce   = Signal(addr_bits)
        consume   = Signal(addr_bits)
        storage   = Array(Signal(width, reset_less=True, name_override=f"slot{i}")
                          for i in range(depth))

        do_write = Signal()
        do_read  = Signal()
        self.comb += [
            do_write.eq(self.we & self.writable),
            do_read.eq(self.re & self.readable),
            self.writable.eq(self.level != depth),
            self.readable.eq(self.level != 0),
            self.dout.eq(storage[consume]),
        ]

        self.sync += [
            If(do_write,
                storage[produce].eq(self.din),
                produce.eq(produce + 1),
            ),
            If(do_read,
                consume.eq(consume + 1),
            ),
            # Level update (simultaneous read/write keeps the count unchanged).
            If(do_write & ~do_read,
                self.level.eq(self.level + 1)
            ).Elif(do_read & ~do_write,
                self.level.eq(self.level - 1)
            ),
        ]
