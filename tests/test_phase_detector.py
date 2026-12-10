import gc
import sys
import warnings
from pathlib import Path

import pytest

from amaranth.sim import Period, Simulator

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from phase_detector import (  # noqa: E402
    Phase,
    Reason,
    PhaseDetector,
    acceptance_waveform_schedule,
    decode_phase_record,
)


def read_record(ctx, dut):
    return decode_phase_record(
        ctx.get(dut.out_record),
        gap_width=dut.gap_width,
        sequence_width=dut.sequence_width,
        phase_width=dut.phase_width,
        reason_width=dut.reason_width,
    )


async def drain_queue(ctx, dut, records):
    while ctx.get(dut.out_level) != 0:
        records.append(read_record(ctx, dut))
        ctx.set(dut.out_ready, 1)
        await ctx.tick()
        ctx.set(dut.out_ready, 0)


def run_schedule(ref_cycles, feedback_cycles, *, valid_interval=3,
                 output_depth=8, sequence_width=8, horizon=None,
                 vcd_path=None):
    dut = PhaseDetector(
        valid_interval=valid_interval,
        output_depth=output_depth,
        sequence_width=sequence_width,
    )
    simulator = Simulator(dut)
    simulator.add_clock(Period(MHz=1))
    records = []

    if horizon is None:
        last_event = max(max(ref_cycles, default=-1),
                         max(feedback_cycles, default=-1))
        horizon = last_event + valid_interval + 5

    async def testbench(ctx):
        ctx.set(dut.out_ready, 0)
        for cycle in range(horizon):
            ctx.set(dut.ref, int(cycle in ref_cycles))
            ctx.set(dut.feedback, int(cycle in feedback_cycles))
            await ctx.tick()
        await drain_queue(ctx, dut, records)
        dut.sim_status = {
            "overflow": ctx.get(dut.overflow),
            "out_level": ctx.get(dut.out_level),
        }

    traces = [
        dut.ref,
        dut.feedback,
        dut.out_valid,
        dut.out_ready,
        dut.out_level,
        dut.out_phase,
        dut.out_reason,
        dut.out_gap,
        dut.out_sequence,
    ]
    simulator.add_testbench(testbench)
    if vcd_path is not None:
        with simulator.write_vcd(str(vcd_path), traces=traces):
            simulator.run()
    else:
        simulator.run()
    return dut, records


@pytest.mark.parametrize(
    ("ref_cycles", "feedback_cycles", "phase", "reason", "gap", "window"),
    [
        ({0}, {0}, Phase.COINCIDENT, Reason.SAME_SAMPLE, 0, 4),
        ({0}, {2}, Phase.REFERENCE_FIRST, Reason.WITHIN_WINDOW, 2, 4),
        ({2}, {0}, Phase.FEEDBACK_FIRST, Reason.WITHIN_WINDOW, 2, 4),
        ({0}, {4}, Phase.REFERENCE_FIRST, Reason.AT_WINDOW_LIMIT, 4, 4),
        ({4}, {0}, Phase.FEEDBACK_FIRST, Reason.AT_WINDOW_LIMIT, 4, 4),
    ],
)
def test_three_phase_results_are_distinct(
        ref_cycles, feedback_cycles, phase, reason, gap, window):
    _, records = run_schedule(
        ref_cycles, feedback_cycles, valid_interval=window)

    assert records == [{
        "phase": phase,
        "reason": reason,
        "gap": gap,
        "sequence": 0,
    }]


def test_required_acceptance_waveform(tmp_path):
    ref_cycles, feedback_cycles = acceptance_waveform_schedule()
    vcd_path = tmp_path / "phase_acceptance.vcd"

    dut, records = run_schedule(
        ref_cycles, feedback_cycles,
        valid_interval=3, output_depth=8, vcd_path=vcd_path)

    assert records == [
        {"phase": Phase.COINCIDENT, "reason": Reason.SAME_SAMPLE,
         "gap": 0, "sequence": 0},
        {"phase": Phase.REFERENCE_FIRST, "reason": Reason.WITHIN_WINDOW,
         "gap": 1, "sequence": 1},
        {"phase": Phase.FEEDBACK_FIRST, "reason": Reason.WITHIN_WINDOW,
         "gap": 1, "sequence": 2},
        {"phase": Phase.REFERENCE_MISSING, "reason":
         Reason.REFERENCE_TIMEOUT, "gap": 3, "sequence": 3},
        {"phase": Phase.REFERENCE_FIRST, "reason": Reason.WITHIN_WINDOW,
         "gap": 1, "sequence": 4},
    ]
    assert dut.sim_status["overflow"] == 0
    assert dut.sim_status["out_level"] == 0
    assert vcd_path.exists() and vcd_path.stat().st_size > 0


def test_missing_reference_then_reverse_match_are_two_reports():
    _, records = run_schedule(
        {0, 6}, {5}, valid_interval=3, output_depth=8)

    assert records == [
        {"phase": Phase.REFERENCE_MISSING,
         "reason": Reason.REFERENCE_TIMEOUT,
         "gap": 3, "sequence": 0},
        {"phase": Phase.FEEDBACK_FIRST,
         "reason": Reason.WITHIN_WINDOW,
         "gap": 1, "sequence": 1},
    ]


def test_expired_edge_is_not_reused_for_later_event():
    _, records = run_schedule(
        {0}, {5}, valid_interval=4, output_depth=8)

    assert [record["phase"] for record in records] == [
        Phase.REFERENCE_MISSING,
        Phase.FEEDBACK_MISSING,
    ]
    assert records[0]["reason"] == Reason.REFERENCE_TIMEOUT
    assert records[0]["gap"] == 4
    assert records[1]["reason"] == Reason.FEEDBACK_TIMEOUT
    assert records[1]["gap"] == 4


def test_stopped_reader_preserves_equal_interval_records_in_order():
    dut = PhaseDetector(
        valid_interval=3, output_depth=4, sequence_width=8)
    simulator = Simulator(dut)
    simulator.add_clock(Period(MHz=1))

    ref_cycles = {0, 4, 8, 12}
    feedback_cycles = {2, 6, 10, 14}
    head_when_stopped = []
    drained = []

    async def testbench(ctx):
        ctx.set(dut.out_ready, 0)
        for cycle in range(18):
            ctx.set(dut.ref, int(cycle in ref_cycles))
            ctx.set(dut.feedback, int(cycle in feedback_cycles))
            await ctx.tick()

        assert ctx.get(dut.out_valid) == 1
        assert ctx.get(dut.out_level) == 4
        assert ctx.get(dut.output_full) == 1

        head_when_stopped.append(read_record(ctx, dut))
        for _ in range(3):
            await ctx.tick()
        head_when_stopped.append(read_record(ctx, dut))
        assert ctx.get(dut.out_level) == 4
        assert ctx.get(dut.out_valid) == 1

        for expected_sequence in range(4):
            record = read_record(ctx, dut)
            assert record["sequence"] == expected_sequence
            assert record["phase"] == Phase.REFERENCE_FIRST
            assert record["reason"] == Reason.WITHIN_WINDOW
            assert record["gap"] == 2
            drained.append(record)
            ctx.set(dut.out_ready, 1)
            await ctx.tick()
            ctx.set(dut.out_ready, 0)

        assert ctx.get(dut.out_level) == 0
        assert ctx.get(dut.out_valid) == 0

    simulator.add_testbench(testbench)
    simulator.run()

    assert head_when_stopped[0] == head_when_stopped[1]
    assert [record["sequence"] for record in drained] == [0, 1, 2, 3]
    assert len({record["sequence"] for record in drained}) == 4


def test_fixed_queue_parameters_and_packed_width():
    dut = PhaseDetector(valid_interval=16, output_depth=4,
                        sequence_width=8)
    Simulator(dut)
    assert dut.gap_width == 5
    assert dut.record_width == 3 + 3 + 5 + 8
    assert dut.output_fifo.depth == 4

    for kwargs in (
        {"valid_interval": -1},
        {"output_depth": 0},
    ):
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            with pytest.raises(ValueError):
                PhaseDetector(**kwargs)
            gc.collect()


def test_continuous_adjacent_alternation_has_no_extra_wait():
    ref_cycles = {0, 2, 4, 6}
    feedback_cycles = {1, 3, 5, 7}

    _, records = run_schedule(
        ref_cycles, feedback_cycles,
        valid_interval=8, output_depth=8)

    assert records == [
        {"phase": Phase.REFERENCE_FIRST,
         "reason": Reason.WITHIN_WINDOW, "gap": 1, "sequence": index}
        for index in range(4)
    ]


def test_fixed_queue_retains_first_entries_and_reports_overflow():
    ref_cycles = {0, 4, 8, 12, 16}
    feedback_cycles = {1, 5, 9, 13, 17}

    dut, records = run_schedule(
        ref_cycles, feedback_cycles,
        valid_interval=8, output_depth=4)

    assert dut.sim_status["overflow"] == 1
    assert [record["sequence"] for record in records] == [0, 1, 2, 3]
    assert all(
        record["phase"] == Phase.REFERENCE_FIRST
        and record["gap"] == 1
        for record in records
    )
