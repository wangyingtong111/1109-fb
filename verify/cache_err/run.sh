#!/bin/sh
# Regenerate the cache Verilog, run the waveform testbench, and audit latches.
set -e
cd "$(dirname "$0")"

PYTHON=python3
if [ -x ../../.venv/bin/python ]; then
    PYTHON=../../.venv/bin/python
fi

"$PYTHON" generate_verilog.py
iverilog -g2012 -o sim.vvp cache_top.v tb_cache_err.v
vvp sim.vvp
yosys -s synth_check.ys
echo "run.sh: simulation and latch check completed"
