# Generate a standalone Verilog model of the write-back cache so the error
# handling can be checked with a waveform-based testbench rather than by
# wrapping the whole failed transaction in software.
import os
import sys

from migen import ClockDomain, Module
from migen.fhdl.verilog import convert

REPO_ROOT = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".."))
if REPO_ROOT not in sys.path:
    sys.path.insert(0, REPO_ROOT)

from litex.soc.interconnect import wishbone


class CacheTop(Module):
    def __init__(self):
        self.clock_domains.cd_sys = ClockDomain("sys")
        self.master = wishbone.Interface(data_width=128, address_width=16)
        self.slave  = wishbone.Interface(data_width=32,  address_width=16)
        self.submodules.cache = wishbone.Cache(64, self.master, self.slave)


def main():
    here = os.path.dirname(os.path.abspath(__file__))
    top = CacheTop()
    output = os.path.join(here, "cache_top.v")
    convert(top,
        ios={top.cd_sys.clk, top.cd_sys.rst} |
            {signal for signal, _direction in top.master.iter_flat()} |
            {signal for signal, _direction in top.slave.iter_flat()},
        name="cache_top").write(output)
    print("wrote", output)


if __name__ == "__main__":
    main()
