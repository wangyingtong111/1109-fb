#
# This file is part of LiteX.
#
# Copyright (c) 2026 Florent Kermarrec <florent@enjoy-digital.fr>
# SPDX-License-Identifier: BSD-2-Clause

"""Generate the FT245 synchronous PHY as Verilog and check it is latch-free.

The generated module exposes the physical OE#/RD#/WR# pads and the direction,
sample and acknowledge signals so the board-level waveform can be compared with
the simulation waveform from ``ft245_gen_wave.py``.
"""

import os
import shutil
import subprocess
import tempfile

from migen import *
from migen.fhdl.verilog import convert
from migen.genlib.resetsync import AsyncResetSynchronizer

from litex.soc.cores.usb_fifo import FT245PHYSynchronous


class _Pads(Record):
    def __init__(self):
        Record.__init__(self, [
            ("data",  8),
            ("rxf_n", 1),
            ("txe_n", 1),
            ("oe_n",  1),
            ("rd_n",  1),
            ("wr_n",  1),
        ])


class _Top(Module):
    def __init__(self):
        self.clock_domains.cd_sys = ClockDomain("sys")
        self.clock_domains.cd_usb = ClockDomain("usb")
        pads = _Pads()
        self.submodules.phy = FT245PHYSynchronous(pads, 100e6, fifo_depth=8)

        # Observation ports: OE#/RD#/WR# plus explicit direction, pin-sample and
        # handshake signals.
        self.data_oe     = Signal()
        self.read_active = Signal()
        self.write_active= Signal()
        self.bus_turn    = Signal()
        self.read_strobe = Signal()
        self.read_sample = Signal()
        self.read_commit = Signal()
        self.read_ack    = Signal()
        self.write_sample= Signal()
        self.write_commit= Signal()
        self.write_ack   = Signal()
        self.comb += [
            self.data_oe.eq(     self.phy.data_oe),
            self.read_active.eq( self.phy.read_active),
            self.write_active.eq(self.phy.write_active),
            self.bus_turn.eq(    self.phy.bus_turn),
            self.read_strobe.eq( self.phy.read_strobe),
            self.read_sample.eq( self.phy.read_sample),
            self.read_commit.eq( self.phy.read_commit),
            self.read_ack.eq(    self.phy.read_ack),
            self.write_sample.eq(self.phy.write_sample),
            self.write_commit.eq(self.phy.write_commit),
            self.write_ack.eq(   self.phy.write_ack),
        ]
        self.pads = pads


class _AsyncResetSynchronizer(Module):
    """Synthesizable stand-in when no platform primitive is available."""
    def __init__(self, cd, async_reset):
        reset = Signal()
        self.sync += reset.eq(async_reset)
        self.comb += cd.rst.eq(reset)


class _AsyncResetSynchronizerOverride:
    @staticmethod
    def lower(dr):
        return _AsyncResetSynchronizer(dr.cd, dr.async_reset)


def main():
    top = _Top()
    out = os.path.join(tempfile.gettempdir(), "ft245_sync.v")
    ios = {
        top.pads.data, top.pads.rxf_n, top.pads.txe_n,
        top.pads.oe_n, top.pads.rd_n, top.pads.wr_n,
        top.data_oe, top.read_active, top.write_active,
        top.bus_turn,
        top.read_strobe, top.read_sample, top.read_commit, top.read_ack,
        top.write_sample, top.write_commit, top.write_ack,
    }
    convert(top, name="ft245_sync", ios=ios,
        special_overrides={AsyncResetSynchronizer: _AsyncResetSynchronizerOverride}
    ).write(out)
    print("Verilog written to", out)

    yosys = shutil.which("yosys")
    if yosys is None:
        print("yosys not found; skipping latch check")
        return
    result = subprocess.run(
        [yosys, "-q", "-p",
         f"read_verilog {out}; proc; opt; stat"],
        capture_output=True, text=True
    )
    latches = [line for line in result.stdout.splitlines() if "created $dlatch" in line]
    if latches:
        raise SystemExit("latches inferred:\n" + "\n".join(latches))
    print("yosys: no $dlatch cells inferred")


if __name__ == "__main__":
    main()
