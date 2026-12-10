"""Generate the acceptance waveforms for the phase detector.

Three scenarios are written to separate VCD files:

* ``wave_coincident.vcd`` - both edges arrive in the same sampling cycle;
* ``wave_alternating.vcd`` - edges on the two lines alternate in adjacent
  cycles, covering a forward and a reverse transaction;
* ``wave_timeout_then_pair.vcd`` - a one-sided timeout immediately followed by
  a normal coincident pair.
"""

from pathlib import Path

from amaranth.sim import Simulator, Period

from phase_detect import PhaseDetector


MAX_PHASE = 4
OUT_DIR = Path(__file__).resolve().parent.parent / "waveforms"


async def _levels(ctx, dut, entries):
    ctx.set(dut.ref_in, 0)
    ctx.set(dut.fb_in, 0)
    await ctx.tick()
    for ref, fb in entries:
        ctx.set(dut.ref_in, ref)
        ctx.set(dut.fb_in, fb)
        await ctx.tick()
    ctx.set(dut.ref_in, 0)
    ctx.set(dut.fb_in, 0)
    await ctx.tick()


def _write(name, entries):
    dut = PhaseDetector(max_phase=MAX_PHASE, fifo_depth=4)

    async def testbench(ctx):
        ctx.set(dut.max_phase, MAX_PHASE)
        await ctx.tick()
        await _levels(ctx, dut, entries)
        for _ in range(MAX_PHASE + 3):
            await ctx.tick()

    sim = Simulator(dut)
    sim.add_clock(Period(us=1))
    sim.add_testbench(testbench)
    OUT_DIR.mkdir(exist_ok=True)
    traces = [
        dut.ref_in, dut.fb_in, dut.ref_edge, dut.fb_edge,
        dut.debug_pending, dut.debug_pending_ref, dut.debug_pending_age,
        dut.push, dut.phase_value, dut.phase_reason,
        dut.r_rdy, dut.r_level, dut.overflow,
    ]
    with sim.write_vcd(str(OUT_DIR / name), traces=traces):
        sim.run()


def main():
    _write("wave_coincident.vcd", [(1, 1), (0, 0)])
    _write("wave_alternating.vcd", [(1, 0), (0, 1), (1, 0), (0, 0)])
    _write(
        "wave_timeout_then_pair.vcd",
        [(1, 0)] + [(0, 0)] * (MAX_PHASE + 2) + [(1, 1), (0, 0)],
    )
    print(f"waveforms written to {OUT_DIR}")


if __name__ == "__main__":
    main()

