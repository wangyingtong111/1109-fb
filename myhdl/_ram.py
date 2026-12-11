#  This file is part of the myhdl library, a Python package for using
#  Python as a Hardware Description Language.
#
#  Copyright (C) 2026 MyHDL contributors
#
#  The myhdl library is free software; you can redistribute it and/or
#  modify it under the terms of the GNU Lesser General Public License as
#  published by the Free Software Foundation; either version 2.1 of the
#  License, or (at your option) any later version.
#
#  This library is distributed in the hope that it will be useful, but
#  WITHOUT ANY WARRANTY; without even the implied warranty of
#  MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the GNU
#  Lesser General Public License for more details.
#
#  You should have received a copy of the GNU Lesser General Public
#  License along with this library; if not, write to the Free Software
#  Foundation, Inc., 59 Temple Place, Suite 330, Boston, MA 02111-1307 USA

"""Synchronous RAM with explicit read-acceptance and retained-edge state.

The classic MyHDL RAM pattern is a single clocked process with separate
write and read controls::

    @always(clk.posedge)
    def process():
        if we:
            mem[addr].next = wdata
        if re:
            rdata.next = mem[addr]

It has exactly the expected synchronous timing: a write is stored at the
rising edge and a read result is registered one edge later, while ``rdata``
keeps its previous value when ``re`` is low.  The limitation is observational:
when two displayed values are equal, the interface cannot tell whether the
value was produced by a real accepted read, by a same-cycle read/write
collision that returned the old word, or by a retained output during a
read-disabled window.

:func:`tracked_ram` is an opt-in building block that keeps the exact same
data-path timing and physical memory structure, and adds a small set of
fully synchronous qualification outputs.  Every extra state is a clocked
register (one accepted-read counter plus a few flags and a held source
address); there is no per-historical-read storage copy, no added latency on
the data path, and no stall that would reduce the throughput of independent
addresses.  Because all state is clocked, the generated Verilog contains no
inferred latches.

Read-during-write interpretation of a true same-address access (the block has
one shared address port, so ``we`` and ``re`` sampled together always address
the same word) is selected with ``read_mode``:

* ``READ_OLD`` (default): read-before-write.  A colliding read returns the
  word stored before the edge, i.e. the classic nonblocking-assignment
  behaviour (73 stays visible while 95 is written).
* ``READ_NEW``: write-first.  A colliding read returns ``wdata`` driven by the
  same edge (the new word, 95).

The qualification outputs are updated on the same rising edge as ``rdata`` and
are therefore directly correlated with the clock in a waveform:

``read_accept`` (bool)
    Registered acceptance strobe: ``re`` sampled at the most recent rising
    edge.  High in the cycle following an accepted read, low after an edge
    on which no read was accepted.

``read_status`` (2 bits)
    Encoded state of the current output slot:

    * ``STATUS_NONE`` (0): no accepted read has loaded the output yet;
    * ``STATUS_READ`` (1): the current ``rdata`` comes from a plain accepted
      read (``re`` high, ``we`` low at the accepting edge);
    * ``STATUS_COLLISION`` (2): the current ``rdata`` comes from an accepted
      read in the same cycle as a write to the shared address; the data value
      is interpreted according to ``read_mode``;
    * ``STATUS_HOLD`` (3): the latest edge accepted no read, so ``rdata`` and
      its identity are retained.

``read_seq`` (configurable width)
    One-based ordinal of the accepted read that produced the value currently
    on ``rdata``.  It increments once per accepted read and is held in
    read-disabled windows, so consecutive requests that return the same data
    still have distinct acceptance positions.  The signal width chosen by the
    caller bounds the sequence space; generated hardware wraps modulo
    ``2 ** width``.

``read_addr``
    Address sampled by the accepted read that produced the current ``rdata``.
    It stays at the true source address even when the live ``addr`` input
    changes while ``re`` is low (for example moving to the next address
    during a hold window).

``read_valid`` (bool)
    Sticky result qualification: set by the first accepted read and held
    thereafter, so the result and its qualification remain stable across
    arbitrarily many cycles without a new read.

``rw_collision`` (bool)
    Registered per-edge collision strobe: high when both ``we`` and ``re``
    are sampled high at the most recent edge, otherwise low.

The existing plain RAM blocks and their conversion interfaces
(``myhdl.test.conversion.toVerilog.test_ram``) are unchanged; this module only
adds the new opt-in component and its constants.
"""

from myhdl._Signal import Signal
from myhdl._intbv import intbv
from myhdl._always import always
from myhdl._block import block

#: Read-during-write mode: the colliding read returns the pre-write word.
READ_OLD = 0
#: Read-during-write mode: the colliding read returns the word being written.
READ_NEW = 1

#: ``read_status`` encoding: no accepted read has loaded the output yet.
STATUS_NONE = 0
#: ``read_status`` encoding: current data is from a plain accepted read.
STATUS_READ = 1
#: ``read_status`` encoding: current data is from a same-cycle read/write.
STATUS_COLLISION = 2
#: ``read_status`` encoding: no new read was accepted; data/state are held.
STATUS_HOLD = 3

_STATUS_WIDTH = 2


def make_tracked_ram_signals(width=8, depth=16, id_width=8):
    """Create the signal bundle used by :func:`tracked_ram`.

    The returned dictionary contains every port signal.  ``addr`` and
    ``read_addr`` are sized for ``depth`` words, ``rdata``/``wdata`` are
    ``width`` bits wide, and ``read_seq`` has ``id_width`` bits (the
    configured upper bound of the acceptance-position counter).  Callers may
    instead construct the signals explicitly to use custom widths or a
    :class:`~myhdl.modbv.modbv` counter for explicit wrap behaviour.
    """
    addr_width = max(1, (depth - 1).bit_length())
    return {
        "clk": Signal(bool(0)),
        "rst": Signal(bool(0)),
        "we": Signal(bool(0)),
        "re": Signal(bool(0)),
        "addr": Signal(intbv(0)[addr_width:]),
        "wdata": Signal(intbv(0)[width:]),
        "rdata": Signal(intbv(0)[width:]),
        "read_accept": Signal(bool(0)),
        "read_valid": Signal(bool(0)),
        "read_seq": Signal(intbv(0)[id_width:]),
        "read_addr": Signal(intbv(0)[addr_width:]),
        "rw_collision": Signal(bool(0)),
        "read_status": Signal(intbv(0)[_STATUS_WIDTH:]),
    }


@block
def tracked_ram(clk, rst, we, re, addr, wdata, rdata,
                read_accept, read_valid, read_seq, read_addr,
                rw_collision, read_status,
                depth=16, width=8, read_mode=READ_OLD):
    """Synchronous single-port RAM with accepted-read/collision/hold state.

    Args:
        clk: rising-edge clock.
        rst: synchronous active-high reset.  On a rising clock edge with
            ``rst`` high the data output and all qualification registers
            (including the accepted-read counter) are cleared; the memory
            contents are not affected.  This makes standalone simulation
            deterministic and defines the first valid read after recovery.
        we: write enable, sampled at ``clk.posedge``.
        re: read enable, sampled at ``clk.posedge``.  When low, ``rdata`` and
            the read identity state are retained.
        addr: shared read/write address (``depth`` words).
        wdata: data written when ``we`` is high.
        rdata: registered read data; same one-edge response timing as the
            classic synchronous RAM pattern.
        read_accept: registered acceptance strobe (``re`` at the latest edge).
        read_valid: sticky qualification of the current ``rdata`` slot.
        read_seq: one-based ordinal of the read producing ``rdata``.
        read_addr: source address of the read producing ``rdata`` (held).
        rw_collision: registered strobe for a same-edge ``we``+``re`` access.
        read_status: ``STATUS_NONE/READ/COLLISION/HOLD`` encoding.
        depth: number of memory words (used to size the internal memory).
        width: data width in bits (must match ``wdata``/``rdata``).
        read_mode: ``READ_OLD`` (default) or ``READ_NEW`` collision behaviour.

    Returns:
        The single clocked instantiator that implements the memory and all
        qualification registers.
    """
    if read_mode not in (READ_OLD, READ_NEW):
        raise ValueError("read_mode must be READ_OLD (%d) or READ_NEW (%d)"
                         % (READ_OLD, READ_NEW))

    mem = [Signal(intbv(0)[width:]) for _ in range(depth)]

    if read_mode == READ_NEW:
        @always(clk.posedge)
        def process():
            if rst:
                rdata.next = 0
                read_accept.next = 0
                read_valid.next = 0
                read_seq.next = 0
                read_addr.next = 0
                rw_collision.next = 0
                read_status.next = STATUS_NONE
            else:
                # The write is scheduled for this edge exactly as in the
                # classic RAM pattern; the memory itself keeps the new word.
                if we:
                    mem[int(addr)].next = wdata

                if re:
                    # A read is accepted at this edge.  All qualification
                    # registers are updated in the same edge as rdata.
                    read_accept.next = 1
                    read_valid.next = 1
                    read_seq.next = read_seq + 1
                    read_addr.next = addr

                    if we:
                        # True same-address read/write collision.  Write-first
                        # mode makes the read result the word driven this edge.
                        rw_collision.next = 1
                        read_status.next = STATUS_COLLISION
                        rdata.next = wdata
                    else:
                        rw_collision.next = 0
                        read_status.next = STATUS_READ
                        rdata.next = mem[int(addr)]
                else:
                    # No accepted read: pulse/state flags deassert while the
                    # data slot, sequence ordinal and source address retain.
                    read_accept.next = 0
                    rw_collision.next = 0
                    if read_valid:
                        read_status.next = STATUS_HOLD
                    else:
                        read_status.next = STATUS_NONE

        return process

    @always(clk.posedge)
    def process():
        if rst:
            rdata.next = 0
            read_accept.next = 0
            read_valid.next = 0
            read_seq.next = 0
            read_addr.next = 0
            rw_collision.next = 0
            read_status.next = STATUS_NONE
        else:
            # Write first in source order; with nonblocking semantics the
            # read below still observes the pre-edge stored word in OLD mode.
            if we:
                mem[int(addr)].next = wdata

            if re:
                # A read is accepted at this edge.
                read_accept.next = 1
                read_valid.next = 1
                read_seq.next = read_seq + 1
                read_addr.next = addr

                if we:
                    # True same-address read/write collision; read-before-write
                    # returns the old word (e.g. 73 while 95 is being written).
                    rw_collision.next = 1
                    read_status.next = STATUS_COLLISION
                else:
                    rw_collision.next = 0
                    read_status.next = STATUS_READ

                rdata.next = mem[int(addr)]
            else:
                # Read disabled for this edge: no new result is taken.  The
                # omitted assignments to rdata/read_seq/read_addr/read_valid
                # implement the stable hold window with clocked registers only.
                read_accept.next = 0
                rw_collision.next = 0
                if read_valid:
                    read_status.next = STATUS_HOLD
                else:
                    read_status.next = STATUS_NONE

    return process

