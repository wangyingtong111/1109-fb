#
# This file is part of LiteI2C.
#
# Copyright (c) 2026 Florent Kermarrec <florent@enjoy-digital.fr>
# SPDX-License-Identifier: BSD-2-Clause

import os
import shutil
import subprocess
import tempfile
import unittest

from migen import *
from migen.fhdl import verilog

from litei2c import LiteI2C
from litei2c.phy.generic import LiteI2CPHYCore

from i2c_target import I2CPads

# Verilog Generation -------------------------------------------------------------------------------

def endpoint_signals(endpoint):
    signals = [endpoint.valid, endpoint.ready]
    for attr in ["first", "last"]:
        if hasattr(endpoint, attr):
            signals.append(getattr(endpoint, attr))
    for layout in [endpoint.description.payload_layout, endpoint.description.param_layout]:
        for name, _ in layout:
            signals.append(getattr(endpoint, name))
    return signals


class TestLiteI2CVerilog(unittest.TestCase):
    def run_yosys(self, verilog_src, script):
        yosys = shutil.which("yosys")
        if yosys is None:
            self.skipTest("yosys not available")
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "top.v")
            with open(path, "w") as f:
                f.write(str(verilog_src))
            r = subprocess.run([yosys, "-Q", "-T", "-p", script.format(file=path)],
                capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        return r.stdout

    def test_phy_verilog_synthesizes_without_latches(self):
        # The PHY (with the 10-bit addressing states) converts to Verilog and synthesizes at the
        # existing clock, without latches.
        pads = I2CPads()
        dut  = LiteI2CPHYCore(pads, clock_domain="sys", sys_clk_freq=4e6)
        ios  = [pads.scl_i, pads.scl_o, pads.scl_oe, pads.sda_i, pads.sda_o, pads.sda_oe,
            dut.active, dut.speed_mode.storage]
        ios += endpoint_signals(dut.sink)
        ios += endpoint_signals(dut.source)
        v = verilog.convert(dut, ios=set(ios))
        # Synthesizes and passes the structural checks (no multiple drivers, no loops).
        self.run_yosys(v, "read_verilog {file}; synth -noabc -top top; check")
        # No latches after proc.
        self.run_yosys(v, "read_verilog {file}; hierarchy -top top; proc; "
            "select -assert-none t:$dlatch t:$dlatchsr")

    def test_core_verilog_converts(self):
        # The whole core (master + crossbar + PHY, 10-bit address element) converts to Verilog.
        pads = I2CPads()
        dut  = LiteI2C(4e6, pads=pads)
        ios  = {pads.scl_i, pads.scl_o, pads.scl_oe, pads.sda_i, pads.sda_o, pads.sda_oe}
        v    = verilog.convert(dut, ios=ios)
        self.run_yosys(v, "read_verilog {file}; hierarchy -top top; proc; "
            "select -assert-none t:$dlatch t:$dlatchsr")


if __name__ == "__main__":
    unittest.main()
