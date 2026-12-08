"""Compile and run the generated Verilog under Icarus Verilog.

Runs the same-cycle collision testbench against the exported odd-depth
instance and leaves a waveform at ``build/tb_dual_byte_write_ram.vcd``.
"""

import os
import subprocess
import sys


ROOT = os.path.dirname(os.path.abspath(__file__))
BUILD = os.path.join(ROOT, "build")


def main():
    src = os.path.join(BUILD, "dual_byte_write_ram_odd.v")
    tb = os.path.join(ROOT, "tb_dual_byte_write_ram.v")
    out = os.path.join(BUILD, "tb_dual_byte_write_ram.out")
    vcd = os.path.join(BUILD, "tb_dual_byte_write_ram.vcd")

    compile_cmd = ["iverilog", "-g2012", "-o", out, src, tb]
    subprocess.run(compile_cmd, check=True)

    env = dict(os.environ)
    run_cmd = ["vvp", out]
    result = subprocess.run(run_cmd, check=True, text=True,
                            capture_output=True, env=env)
    print(result.stdout)
    if "ALL IVERILOG CHECKS PASSED" not in result.stdout:
        sys.exit("iverilog self-check failed")
    print(f"waveform: {vcd}")


if __name__ == "__main__":
    main()
