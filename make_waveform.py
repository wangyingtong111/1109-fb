"""Run the acceptance scenarios in the Python simulator and dump a waveform.

Generates ``build/dual_byte_write_ram.vcd`` showing, on the same clock edge,
the two writers, the collision arbitration, and both read-port views
(pre-write ``r_old_data`` vs. visible ``r_new_data``).
"""

import os

from amaranth.sim import Simulator, Period

from dual_byte_write_ram import DualByteWriteRAM
from test_dual_byte_write_ram import (
    WIDTH, GRAN, init_pattern, replace_byte, set_idle,
)


def main():
    depth = 7
    init = [init_pattern(row) for row in range(depth)]
    dut = DualByteWriteRAM(width=WIDTH, depth=depth, granularity=GRAN,
                           init=init)

    async def testbench(ctx):
        set_idle(ctx, dut)
        await ctx.tick()

        # Stable read on the collision row before the conflicting writes.
        ctx.set(dut.r_old_addr, 3)
        ctx.set(dut.r_new_addr, 3)
        ctx.set(dut.r_old_en, 1)
        ctx.set(dut.r_new_en, 1)
        await ctx.tick()

        # Same-row, single overlapping byte (lane 2): init / a / b distinct.
        ctx.set(dut.w_a_addr, 3)
        ctx.set(dut.w_a_data, replace_byte(0, 2, 0xA0))
        ctx.set(dut.w_a_en, 0b0100)
        ctx.set(dut.w_b_addr, 3)
        ctx.set(dut.w_b_data, replace_byte(0, 2, 0xB5))
        ctx.set(dut.w_b_en, 0b0100)
        await ctx.tick()
        print(f"collision row3: r_old=0x{ctx.get(dut.r_old_data):08x} "
              f"r_new=0x{ctx.get(dut.r_new_data):08x} (b wins lane 2)")

        # Fully separated, adjacent-row writes in a single cycle.
        ctx.set(dut.w_a_addr, 1)
        ctx.set(dut.w_a_data, replace_byte(0, 1, 0x51))
        ctx.set(dut.w_a_en, 0b0010)
        ctx.set(dut.w_b_addr, 2)
        ctx.set(dut.w_b_data, replace_byte(0, 2, 0x62))
        ctx.set(dut.w_b_en, 0b0100)
        ctx.set(dut.r_old_addr, 1)
        ctx.set(dut.r_new_addr, 1)
        await ctx.tick()
        print(f"separate row1: r_new=0x{ctx.get(dut.r_new_data):08x} "
              f"(only a's byte changed; no merge)")

        set_idle(ctx, dut)
        await ctx.tick()

    sim = Simulator(dut)
    sim.add_clock(Period(us=1))
    sim.add_testbench(testbench)
    out_dir = os.path.join(os.path.dirname(__file__), "build")
    os.makedirs(out_dir, exist_ok=True)
    vcd_path = os.path.join(out_dir, "dual_byte_write_ram.vcd")
    with sim.write_vcd(vcd_path):
        sim.run()
    print(f"waveform: {vcd_path}")


if __name__ == "__main__":
    main()
