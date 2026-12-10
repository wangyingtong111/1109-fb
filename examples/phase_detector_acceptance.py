"""Run the required PhaseDetector acceptance waveform.

Usage:

    .venv\\Scripts\\python.exe examples\\phase_detector_acceptance.py

The default VCD is written to ``phase_acceptance.vcd`` in the repository root.
The stimulus exercises same-cycle arrival, adjacent alternating ordering,
a reference-only deadline, and a normal pair immediately after that expiry.
"""

import sys
from pathlib import Path

from amaranth.sim import Period, Simulator

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from phase_detector import (  # noqa: E402
    Phase,
    PhaseDetector,
    Reason,
    acceptance_waveform_schedule,
    decode_phase_record,
)


EXPECTED = [
    {"phase": Phase.COINCIDENT, "reason": Reason.SAME_SAMPLE,
     "gap": 0, "sequence": 0},
    {"phase": Phase.REFERENCE_FIRST, "reason": Reason.WITHIN_WINDOW,
     "gap": 1, "sequence": 1},
    {"phase": Phase.FEEDBACK_FIRST, "reason": Reason.WITHIN_WINDOW,
     "gap": 1, "sequence": 2},
    {"phase": Phase.REFERENCE_MISSING, "reason": Reason.REFERENCE_TIMEOUT,
     "gap": 3, "sequence": 3},
    {"phase": Phase.REFERENCE_FIRST, "reason": Reason.WITHIN_WINDOW,
     "gap": 1, "sequence": 4},
]


async def run_testbench(ctx, dut, ref_cycles, feedback_cycles, records):
    horizon = max(max(ref_cycles), max(feedback_cycles)) + 8
    ctx.set(dut.out_ready, 0)

    print("cycle  ref  feedback  stimulus")
    for cycle in range(horizon):
        ref_value = int(cycle in ref_cycles)
        feedback_value = int(cycle in feedback_cycles)
        ctx.set(dut.ref, ref_value)
        ctx.set(dut.feedback, feedback_value)
        events = []
        if ref_value:
            events.append("reference rising edge")
        if feedback_value:
            events.append("feedback rising edge")
        print(f"{cycle:5d}  {ref_value:3d}  {feedback_value:8d}  "
              + ", ".join(events))
        await ctx.tick()

    while ctx.get(dut.out_level) != 0:
        record = decode_phase_record(
            ctx.get(dut.out_record),
            gap_width=dut.gap_width,
            sequence_width=dut.sequence_width,
            phase_width=dut.phase_width,
            reason_width=dut.reason_width,
        )
        records.append(record)
        print(
            f"report seq={record['sequence']} "
            f"phase={record['phase'].name} "
            f"reason={record['reason'].name} gap={record['gap']}"
        )
        ctx.set(dut.out_ready, 1)
        await ctx.tick()
        ctx.set(dut.out_ready, 0)

    assert records == EXPECTED, records
    assert ctx.get(dut.overflow) == 0
    print("acceptance waveform passed")


def main():
    vcd_path = Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT / "phase_acceptance.vcd"
    ref_cycles, feedback_cycles = acceptance_waveform_schedule()
    dut = PhaseDetector(valid_interval=3, output_depth=8)
    simulator = Simulator(dut)
    simulator.add_clock(Period(MHz=1))
    records = []

    async def testbench(ctx):
        await run_testbench(
            ctx, dut, ref_cycles, feedback_cycles, records)

    simulator.add_testbench(testbench)
    traces = [
        dut.ref,
        dut.feedback,
        dut.out_valid,
        dut.out_ready,
        dut.out_record,
        dut.out_phase,
        dut.out_reason,
        dut.out_gap,
        dut.out_sequence,
        dut.out_level,
        dut.overflow,
    ]
    with simulator.write_vcd(str(vcd_path), traces=traces):
        simulator.run()
    print(f"wrote {vcd_path}")


if __name__ == "__main__":
    main()
