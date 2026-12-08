"""Export DualByteWriteRAM instances to synthesizable Verilog-2001.

Run with the repository virtual environment::

    python export_verilog.py

Produces ``build/dual_byte_write_ram_odd.v`` (odd depth) and
``build/dual_byte_write_ram_pow2.v`` (normal integer/power-of-two depth).
"""

import os

from amaranth.back import verilog

from dual_byte_write_ram import DualByteWriteRAM


def _init_pattern(width, granularity, depth):
    byte_count = width // granularity
    return [
        sum(((row * 16 + lane + 1) & 0xFF) << (granularity * lane)
            for lane in range(byte_count))
        for row in range(depth)
    ]


def export_one(depth, out_path):
    width = 32
    granularity = 8
    dut = DualByteWriteRAM(
        width=width, depth=depth, granularity=granularity,
        init=_init_pattern(width, granularity, depth),
    )
    text = verilog.convert(dut, name=f"dual_byte_write_ram_d{depth}")
    with open(out_path, "w", encoding="utf-8") as handle:
        handle.write(text)
    print(f"wrote {out_path} (depth={depth})")


def main():
    out_dir = os.path.join(os.path.dirname(__file__), "build")
    os.makedirs(out_dir, exist_ok=True)
    export_one(7, os.path.join(out_dir, "dual_byte_write_ram_odd.v"))
    export_one(8, os.path.join(out_dir, "dual_byte_write_ram_pow2.v"))


if __name__ == "__main__":
    main()
