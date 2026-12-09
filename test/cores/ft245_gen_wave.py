#
# This file is part of LiteX.
#
# Copyright (c) 2026 Florent Kermarrec <florent@enjoy-digital.fr>
# SPDX-License-Identifier: BSD-2-Clause

"""Generate a VCD showing FT245 synchronous ownership turnarounds.

The waveform includes the physical OE#/RD#/WR# pins, the registered FPGA data
output enable (``drv_en`` from the pin model), the read/write direction flags,
and the pin-sample / downstream-acknowledge strobes.
"""

import os
import tempfile

from migen import *

from litex.build.io import SDRTristate

from test.cores.test_usb_fifo_sync import (
    _FT245Pads, _FT245SyncDUT, _FT245Peer, _FT245Bus,
)


def main():
    pads  = _FT245Pads()
    dut   = _FT245SyncDUT(pads)
    writes = [0x11, 0x22, 0x33, 0x44]
    reads  = [0x55, 0x66, 0x77, 0x88]
    peer   = _FT245Peer(pads, dut.phy, reads)

    def flags():
        yield pads.rxf_n.eq(0)
        yield pads.txe_n.eq(0)

    def producer():
        yield dut.phy.sink.valid.eq(1)
        for byte in writes:
            yield dut.phy.sink.data.eq(byte)
            while not (yield dut.phy.sink.ready):
                yield
            yield
        yield dut.phy.sink.valid.eq(0)

    def consumer():
        yield dut.phy.source.ready.eq(1)
        for _ in range(120):
            yield
        yield dut.phy.source.ready.eq(0)

    clocks = {"sys": 10, "usb": 10}
    for cdc in [dut.phy.read_cdc, dut.phy.write_cdc]:
        clocks[f"from{cdc.duid}"] = 10
        clocks[f"to{cdc.duid}"]   = 10

    out = os.path.join(tempfile.gettempdir(), "ft245_sync_turnaround.vcd")
    _FT245Bus.lowered.clear()
    run_simulation(
        dut,
        {
            "sys": [producer(), consumer()],
            "usb": [peer.gen(cycles=120, flags=flags)],
        },
        clocks            = clocks,
        special_overrides = {SDRTristate: _FT245Bus},
        vcd_name          = out,
    )
    print("VCD written to", out)


if __name__ == "__main__":
    main()
