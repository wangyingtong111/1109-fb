#!/usr/bin/env python3
"""Async FIFO with an explicit reset boundary for the read side.

The write side (acquisition) may assert ``w_rst`` at any time.  The read side
(display) may stop ``r_clk`` for an arbitrary interval.  The FIFO provides:

* ``r_boundary``: asynchronously asserted when ``w_rst`` rises, and held for
  ``sync_stages`` read-clock edges after ``w_rst`` falls.  It is the read-side
  epoch boundary.
* ``r_rdy``: forced low at the same time as ``r_boundary``, even if ``r_clk``
  is stopped.  It is registered and only reasserts after the read data path is
  aligned to the new epoch.

Both pointers are reset to the same zero boundary.  The read pointer is held at
zero while ``r_boundary`` is active instead of being loaded with the live write
pointer.  Consequently new words written immediately after reset are not
swallowed, while old words beyond the new write pointer are never exposed.
"""

import argparse

from amaranth import ClockDomain, ClockSignal, Const, Elaboratable, Module, ResetSignal, Signal
from amaranth.back import verilog
from amaranth.hdl._ir import PortDirection
from amaranth.lib.cdc import AsyncFFSynchronizer, FFSynchronizer
from amaranth.lib.memory import Memory
from amaranth.utils import ceil_log2


__all__ = ["AsyncFIFOBoundary", "build_verilog"]


def gray_encode(value):
    return value ^ value[1:]


class AsyncFIFOBoundary(Elaboratable):
    def __init__(self, *, width=16, depth=8, sync_stages=2):
        if width <= 0:
            raise ValueError("width must be positive")
        if depth <= 0 or (depth & (depth - 1)) != 0:
            raise ValueError("depth must be a positive power of two")
        if sync_stages < 2:
            raise ValueError("sync_stages must be at least 2")

        self.width = width
        self.depth = depth
        self.addr_bits = ceil_log2(depth)
        self.ctr_bits = self.addr_bits + 1
        self.sync_stages = sync_stages

        self.w_clk = Signal()
        self.w_rst = Signal()
        self.w_data = Signal(width)
        self.w_en = Signal()
        self.w_rdy = Signal()

        self.r_clk = Signal()
        self.r_data = Signal(width)
        self.r_en = Signal()
        self.r_rdy = Signal()
        self.r_boundary = Signal()

    def elaborate(self, platform):
        m = Module()

        # The write and read logic each use an asynchronous-reset domain whose
        # reset is released synchronously in the corresponding clock domain.
        m.domains += [
            ClockDomain("wf", async_reset=True),
            ClockDomain("rf", async_reset=True),
        ]
        m.d.comb += [
            ClockSignal("wf").eq(self.w_clk),
            ClockSignal("rf").eq(self.r_clk),
        ]

        w_rst_sync = Signal()
        r_rst_sync = Signal()
        m.submodules += [
            AsyncFFSynchronizer(self.w_rst, w_rst_sync, o_domain="wf",
                                stages=self.sync_stages),
            AsyncFFSynchronizer(self.w_rst, r_rst_sync, o_domain="rf",
                                stages=self.sync_stages),
        ]
        m.d.comb += [
            ResetSignal("wf").eq(w_rst_sync),
            ResetSignal("rf").eq(r_rst_sync),
            self.r_boundary.eq(r_rst_sync),
        ]

        do_write = Signal()
        do_read = Signal()

        produce_bin = Signal(self.ctr_bits)
        produce_nxt = Signal(self.ctr_bits)
        produce_gray = Signal(self.ctr_bits)
        consume_bin = Signal(self.ctr_bits)
        consume_nxt = Signal(self.ctr_bits)
        consume_gray = Signal(self.ctr_bits)

        consume_w_gray = Signal(self.ctr_bits)
        produce_r_gray = Signal(self.ctr_bits)
        m.submodules += [
            FFSynchronizer(consume_gray, consume_w_gray, o_domain="wf",
                           reset_less=False, stages=self.sync_stages),
            FFSynchronizer(produce_gray, produce_r_gray, o_domain="rf",
                           reset_less=False, stages=self.sync_stages),
        ]

        w_full = Signal()
        r_empty_nxt = Signal()
        m.d.comb += [
            w_full.eq((produce_gray[-1] != consume_w_gray[-1]) &
                      (produce_gray[-2] != consume_w_gray[-2]) &
                      (produce_gray[:-2] == consume_w_gray[:-2])),
        ]

        # Writes are blocked until both reset synchronizers have released.  The
        # synchronized read pointer was also reset to zero, so full detection
        # cannot use a stale pre-reset read pointer.
        m.d.comb += self.w_rdy.eq(~w_full & ~w_rst_sync)
        m.d.comb += do_write.eq(self.w_en & self.w_rdy)

        m.d.comb += produce_nxt.eq(produce_bin + do_write)
        m.d.wf += produce_bin.eq(produce_nxt)
        m.d.wf += produce_gray.eq(gray_encode(produce_nxt))

        m.d.comb += do_read.eq(self.r_rdy & self.r_en)
        m.d.comb += consume_nxt.eq(consume_bin + do_read)
        m.d.comb += r_empty_nxt.eq(gray_encode(consume_nxt) == produce_r_gray)

        # Reset drives these flops asynchronously through r_boundary.  Its
        # deassertion is synchronous to r_clk because r_rst_sync itself is an
        # async-assert/sync-release synchronizer.  The registered r_rdy also
        # inserts the data-alignment cycle needed after a stopped clock resumes.
        m.d.rf += consume_bin.eq(consume_nxt)
        m.d.rf += consume_gray.eq(gray_encode(consume_nxt))
        m.d.rf += self.r_rdy.eq(~r_empty_nxt)

        storage = m.submodules.storage = Memory(shape=self.width, depth=self.depth, init=[])
        w_port = storage.write_port(domain="wf")
        r_port = storage.read_port(domain="rf")
        m.d.comb += [
            w_port.addr.eq(produce_bin[:-1]),
            w_port.data.eq(self.w_data),
            w_port.en.eq(do_write),
            r_port.addr.eq(consume_nxt[:-1]),
            r_port.en.eq(Const(1)),
            self.r_data.eq(r_port.data),
        ]

        return m


def build_verilog(*, width=16, depth=8, name="async_fifo_boundary", sync_stages=2):
    fifo = AsyncFIFOBoundary(width=width, depth=depth, sync_stages=sync_stages)
    ports = {
        "w_clk": (fifo.w_clk, PortDirection.Input),
        "w_rst": (fifo.w_rst, PortDirection.Input),
        "w_data": (fifo.w_data, PortDirection.Input),
        "w_en": (fifo.w_en, PortDirection.Input),
        "w_rdy": (fifo.w_rdy, PortDirection.Output),
        "r_clk": (fifo.r_clk, PortDirection.Input),
        "r_data": (fifo.r_data, PortDirection.Output),
        "r_en": (fifo.r_en, PortDirection.Input),
        "r_rdy": (fifo.r_rdy, PortDirection.Output),
        "r_boundary": (fifo.r_boundary, PortDirection.Output),
    }
    return verilog.convert(
        fifo,
        name=name,
        ports=ports,
        emit_src=False,
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--width", type=int, default=16)
    parser.add_argument("--depth", type=int, default=8)
    parser.add_argument("--name", default="async_fifo_boundary")
    parser.add_argument("--output", default="-")
    args = parser.parse_args()

    text = build_verilog(width=args.width, depth=args.depth, name=args.name)
    if args.output == "-":
        print(text)
    else:
        with open(args.output, "w", encoding="utf-8") as f:
            f.write(text)
            f.write("\n")


if __name__ == "__main__":
    main()
