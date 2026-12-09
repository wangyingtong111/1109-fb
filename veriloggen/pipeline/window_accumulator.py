from __future__ import absolute_import
from __future__ import print_function

from veriloggen.core import vtypes
from veriloggen.core.module import Module
from veriloggen.seq.seq import Seq


def _width_for_max(value):
    return max(1, int(value).bit_length())


class VariableWindowAccumulator(object):
    """Synthesizable variable-length sliding-window sum generator.

    The history stores only accepted samples.  Empty ``sample_valid`` cycles
    never shift the history.  A window change is evaluated with the window
    value present in the same cycle as an accepted sample, and every queued
    result carries the window actually used for that acceptance.

    The output side has a small bounded FIFO so a downstream receiver can
    pause without changing the sample history.  ``round_clear`` starts a new
    accumulation round while retaining records that have not yet been read;
    each record carries its round identifier.  ``rst`` is the global reset and
    clears the output FIFO as well as all accounting state.
    """

    def __init__(self, name="variable_window_accumulator",
                 data_width=8, max_window=8, sum_width=None,
                 window_width=None, sequence_width=16, cycle_width=16,
                 round_width=4, output_depth=16):
        if data_width <= 0:
            raise ValueError("data_width must be positive")
        if max_window <= 0:
            raise ValueError("max_window must be positive")
        if output_depth <= 0:
            raise ValueError("output_depth must be positive")
        if sequence_width <= 0 or cycle_width <= 0 or round_width <= 0:
            raise ValueError("counter widths must be positive")

        self.name = name
        self.data_width = int(data_width)
        self.max_window = int(max_window)
        self.window_width = int(window_width) if window_width is not None else _width_for_max(max_window)
        self.max_sum_width = self.data_width + self.window_width
        self.sum_width = int(sum_width) if sum_width is not None else self.max_sum_width
        self.sequence_width = int(sequence_width)
        self.cycle_width = int(cycle_width)
        self.round_width = int(round_width)
        self.output_depth = int(output_depth)
        self.pointer_width = max(1, (self.output_depth - 1).bit_length())
        self.fifo_count_width = (self.output_depth + 1).bit_length()

    def build(self):
        m = Module(self.name)

        clk = m.Input("clk")
        rst = m.Input("rst")
        sample = m.Input("sample", self.data_width)
        sample_valid = m.Input("sample_valid")
        window = m.Input("window", self.window_width)
        round_clear = m.Input("round_clear")
        output_ready = m.Input("output_ready")

        sample_ready = m.Output("sample_ready")
        output_valid = m.Output("output_valid")
        output_value = m.Output("output_value", self.sum_width)
        output_window = m.Output("output_window", self.window_width)
        output_sequence = m.Output("output_sequence", self.sequence_width)
        output_round = m.Output("output_round", self.round_width)

        accepted_count = m.OutputReg("accepted_count", self.sequence_width, initval=0)
        cycle_count = m.OutputReg("cycle_count", self.cycle_width, initval=0)
        history_count = m.OutputReg("history_count", self.window_width, initval=0)
        round_id = m.OutputReg("round_id", self.round_width, initval=0)
        active_window = m.OutputReg("active_window", self.window_width, initval=1)
        overflow = m.OutputReg("overflow", 1, initval=0)
        fifo_count = m.OutputReg("fifo_count", self.fifo_count_width, initval=0)

        history = [
            m.Reg("history_sample_%02d" % index, self.data_width, initval=0)
            for index in range(self.max_window)
        ]

        result_value = m.Reg("result_value", self.sum_width, dims=self.output_depth)
        result_window = m.Reg("result_window", self.window_width, dims=self.output_depth)
        result_sequence = m.Reg("result_sequence", self.sequence_width, dims=self.output_depth)
        result_round = m.Reg("result_round", self.round_width, dims=self.output_depth)
        write_pointer = m.Reg("result_write_pointer", self.pointer_width, initval=0)
        read_pointer = m.Reg("result_read_pointer", self.pointer_width, initval=0)

        full = fifo_count == self.output_depth
        pop = vtypes.And(output_ready, fifo_count > 0)
        input_can_accept = vtypes.Not(vtypes.And(full, vtypes.Not(output_ready)))
        m.Assign(sample_ready(input_can_accept))
        accept = vtypes.And(sample_valid, sample_ready)

        window_is_zero = window == 0
        window_too_large = window > self.max_window
        effective_window = vtypes.Cond(
            window_is_zero,
            vtypes.Int(1, self.window_width),
            vtypes.Cond(window_too_large,
                        vtypes.Int(self.max_window, self.window_width),
                        window),
        )

        history_window_sum = sample
        for age in range(self.max_window - 1):
            include_age = effective_window > (age + 1)
            history_window_sum = history_window_sum + vtypes.Cond(
                include_age,
                history[age],
                vtypes.Int(0, self.data_width),
            )
        next_sum = vtypes.Cond(round_clear, sample, history_window_sum)

        new_round = round_clear
        next_round_id = vtypes.Cond(
            new_round,
            round_id + vtypes.Int(1, self.round_width),
            round_id,
        )
        record_round = next_round_id
        record_sequence = vtypes.Cond(
            new_round,
            vtypes.Int(1, self.sequence_width),
            accepted_count + vtypes.Int(1, self.sequence_width),
        )

        next_accepted_count = vtypes.Cond(
            new_round,
            vtypes.Cond(accept, vtypes.Int(1, self.sequence_width),
                        vtypes.Int(0, self.sequence_width)),
            accepted_count + vtypes.Cond(
                accept, vtypes.Int(1, self.sequence_width),
                vtypes.Int(0, self.sequence_width)),
        )

        history_full = history_count >= self.max_window
        next_history_count = vtypes.Cond(
            new_round,
            vtypes.Cond(accept, vtypes.Int(1, self.window_width),
                        vtypes.Int(0, self.window_width)),
            vtypes.Cond(
                accept,
                vtypes.Cond(history_full, history_count,
                            history_count + vtypes.Int(1, self.window_width)),
                history_count,
            ),
        )

        push_record = vtypes.And(accept, vtypes.Or(vtypes.Not(full), pop))
        next_fifo_count = vtypes.Cond(
            push_record,
            vtypes.Cond(pop, fifo_count,
                        fifo_count + vtypes.Int(1, self.fifo_count_width)),
            vtypes.Cond(pop,
                        fifo_count - vtypes.Int(1, self.fifo_count_width),
                        fifo_count),
        )
        next_write_pointer = vtypes.Cond(
            write_pointer == self.output_depth - 1,
            vtypes.Int(0, self.pointer_width),
            write_pointer + vtypes.Int(1, self.pointer_width),
        )
        next_read_pointer = vtypes.Cond(
            read_pointer == self.output_depth - 1,
            vtypes.Int(0, self.pointer_width),
            read_pointer + vtypes.Int(1, self.pointer_width),
        )

        m.Assign(output_valid(fifo_count > 0))
        m.Assign(output_value(result_value[read_pointer]))
        m.Assign(output_window(result_window[read_pointer]))
        m.Assign(output_sequence(result_sequence[read_pointer]))
        m.Assign(output_round(result_round[read_pointer]))

        sum_check_width = self.max_sum_width
        sum_check = m.Wire("window_sum_check", sum_check_width)
        m.Assign(sum_check(next_sum))
        sum_overflow = sum_check > vtypes.Int(
            (1 << self.sum_width) - 1, self.sum_width
        )

        seq = Seq(m, self.name + "_seq", clk, rst, nohook=True)

        seq.add(cycle_count(cycle_count + vtypes.Int(1, self.cycle_width)))
        seq.add(active_window(effective_window))
        seq.add(round_id(next_round_id))
        seq.add(accepted_count(next_accepted_count))
        seq.add(history_count(next_history_count))
        seq.add(fifo_count(next_fifo_count))
        seq.add(write_pointer(next_write_pointer), cond=push_record)
        seq.add(read_pointer(next_read_pointer), cond=pop)

        seq.add(history[0](sample), cond=accept)
        for age in range(1, self.max_window):
            seq.add(history[age](history[age - 1]),
                    cond=vtypes.And(accept, vtypes.Not(new_round)))
            seq.add(history[age](vtypes.Int(0, self.data_width)),
                    cond=vtypes.And(accept, new_round))

        seq.add(result_value[write_pointer](next_sum), cond=push_record)
        seq.add(result_window[write_pointer](effective_window), cond=push_record)
        seq.add(result_sequence[write_pointer](record_sequence), cond=push_record)
        seq.add(result_round[write_pointer](record_round), cond=push_record)

        queue_overflow = vtypes.And(
            vtypes.And(accept, full), vtypes.Not(pop)
        )
        sum_overflow_set = vtypes.And(push_record, sum_overflow)
        overflow_set = vtypes.Or(queue_overflow, sum_overflow_set)
        seq.add(overflow(vtypes.Int(1, 1)), cond=overflow_set)

        seq.make_always()
        return m

    def to_verilog(self):
        return self.build().to_verilog()


def mk_variable_window_accumulator(*args, **kwargs):
    return VariableWindowAccumulator(*args, **kwargs).build()


def to_verilog(*args, **kwargs):
    return mk_variable_window_accumulator(*args, **kwargs).to_verilog()
