from __future__ import absolute_import
from __future__ import print_function

import math

import veriloggen.core.vtypes as vtypes
from veriloggen.core.module import Module
from veriloggen.seq.seq import Seq


# engine states
_IDLE = 0
_RUN = 1
_DONE = 2
_ERROR = 3


def mkMemmoveDefinition(name, datawidth=32, addrwidth=10, fifo_depth=8):
    """Overlap-safe block-move engine with an elastic FIFO.

    The engine owns two independent synchronous-RAM master ports (one read
    port and one write port) so it can be attached to a dual-port RAM.  The
    transfer direction (ascending / descending) is locked when ``start`` is
    accepted, which keeps overlapping and identical source/destination ranges
    equivalent to a software ``memmove``.
    """
    ptr_width = int(math.log(fifo_depth, 2))
    ptr_mask = fifo_depth - 1

    m = Module(name)
    clk = m.Input('CLK')
    rst = m.Input('RST')

    start = m.Input('start')
    pause = m.Input('pause')
    src_addr = m.Input('src_addr', addrwidth)
    dst_addr = m.Input('dst_addr', addrwidth)
    length = m.Input('length', addrwidth + 1)
    mem_size = m.Input('mem_size', addrwidth + 1)

    busy = m.Output('busy')
    done = m.Output('done')
    error = m.Output('error')
    progress = m.Output('progress', addrwidth + 1)

    # read-port master (synchronous read, data valid one cycle after ren)
    raddr = m.Output('raddr', addrwidth)
    ren = m.Output('ren')
    rdata = m.Input('rdata', datawidth)

    # write-port master
    waddr = m.Output('waddr', addrwidth)
    wen = m.Output('wen')
    wdata = m.Output('wdata', datawidth)

    # -------------------------------------------------------------------
    # locked configuration / control registers
    # -------------------------------------------------------------------
    rstate = m.Reg('rstate', 2, initval=_IDLE)
    wstate = m.Reg('wstate', 2, initval=_IDLE)

    r_cur = m.Reg('r_cur', addrwidth, initval=0)
    w_cur = m.Reg('w_cur', addrwidth, initval=0)
    r_left = m.Reg('r_left', addrwidth + 1, initval=0)
    w_left = m.Reg('w_left', addrwidth + 1, initval=0)
    written = m.Reg('written', addrwidth + 1, initval=0)
    direction = m.Reg('direction', initval=0)
    done_reg = m.Reg('done_reg', initval=0)
    error_reg = m.Reg('error_reg', initval=0)

    # -------------------------------------------------------------------
    # first-word-fall-through elastic FIFO, depth is a power of two
    # -------------------------------------------------------------------
    fifo_mem = m.Reg('fifo_mem', datawidth, fifo_depth)
    head = m.Reg('head', ptr_width, initval=0)
    tail = m.Reg('tail', ptr_width, initval=0)
    count = m.Reg('count', ptr_width + 1, initval=0)
    out_data = m.Reg('out_data', datawidth, initval=0)
    out_valid = m.Reg('out_valid', initval=0)

    fifo_full = m.Wire('fifo_full')
    fifo_empty = m.Wire('fifo_empty')
    fifo_full.assign(count == fifo_depth)
    fifo_empty.assign(count == 0)

    # -------------------------------------------------------------------
    # boundary check, evaluated once as the command is accepted
    # -------------------------------------------------------------------
    src_last = m.Wire('src_last', addrwidth + 1)
    dst_last = m.Wire('dst_last', addrwidth + 1)
    range_bad = m.Wire('range_bad')
    src_last.assign(vtypes.Int(0, 1) + src_addr + length)
    dst_last.assign(vtypes.Int(0, 1) + dst_addr + length)
    range_bad.assign(vtypes.Ors(
        src_last > mem_size,
        dst_last > mem_size,
    ))

    # descending is required when the destination starts inside the source
    # window and ahead of the source start
    go_backward = m.Wire('go_backward')
    go_backward.assign(vtypes.Ands(
        dst_addr > src_addr,
        vtypes.Int(0, 1) + dst_addr <
        vtypes.Int(0, 1) + src_addr + length,
    ))

    busy_wire = m.Wire('busy_wire')
    busy_wire.assign(vtypes.Ors(rstate != _IDLE, wstate != _IDLE))
    busy.assign(busy_wire)
    done.assign(done_reg)
    error.assign(error_reg)
    progress.assign(written)

    # -------------------------------------------------------------------
    # FIFO storage / pointers (independent of the two FSMs)
    # -------------------------------------------------------------------
    enq = m.Wire('enq')
    deq = m.Wire('deq')

    fifo_seq = Seq(m, 'fifo_seq', clk, rst)

    fifo_seq.If(enq)(
        fifo_mem[head](rdata)
    )

    # pointer / occupancy updates, including simultaneous enqueue+dequeue
    fifo_seq.If(vtypes.Ands(enq, vtypes.Not(deq)))(
        head(vtypes.And(head + 1, ptr_mask)),
        count.inc(),
    ).Elif(vtypes.Ands(deq, vtypes.Not(enq)))(
        tail(vtypes.And(tail + 1, ptr_mask)),
        count.dec(),
    ).Elif(vtypes.Ands(enq, deq))(
        head(vtypes.And(head + 1, ptr_mask)),
        tail(vtypes.And(tail + 1, ptr_mask)),
    )

    # first-word-fall-through output register
    next_tail = m.TmpWire(ptr_width, prefix='next_tail')
    next_tail.assign(vtypes.And(vtypes.Plus(tail, 1), ptr_mask))

    # empty -> first word lands directly in the output register
    fifo_seq.If(vtypes.Ands(vtypes.Not(out_valid), enq))(
        out_data(rdata),
        out_valid(1),
    ).Elif(vtypes.Ands(out_valid, deq, enq, count == 1))(
        # the FIFO drains completely but a new word arrives this same edge
        out_data(rdata),
    ).Elif(vtypes.Ands(out_valid, deq, count > 1))(
        # advance to the new oldest stored word
        out_data(fifo_mem[next_tail]),
    ).Elif(vtypes.Ands(out_valid, deq, count == 1, vtypes.Not(enq)))(
        out_valid(0),
    )

    # -------------------------------------------------------------------
    # reader FSM
    # -------------------------------------------------------------------
    # a read request is accepted only while running, not paused, and the
    # FIFO still has room for the word that comes back next cycle
    read_fire = m.Wire('read_fire')
    read_fire.assign(vtypes.Ands(
        rstate == _RUN,
        vtypes.Not(pause),
        vtypes.Not(fifo_full),
        r_left > 0,
    ))
    raddr.assign(r_cur)
    ren.assign(read_fire)
    # the synchronous RAM returns the requested word on the following edge;
    # delay the read strobe by one cycle so enq is exactly aligned with the
    # returned rdata.  This keeps the final word valid even after the reader
    # FSM has left RUN and lets an in-flight word settle while paused.
    rvalid_q = m.Reg('rvalid_q', initval=0)
    enq.assign(rvalid_q)

    read_seq = Seq(m, 'read_seq', clk, rst)

    # register every strobe that actually reaches the RAM, including the one
    # issued on the edge where the FSM transitions into DONE
    read_seq.If(vtypes.Ands(rstate == _IDLE, start, vtypes.Not(busy_wire)))(
        rvalid_q(0),
    ).Else(
        rvalid_q(read_fire),
    )

    read_seq.If(vtypes.Ands(rstate == _IDLE, start, vtypes.Not(busy_wire)))(
        done_reg(0),
        error_reg(0),
        written(0),
        head(0),
        tail(0),
        count(0),
        out_valid(0),
        rvalid_q(0),
        direction(go_backward),
        vtypes.If(vtypes.Ors(length == 0, vtypes.Not(range_bad)))(
            vtypes.If(go_backward)(
                r_cur(src_addr + length - 1)
            ).Else(
                r_cur(src_addr)
            ),
            r_left(length),
            vtypes.If(length > 0)(
                rstate(_RUN),
            )
        ).Else(
            rstate(_ERROR),
            error_reg(1),
        )
    ).Elif(vtypes.Ands(rstate == _RUN, read_fire))(
        r_left.dec(),
        vtypes.If(direction)(
            r_cur(r_cur - 1)
        ).Else(
            r_cur.inc()
        ),
        # the last request has just been issued; its word returns next edge
        vtypes.If(r_left == 1)(
            rstate(_DONE)
        )
    ).Elif(vtypes.Ands(rstate == _DONE, vtypes.Not(rvalid_q)))(
        # rvalid_q is still high on the edge the final word is enqueued;
        # the reader goes idle only after it has been committed
        vtypes.If(vtypes.Not(read_fire))(
            rstate(_IDLE)
        )
    ).Elif(vtypes.Ands(rstate == _ERROR, wstate == _IDLE))(
        rstate(_IDLE)
    )

    # -------------------------------------------------------------------
    # writer FSM
    # -------------------------------------------------------------------
    write_fire = m.Wire('write_fire')
    write_fire.assign(vtypes.Ands(
        wstate == _RUN,
        vtypes.Not(pause),
        out_valid,
        w_left > 0,
    ))
    deq.assign(write_fire)
    wen.assign(write_fire)
    waddr.assign(w_cur)
    wdata.assign(out_data)

    write_seq = Seq(m, 'write_seq', clk, rst)

    write_seq.If(vtypes.Ands(wstate == _IDLE,
                             start, vtypes.Not(busy_wire),
                             length > 0, vtypes.Not(range_bad)))(
        vtypes.If(go_backward)(
            w_cur(dst_addr + length - 1)
        ).Else(
            w_cur(dst_addr)
        ),
        w_left(length),
        wstate(_RUN),
    ).Elif(vtypes.Ands(wstate == _RUN, write_fire))(
        w_left.dec(),
        written.inc(),
        vtypes.If(direction)(
            w_cur(w_cur - 1)
        ).Else(
            w_cur.inc()
        ),
        vtypes.If(w_left == 1)(
            wstate(_DONE),
            done_reg(1),
        )
    ).Elif(vtypes.Ands(wstate == _DONE, rstate == _IDLE))(
        wstate(_IDLE)
    )

    return m
