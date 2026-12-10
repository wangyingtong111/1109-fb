from __future__ import absolute_import
from __future__ import print_function

import math

from veriloggen import *
import veriloggen.types.ram as ram


STATE_FREE = 0
STATE_RECEIVING = 1
STATE_QUEUED = 2
STATE_OUTPUT = 3


class OutputItem(object):
    def __init__(self, row, col, data, present):
        self.row = row
        self.col = col
        self.data = data & 0xFFFFFFFF
        self.present = bool(present)

    def __eq__(self, other):
        return (self.row == other.row and self.col == other.col and
                self.data == other.data and self.present == other.present)

    def __repr__(self):
        state = "valid" if self.present else "missing"
        return "OutputItem(r=%d,c=%d,data=%d,%s)" % (
            self.row, self.col, self.data, state)


def expected_column_block(rows, cols, received):
    """Golden column-major output for one row-major block.

    ``received`` contains the samples actually received in row-major order.
    A short tail block leaves the remaining row-major coordinates missing.
    """
    expected = []
    for col in range(cols):
        for row in range(rows):
            index = row * cols + col
            if index < len(received) and received[index] is not None:
                expected.append(OutputItem(row, col, received[index], True))
            else:
                expected.append(OutputItem(row, col, 0, False))
    return expected


def mkRectBlockTransposer(data_width=32, dim_width=4,
                          max_rows=8, max_cols=8, block_capacity=2,
                          block_seq_width=8):
    if max_rows < 1 or max_cols < 1:
        raise ValueError("max_rows and max_cols must be positive")
    if block_capacity < 1:
        raise ValueError("block_capacity must be positive")
    if dim_width < max(max_rows, max_cols).bit_length():
        raise ValueError("dim_width is too small for the maximum dimensions")

    max_samples = max_rows * max_cols
    sample_index_width = max(1, (max_samples - 1).bit_length())
    sample_count_width = sample_index_width + 1
    memory_depth = block_capacity * max_samples
    memory_addr_width = max(1, math.ceil(math.log2(memory_depth)))
    slot_width = max(1, (block_capacity - 1).bit_length())
    queue_count_width = slot_width + 1

    m = Module("RectBlockTransposer")

    clk = m.Input("CLK")
    rst = m.Input("RST")

    in_data = m.Input("in_data", data_width)
    in_valid = m.Input("in_valid")
    in_ready = m.Output("in_ready")
    in_rows = m.Input("in_rows", dim_width)
    in_cols = m.Input("in_cols", dim_width)
    in_last = m.Input("in_last")

    out_data = m.Output("out_data", data_width)
    out_valid = m.Output("out_valid")
    out_ready = m.Input("out_ready")
    out_row = m.Output("out_row", dim_width)
    out_col = m.Output("out_col", dim_width)
    out_present = m.Output("out_present")
    out_last = m.Output("out_last")
    out_block_seq = m.Output("out_block_seq", block_seq_width)

    sample_ram = ram.AsyncRAM(
        m, "sample_ram", clk, data_width, memory_addr_width, numports=2)

    slot_state = m.Reg("slot_state", 2, block_capacity)
    slot_rows = m.Reg("slot_rows", dim_width, block_capacity)
    slot_cols = m.Reg("slot_cols", dim_width, block_capacity)
    slot_count = m.Reg("slot_count", sample_count_width, block_capacity)
    desc_queue = m.Reg("desc_queue", slot_width, block_capacity)

    q_head = m.Reg("q_head", slot_width, initval=0)
    q_tail = m.Reg("q_tail", slot_width, initval=0)
    q_count = m.Reg("q_count", queue_count_width, initval=0)

    in_active = m.Reg("in_active", initval=0)
    in_slot = m.Reg("in_slot", slot_width, initval=0)
    current_rows = m.Reg("current_rows", dim_width, initval=max_rows)
    current_cols = m.Reg("current_cols", dim_width, initval=max_cols)
    in_index = m.Reg("in_index", sample_index_width, initval=0)

    out_active = m.Reg("out_active", initval=0)
    out_slot = m.Reg("out_slot", slot_width, initval=0)
    out_rows = m.Reg("out_rows", dim_width, initval=max_rows)
    out_cols = m.Reg("out_cols", dim_width, initval=max_cols)
    out_count = m.Reg("out_count", sample_count_width, initval=0)
    out_row_cnt = m.Reg("out_row_cnt", dim_width, initval=0)
    out_col_cnt = m.Reg("out_col_cnt", dim_width, initval=0)
    out_addr_cnt = m.Reg("out_addr_cnt", sample_index_width, initval=0)
    block_seq = m.Reg("block_seq", block_seq_width, initval=0)

    free_exists = m.Wire("free_exists")
    free_slot = m.Wire("free_slot", slot_width)
    free_exists.assign(Ors(*[
        slot_state[index] == STATE_FREE for index in range(block_capacity)
    ]))

    alloc_expression = Int(block_capacity - 1, slot_width)
    for index in range(block_capacity - 1, -1, -1):
        alloc_expression = Mux(
            slot_state[index] == STATE_FREE,
            Int(index, slot_width),
            alloc_expression)
    free_slot.assign(alloc_expression)

    active_rows = Mux(in_active, current_rows, in_rows)
    active_cols = Mux(in_active, current_cols, in_cols)
    input_full_end = in_index == (active_rows * active_cols - 1)
    input_end = Ors(in_last, input_full_end)

    in_accept = Ands(in_valid, in_ready)
    in_ready.assign(Mux(in_active, Int(1), free_exists))

    write_slot = m.Wire("write_slot", slot_width)
    write_slot.assign(Mux(in_active, in_slot, free_slot))
    write_addr = m.Wire("write_addr", memory_addr_width)
    write_addr.assign(write_slot * Int(max_samples, memory_addr_width) + in_index)

    sample_ram.connect(0, write_addr, in_data, in_accept)

    out_accept = Ands(out_valid, out_ready)
    out_is_last = Ands(
        out_active,
        out_row_cnt == out_rows - 1,
        out_col_cnt == out_cols - 1)
    out_last.assign(out_is_last)
    out_valid.assign(out_active)
    out_row.assign(out_row_cnt)
    out_col.assign(out_col_cnt)
    out_block_seq.assign(block_seq)

    read_addr = m.Wire("read_addr", memory_addr_width)
    read_addr.assign(out_slot * Int(max_samples, memory_addr_width) + out_addr_cnt)
    sample_ram.connect(1, read_addr, Int(0, data_width), Int(0))

    sample_rdata = sample_ram.rdata(1)
    present_now = out_addr_cnt < out_count
    out_present.assign(present_now)
    out_data.assign(Mux(present_now, sample_rdata, Int(0, data_width)))

    q_enqueue = Ands(in_accept, input_end)
    q_dequeue_idle = Ands(Not(out_active), q_count > 0)
    q_dequeue_next = Ands(out_accept, out_is_last, q_count > 0)
    q_dequeue = Ors(q_dequeue_idle, q_dequeue_next)

    seq = Seq(m, "control_seq", clk, rst)

    array_reset = []
    for index in range(block_capacity):
        array_reset.append(slot_state[index](STATE_FREE))
        array_reset.append(slot_rows[index](Int(max_rows, dim_width)))
        array_reset.append(slot_cols[index](Int(max_cols, dim_width)))
        array_reset.append(slot_count[index](Int(0, sample_count_width)))

    seq.If(q_enqueue)(
        desc_queue[q_tail](write_slot),
        q_tail(Mux(q_tail == block_capacity - 1,
                   Int(0, slot_width), q_tail + 1)),
    )
    seq.If(q_dequeue)(
        q_head(Mux(q_head == block_capacity - 1,
                   Int(0, slot_width), q_head + 1)),
    )
    seq.If(Ands(q_enqueue, q_dequeue))(
        q_count(q_count),
    )
    seq.If(Ands(q_enqueue, Not(q_dequeue)))(
        q_count(q_count + 1),
    )
    seq.If(Ands(q_dequeue, Not(q_enqueue)))(
        q_count(q_count - 1),
    )

    seq.If(in_accept)(
        If(input_end)(
            in_active(0),
            in_index(0),
            slot_state[write_slot](STATE_QUEUED),
            slot_rows[write_slot](active_rows),
            slot_cols[write_slot](active_cols),
            slot_count[write_slot](in_index + Int(1, sample_count_width)),
        ).Else(
            in_index(in_index + 1),
            If(Not(in_active))(
                in_active(1),
                in_slot(free_slot),
                current_rows(in_rows),
                current_cols(in_cols),
                slot_state[free_slot](STATE_RECEIVING),
            ),
        ),
    )

    seq.If(q_dequeue)(
        out_active(1),
        out_slot(desc_queue[q_head]),
        out_rows(slot_rows[desc_queue[q_head]]),
        out_cols(slot_cols[desc_queue[q_head]]),
        out_count(slot_count[desc_queue[q_head]]),
        out_row_cnt(0),
        out_col_cnt(0),
        out_addr_cnt(0),
        slot_state[desc_queue[q_head]](STATE_OUTPUT),
        block_seq(block_seq + 1),
    )

    seq.If(out_accept)(
        If(Not(out_is_last))(
            If(out_row_cnt == out_rows - 1)(
                out_row_cnt(0),
                out_col_cnt(out_col_cnt + 1),
                out_addr_cnt(out_col_cnt + 1),
            ).Else(
                out_row_cnt(out_row_cnt + 1),
                out_addr_cnt(out_addr_cnt + out_cols),
            ),
        ).Else(
            slot_state[out_slot](STATE_FREE),
            If(q_count == 0)(
                out_active(0),
            ),
        ),
    )

    seq.make_always(reset=array_reset)

    return m


def run_generation():
    module = mkRectBlockTransposer()
    print(module.to_verilog())


if __name__ == "__main__":
    run_generation()
