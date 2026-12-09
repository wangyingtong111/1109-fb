#
# This file is part of LiteDRAM.
#
# Copyright (c) 2016-2019 Florent Kermarrec <florent@enjoy-digital.fr>
# Copyright (c) 2016 Tim 'mithro' Ansell <mithro@mithis.com>
# SPDX-License-Identifier: BSD-2-Clause

"""Built In Self Test (BIST) modules for testing LiteDRAM functionality."""

from functools import reduce
from math import ceil
from operator import xor

from migen import *

from litex.soc.interconnect import stream
from litex.soc.interconnect.csr import *

from litedram.common import LiteDRAMNativePort
from litedram.frontend.axi import LiteDRAMAXIPort
from litedram.frontend.dma import LiteDRAMDMAWriter, LiteDRAMDMAReader

# LFSR ---------------------------------------------------------------------------------------------

class LFSR(Module):
    """Linear-Feedback Shift Register to generate a pseudo-random sequence.

    Parameters
    ----------
    n_out : int
        Width of the output data signal.
    n_state : int
        LFSR internal state
    taps : list of int
        LFSR taps (from polynom)

    Attributes
    ----------
    o : out
        Output data
    """
    def __init__(self, n_out, n_state, taps):
        self.o = Signal(n_out)
        self.reset = Signal()

        # # #

        state  = Signal(n_state)
        curval = [state[i] for i in range(n_state)]
        curval += [0]*(n_out - n_state)
        for i in range(n_out):
            nv = ~reduce(xor, [curval[tap] for tap in taps])
            curval.insert(0, nv)
            curval.pop()

        self.sync += If(self.reset,
            state.eq(0)
        ).Else(
            state.eq(Cat(*curval[:n_state]))
        )
        self.comb += self.o.eq(Cat(*curval))

# Counter ------------------------------------------------------------------------------------------

class Counter(Module):
    """Simple incremental counter.

    Parameters
    ----------
    n_out : int
        Width of the output data signal.

    Attributes
    ----------
    o : out
        Output data
    """
    def __init__(self, n_out):
        self.o = Signal(n_out)
        self.reset = Signal()

        # # #

        self.sync += If(self.reset,
            self.o.eq(0)
        ).Else(
            self.o.eq(self.o + 1)
        )

# Generator ----------------------------------------------------------------------------------------

@CEInserter()
class Generator(Module):
    """Address/Data Generator.

    Parameters
    ----------
    n_out : int
        Width of the output data signal.

    Attributes
    ----------
    random_enable : in
        Enable Random (LFSR)

    o : out
        Output data
    """
    def __init__(self, n_out, n_state, taps):
        self.random_enable = Signal()
        self.reset = Signal()
        self.o = Signal(n_out)

        # # #

        lfsr  = LFSR(n_out, n_state, taps)
        count = Counter(n_out)
        self.submodules += lfsr, count

        self.comb += [
            lfsr.reset.eq(self.reset),
            count.reset.eq(self.reset),
        ]

        self.comb += \
            If(self.random_enable,
                self.o.eq(lfsr.o)
            ).Else(
                self.o.eq(count.o)
            )

# BIST address generator ---------------------------------------------------------------------------

class _LiteDRAMBISTAddressGenerator(Module):
    """Generate a complete traversal of a range of port words.

    The range is described by `span` (the number of port words in the BIST window). Sequential mode
    walks the range in increasing order and wraps at `span - 1`. Random mode walks a permutation of
    the smallest power-of-two range that contains `span`; values outside the requested range are
    skipped ("cycle walking"). The affine map used for the permutation has a full period, so one
    traversal visits every offset in <span> exactly once before repeating, without storing a bitmap
    or a history of visited addresses.
    """
    def __init__(self, width):
        self.random = Signal()
        self.span   = Signal(width)
        self.ce     = Signal()
        self.reset  = Signal()
        self.o      = Signal(width)
        self.valid  = Signal(reset=1)

        # # #

        # Sequential walk ----------------------------------------------------------------------
        seq = Signal(width)
        self.sync += If(self.reset,
            seq.eq(0)
        ).Elif(self.ce & self.valid & ~self.random,
            If(seq == (self.span - 1),
                seq.eq(0)
            ).Else(
                seq.eq(seq + 1)
            )
        )

        # Random walk --------------------------------------------------------------------------
        # The affine map x -> a*x + b (mod 2^k) has period 2^k when a == 1 (mod 4) and b is odd.
        # Keeping the state in the smallest 2^k >= span and skipping values >= span therefore
        # produces a permutation of [0, span). This is a full-coverage traversal with bounded state.
        rnd       = Signal(width)
        rnd_valid = Signal(reset=1)
        need_next = Signal()

        span_m1 = Signal(width)
        mask    = Signal(width)
        nbits   = Signal(max=width + 1)
        self.comb += span_m1.eq(self.span - 1)
        nbits_value = 0
        for i in range(width):
            nbits_value = Mux(span_m1 >= (1 << i), i + 1, nbits_value)
        self.comb += [
            nbits.eq(nbits_value),
            mask.eq((1 << nbits) - 1),
        ]

        next_offset = Signal(width)
        self.comb += next_offset.eq((0x9E3779B5*rnd + 1) & mask)

        self.sync += If(self.reset,
            rnd.eq(0),
            rnd_valid.eq(1),
            need_next.eq(0),
        ).Elif(self.ce & self.valid & self.random,
            rnd_valid.eq(0),
            need_next.eq(1),
        ).Elif(need_next,
            rnd.eq(next_offset),
            If(next_offset < self.span,
                rnd_valid.eq(1),
                need_next.eq(0)
            )
        )

        self.comb += [
            If(self.random,
                self.o.eq(rnd),
                self.valid.eq(rnd_valid),
            ).Else(
                self.o.eq(seq),
                self.valid.eq(1),
            )
        ]


def get_ashift_awidth(dram_port):
    if isinstance(dram_port, LiteDRAMNativePort):
        ashift = log2_int(dram_port.data_width//8)
        awidth = dram_port.address_width + ashift
    elif isinstance(dram_port, LiteDRAMAXIPort):
        ashift = log2_int(dram_port.data_width//8)
        awidth = dram_port.address_width
    else:
        raise NotImplementedError
    return ashift, awidth

# _LiteDRAMBISTGenerator ---------------------------------------------------------------------------

@ResetInserter()
class _LiteDRAMBISTGenerator(Module):
    def __init__(self, dram_port):
        ashift, awidth = get_ashift_awidth(dram_port)
        self.start       = Signal()
        self.done        = Signal()
        self.base        = Signal(awidth)
        self.end         = Signal(awidth)
        self.length      = Signal(awidth)
        self.random_data = Signal()
        self.random_addr = Signal()
        self.ticks       = Signal(32)

        self.run_cascade_in  = Signal(reset=1)
        self.run_cascade_out = Signal()

        # # #

        # Data / Address generators ----------------------------------------------------------------
        word_width = dram_port.address_width
        data_gen = Generator(31, n_state=31, taps=[27, 30]) # PRBS31
        addr_gen = _LiteDRAMBISTAddressGenerator(word_width)
        self.submodules += data_gen, addr_gen

        # Latch the configuration of the accepted run. This keeps a restarted run from using a
        # partially updated window and lets the address generator be replayed independently.
        span_words   = Signal(word_width)
        length_words = Signal(word_width)
        base_words   = Signal(word_width)
        run_span        = Signal(word_width)
        run_length      = Signal(word_width)
        run_base        = Signal(word_width)
        run_random_addr = Signal()
        run_random_data = Signal()
        run_valid       = Signal()
        self.comb += [
            span_words.eq((self.end - self.base) >> ashift),
            length_words.eq(self.length >> ashift),
            base_words.eq(self.base[ashift:]),
            run_valid.eq((span_words != 0) & (length_words != 0)),
            addr_gen.span.eq(run_span),
            addr_gen.random.eq(run_random_addr),
            addr_gen.reset.eq(self.start),
            data_gen.random_enable.eq(run_random_data),
            data_gen.reset.eq(self.start),
        ]
        self.sync += If(self.start,
            run_span.eq(span_words),
            run_length.eq(length_words),
            run_base.eq(base_words),
            run_random_addr.eq(self.random_addr),
            run_random_data.eq(self.random_data),
        )

        # DMA --------------------------------------------------------------------------------------
        dma = LiteDRAMDMAWriter(dram_port)
        self.submodules += dma

        cmd_counter = Signal(dram_port.address_width, reset_less=True)
        run_ce      = Signal()
        self.comb += data_gen.ce.eq(self.start | run_ce)
        self.sync += If(self.start, cmd_counter.eq(0))

        # Data / Address FSM -----------------------------------------------------------------------
        fsm = FSM(reset_state="IDLE")
        self.submodules += fsm
        fsm.act("IDLE",
            If(self.start,
                If(~run_valid,
                    NextState("DONE")
                ).Else(
                    NextState("RUN")
                )
            ),
            NextValue(self.ticks, 0)
        )
        fsm.act("WAIT",
            If(self.start & ~run_valid,
                NextState("DONE")
            ).Elif(self.start,
                NextState("RUN")
            ).Elif(self.run_cascade_in,
                NextState("RUN")
            )
        )
        fsm.act("RUN",
            If(self.start & ~run_valid,
                NextState("DONE")
            ).Elif(self.start,
                NextState("RUN")
            ).Else(
                dma.sink.valid.eq(addr_gen.valid),
                If(dma.sink.valid & dma.sink.ready,
                    self.run_cascade_out.eq(1),
                    run_ce.eq(1),
                    addr_gen.ce.eq(1),
                    NextValue(cmd_counter, cmd_counter + 1),
                    If(cmd_counter == (run_length - 1),
                        NextState("AWAIT_FIFO_EMPTY")
                    ).Elif(~self.run_cascade_in,
                        NextState("WAIT")
                    )
                )
            ),
            NextValue(self.ticks, self.ticks + 1)
        )
        fsm.act("AWAIT_FIFO_EMPTY",
            If(self.start & ~run_valid,
                NextState("DONE")
            ).Elif(self.start,
                NextState("RUN")
            ).Elif(~dma.fifo.source.valid,
                NextState("DONE"),
            ),
        )
        fsm.act("DONE",
            If(self.start & ~run_valid,
                NextState("DONE")
            ).Elif(self.start,
                NextState("RUN")
            ),
            self.run_cascade_out.eq(1),
            self.done.eq(1)
        )

        if isinstance(dram_port, LiteDRAMNativePort): # addressing in dwords
            dma_sink_addr = dma.sink.address
        elif isinstance(dram_port, LiteDRAMAXIPort):  # addressing in bytes
            dma_sink_addr = dma.sink.address[ashift:]
        else:
            raise NotImplementedError

        self.comb += dma_sink_addr.eq(run_base + addr_gen.o)
        self.comb += dma.sink.data.eq(
            Replicate(
                data_gen.o,
                ceil(dram_port.data_width / len(data_gen.o)),
            )[:dram_port.data_width],
        )


@ResetInserter()
class _LiteDRAMPatternGenerator(Module):
    """Write a fixed pattern to DRAM.

    `init` is a list of `(address, data)`, one per write, in this order. Unlike the BIST
    `base`/`end`/`length` (in bytes), the address is in `dram_port` words (`dram_port.data_width`
    bits each) and the data is a full port word.
    """
    def __init__(self, dram_port, init=[]):
        ashift, awidth = get_ashift_awidth(dram_port)
        self.start  = Signal()
        self.done   = Signal()
        self.ticks  = Signal(32)

        self.run_cascade_in  = Signal(reset=1)
        self.run_cascade_out = Signal()

        # # #

        # Data / Address pattern -------------------------------------------------------------------
        addr_init, data_init = zip(*init)
        addr_mem = Memory(dram_port.address_width, len(addr_init), init=addr_init)
        data_mem = Memory(dram_port.data_width,    len(data_init), init=data_init)
        addr_port = addr_mem.get_port(async_read=True)
        data_port = data_mem.get_port(async_read=True)
        self.specials += addr_mem, data_mem, addr_port, data_port

        # DMA --------------------------------------------------------------------------------------
        dma = LiteDRAMDMAWriter(dram_port)
        self.submodules += dma

        cmd_counter = Signal(dram_port.address_width, reset_less=True)

        # Data / Address FSM -----------------------------------------------------------------------
        fsm = FSM(reset_state="IDLE")
        self.submodules += fsm
        fsm.act("IDLE",
            If(self.start,
                NextValue(cmd_counter, 0),
                NextState("RUN")
            ),
            NextValue(self.ticks, 0)
        )
        fsm.act("WAIT",
            If(self.run_cascade_in,
                NextState("RUN")
            )
        )
        fsm.act("RUN",
            dma.sink.valid.eq(1),
            If(dma.sink.ready,
                self.run_cascade_out.eq(1),
                NextValue(cmd_counter, cmd_counter + 1),
                If(cmd_counter == (len(init) - 1),
                    NextState("DONE")
                ).Elif(~self.run_cascade_in,
                    NextState("WAIT")
                )
            ),
            NextValue(self.ticks, self.ticks + 1)
        )
        fsm.act("DONE",
            self.run_cascade_out.eq(1),
            self.done.eq(1)
        )

        if isinstance(dram_port, LiteDRAMNativePort): # addressing in dwords
            dma_sink_addr = dma.sink.address
        elif isinstance(dram_port, LiteDRAMAXIPort):  # addressing in bytes
            dma_sink_addr = dma.sink.address[ashift:]
        else:
            raise NotImplementedError

        self.comb += [
            addr_port.adr.eq(cmd_counter),
            dma_sink_addr.eq(addr_port.dat_r),
            data_port.adr.eq(cmd_counter),
            dma.sink.data.eq(data_port.dat_r),
        ]

# LiteDRAMBISTGenerator ----------------------------------------------------------------------------

class LiteDRAMBISTGenerator(Module, AutoCSR):
    """DRAM memory pattern generator.

    Attributes
    ----------
    reset : in
        Reset the module.

    start : in
        Start the generation.

    done : out
        The module has completed writing the pattern.

    base : in
        DRAM byte address to start from (aligned to the port data width).

    end : in
        Max DRAM byte address.

    length : in
        Number of bytes to write (a multiple of the port data width in bytes).

    random_data : in
        Enable random data (LFSR)

    random_addr : in
        Enable a deterministic scrambled traversal. Every word in (end - base) is visited before
        the sequence repeats.

    ticks : out
        Duration of the generation.
    """
    def __init__(self, dram_port):
        ashift, awidth = get_ashift_awidth(dram_port)
        self.reset       = CSR()
        self.start       = CSR()
        self.done        = CSRStatus()
        self.base        = CSRStorage(awidth)
        self.end         = CSRStorage(awidth)
        self.length      = CSRStorage(awidth)
        self.random      = CSRStorage(fields=[
            CSRField("data", size=1),
            CSRField("addr", size=1),
        ])
        self.ticks       = CSRStatus(32)

        # # #

        clock_domain = dram_port.clock_domain

        core = _LiteDRAMBISTGenerator(dram_port)
        core = ClockDomainsRenamer(clock_domain)(core)
        self.submodules.core = core

        if clock_domain != "sys":
            control_layout = [
                ("reset", 1),
                ("start", 1),
                ("base",   awidth),
                ("end",    awidth),
                ("length", awidth),
                ("random_data", 1),
                ("random_addr", 1),
            ]
            status_layout = [
                ("done",  1),
                ("ticks", 32),
            ]
            control_cdc = stream.AsyncFIFO(control_layout)
            control_cdc = ClockDomainsRenamer({"write" : "sys", "read": clock_domain})(control_cdc)
            status_cdc  = stream.AsyncFIFO(status_layout)
            status_cdc  = ClockDomainsRenamer({"write" : clock_domain, "read": "sys"})(status_cdc)
            self.submodules += control_cdc, status_cdc
            cfg_base        = Signal(awidth)
            cfg_end         = Signal(awidth)
            cfg_length      = Signal(awidth)
            cfg_random_data = Signal()
            cfg_random_addr = Signal()
            # Control CDC In
            self.comb += [
                control_cdc.sink.valid.eq(self.reset.wr_stb |
                    (self.start.wr_stb & self.start.wr_data)),
                control_cdc.sink.reset.eq(self.reset.wr_stb),
                control_cdc.sink.start.eq(self.start.wr_stb & self.start.wr_data),
                control_cdc.sink.base.eq(self.base.storage),
                control_cdc.sink.end.eq(self.end.storage),
                control_cdc.sink.length.eq(self.length.storage),
                control_cdc.sink.random_data.eq(self.random.fields.data),
                control_cdc.sink.random_addr.eq(self.random.fields.addr),
            ]
            # Control CDC Out
            self.comb += [
                control_cdc.source.ready.eq(1),
                core.reset.eq(control_cdc.source.valid & control_cdc.source.reset),
                core.start.eq(control_cdc.source.valid & control_cdc.source.start),
                core.base.eq(Mux(control_cdc.source.valid, control_cdc.source.base, cfg_base)),
                core.end.eq(Mux(control_cdc.source.valid, control_cdc.source.end, cfg_end)),
                core.length.eq(Mux(control_cdc.source.valid, control_cdc.source.length, cfg_length)),
                core.random_data.eq(Mux(control_cdc.source.valid,
                    control_cdc.source.random_data, cfg_random_data)),
                core.random_addr.eq(Mux(control_cdc.source.valid,
                    control_cdc.source.random_addr, cfg_random_addr)),
            ]
            sync = getattr(self.sync, clock_domain)
            sync += [
                If(control_cdc.source.valid,
                    cfg_base.eq(control_cdc.source.base),
                    cfg_end.eq(control_cdc.source.end),
                    cfg_length.eq(control_cdc.source.length),
                    cfg_random_data.eq(control_cdc.source.random_data),
                    cfg_random_addr.eq(control_cdc.source.random_addr),
                )
            ]
            # Status CDC In
            self.comb += [
                status_cdc.sink.valid.eq(1),
                status_cdc.sink.done.eq(core.done),
                status_cdc.sink.ticks.eq(core.ticks),
            ]
            # Status CDC Out
            self.comb += status_cdc.source.ready.eq(1)
            self.sync += [
                If(status_cdc.source.valid,
                    self.done.status.eq(status_cdc.source.done),
                    self.ticks.status.eq(status_cdc.source.ticks),
                )
            ]
        else:
            self.comb += [
                core.reset.eq(self.reset.wr_stb),
                core.start.eq(self.start.wr_stb & self.start.wr_data),
                self.done.status.eq(core.done),
                core.base.eq(self.base.storage),
                core.end.eq(self.end.storage),
                core.length.eq(self.length.storage),
                core.random_data.eq(self.random.fields.data),
                core.random_addr.eq(self.random.fields.addr),
                self.ticks.status.eq(core.ticks)
            ]

# _LiteDRAMBISTChecker -----------------------------------------------------------------------------

@ResetInserter()
class _LiteDRAMBISTChecker(Module, AutoCSR):
    def __init__(self, dram_port, fifo_depth=16):
        ashift, awidth = get_ashift_awidth(dram_port)
        self.start       = Signal()
        self.done        = Signal()
        self.base        = Signal(awidth)
        self.end         = Signal(awidth)
        self.length      = Signal(awidth)
        self.random_data = Signal()
        self.random_addr = Signal()
        self.ticks       = Signal(32)
        self.errors      = Signal(32)

        self.run_cascade_in  = Signal(reset=1)
        self.run_cascade_out = Signal()

        # # #

        # Data / Address generators ----------------------------------------------------------------
        word_width = dram_port.address_width
        data_gen = Generator(31, n_state=31, taps=[27, 30]) # PRBS31
        addr_gen = _LiteDRAMBISTAddressGenerator(word_width)
        self.submodules += data_gen, addr_gen

        # Latch the configuration of the accepted run. Both generator and checker use the same
        # iterator so that independently replayed runs see the same sequence of addresses.
        span_words   = Signal(word_width)
        length_words = Signal(word_width)
        base_words   = Signal(word_width)
        run_span        = Signal(word_width)
        run_length      = Signal(word_width)
        run_base        = Signal(word_width)
        run_random_addr = Signal()
        run_random_data = Signal()
        run_valid       = Signal()
        self.comb += [
            span_words.eq((self.end - self.base) >> ashift),
            length_words.eq(self.length >> ashift),
            base_words.eq(self.base[ashift:]),
            run_valid.eq((span_words != 0) & (length_words != 0)),
            addr_gen.span.eq(run_span),
            addr_gen.random.eq(run_random_addr),
            addr_gen.reset.eq(self.start),
            data_gen.random_enable.eq(run_random_data),
            data_gen.reset.eq(self.start),
        ]
        self.sync += If(self.start,
            run_span.eq(span_words),
            run_length.eq(length_words),
            run_base.eq(base_words),
            run_random_addr.eq(self.random_addr),
            run_random_data.eq(self.random_data),
        )

        # DMA --------------------------------------------------------------------------------------
        dma = LiteDRAMDMAReader(dram_port, fifo_depth=fifo_depth)
        self.submodules += dma

        # Address FSM ------------------------------------------------------------------------------
        cmd_counter = Signal(dram_port.address_width, reset_less=True)
        run_ce      = Signal()
        self.comb += data_gen.ce.eq(self.start | run_ce)
        self.sync += If(self.start, cmd_counter.eq(0))

        cmd_fsm = FSM(reset_state="IDLE")
        self.submodules += cmd_fsm
        cmd_fsm.act("IDLE",
            If(self.start,
                If(~run_valid,
                    NextState("DONE")
                ).Else(
                    NextState("WAIT")
                )
            )
        )
        cmd_fsm.act("WAIT",
            If(self.start & ~run_valid,
                NextState("DONE")
            ).Elif(self.start,
                NextState("WAIT")
            ).Elif(self.run_cascade_in,
                NextState("RUN")
            )
        )
        cmd_fsm.act("RUN",
            If(self.start & ~run_valid,
                NextState("DONE")
            ).Elif(self.start,
                NextState("WAIT")
            ).Else(
                dma.sink.valid.eq(addr_gen.valid),
                If(dma.sink.valid & dma.sink.ready,
                    self.run_cascade_out.eq(1),
                    addr_gen.ce.eq(1),
                    NextValue(cmd_counter, cmd_counter + 1),
                    If(cmd_counter == (run_length - 1),
                        NextState("DONE")
                    ).Elif(~self.run_cascade_in,
                        NextState("WAIT")
                    )
                )
            )
        )
        cmd_fsm.act("DONE",
            If(self.start & ~run_valid,
                NextState("DONE")
            ).Elif(self.start,
                NextState("WAIT")
            )
        )

        if isinstance(dram_port, LiteDRAMNativePort): # addressing in dwords
            dma_sink_addr = dma.sink.address
        elif isinstance(dram_port, LiteDRAMAXIPort):  # addressing in bytes
            dma_sink_addr = dma.sink.address[ashift:]
        else:
            raise NotImplementedError

        self.comb += dma_sink_addr.eq(run_base + addr_gen.o)

        # Data FSM ---------------------------------------------------------------------------------
        data_counter = Signal(dram_port.address_width, reset_less=True)

        data_fsm = FSM(reset_state="IDLE")
        self.submodules += data_fsm
        data_fsm.act("IDLE",
            If(self.start,
                NextValue(data_counter, 0),
                NextValue(self.errors, 0),
                If(~run_valid,
                    NextState("DONE")
                ).Else(
                    NextState("RUN")
                )
            ),
            NextValue(self.ticks, 0)
        )

        data_fsm.act("RUN",
            If(self.start & ~run_valid,
                NextState("DONE")
            ).Elif(self.start,
                NextValue(data_counter, 0),
                NextValue(self.errors, 0),
                NextState("RUN")
            ).Else(
                dma.source.ready.eq(1),
                If(dma.source.valid,
                    run_ce.eq(1),
                    NextValue(data_counter, data_counter + 1),
                    If(dma.source.data != Replicate(
                                              data_gen.o,
                                              ceil(dram_port.data_width / len(data_gen.o)),
                                          )[:dram_port.data_width],
                        NextValue(self.errors, self.errors + 1)
                    ),
                    If(data_counter == (run_length - 1),
                        NextState("DONE")
                    )
                )
            ),
            NextValue(self.ticks, self.ticks + 1)
        )
        data_fsm.act("DONE",
            self.done.eq(1),
            If(self.start & ~run_valid,
                NextState("DONE")
            ).Elif(self.start,
                NextValue(data_counter, 0),
                NextValue(self.errors, 0),
                NextState("RUN")
            )
        )

@ResetInserter()
class _LiteDRAMPatternChecker(Module, AutoCSR):
    """Read a fixed pattern from DRAM and count the mismatches.

    `init` is a list of `(address, data)`, one per read, in this order. Unlike the BIST
    `base`/`end`/`length` (in bytes), the address is in `dram_port` words (`dram_port.data_width`
    bits each) and the data is the expected full port word.
    """
    def __init__(self, dram_port, init=[]):
        ashift, awidth = get_ashift_awidth(dram_port)
        self.start  = Signal()
        self.done   = Signal()
        self.ticks  = Signal(32)
        self.errors = Signal(32)

        self.run_cascade_in  = Signal(reset=1)
        self.run_cascade_out = Signal()

        # # #

        # Data / Address pattern -------------------------------------------------------------------
        addr_init, data_init = zip(*init)
        addr_mem = Memory(dram_port.address_width, len(addr_init), init=addr_init)
        data_mem = Memory(dram_port.data_width,    len(data_init), init=data_init)
        addr_port = addr_mem.get_port(async_read=True)
        data_port = data_mem.get_port(async_read=True)
        self.specials += addr_mem, data_mem, addr_port, data_port

        # DMA --------------------------------------------------------------------------------------
        dma = LiteDRAMDMAReader(dram_port)
        self.submodules += dma

        # Address FSM ------------------------------------------------------------------------------
        cmd_counter = Signal(dram_port.address_width, reset_less=True)

        cmd_fsm = FSM(reset_state="IDLE")
        self.submodules += cmd_fsm
        cmd_fsm.act("IDLE",
            If(self.start,
                NextValue(cmd_counter, 0),
                If(self.run_cascade_in,
                    NextState("RUN")
                ).Else(
                    NextState("WAIT")
                )
            )
        )
        cmd_fsm.act("WAIT",
            If(self.run_cascade_in,
                NextState("RUN")
            ),
            NextValue(self.ticks, self.ticks + 1)
        )
        cmd_fsm.act("RUN",
            dma.sink.valid.eq(1),
            If(dma.sink.ready,
                self.run_cascade_out.eq(1),
                NextValue(cmd_counter, cmd_counter + 1),
                If(cmd_counter == (len(init) - 1),
                    NextState("DONE")
                ).Elif(~self.run_cascade_in,
                    NextState("WAIT")
                )
            )
        )
        cmd_fsm.act("DONE")

        if isinstance(dram_port, LiteDRAMNativePort): # addressing in dwords
            dma_sink_addr = dma.sink.address
        elif isinstance(dram_port, LiteDRAMAXIPort):  # addressing in bytes
            dma_sink_addr = dma.sink.address[ashift:]
        else:
            raise NotImplementedError

        self.comb += [
            addr_port.adr.eq(cmd_counter),
            dma_sink_addr.eq(addr_port.dat_r),
        ]

        # Data FSM ---------------------------------------------------------------------------------
        data_counter = Signal(dram_port.address_width, reset_less=True)

        expected_data = Signal.like(dma.source.data)
        self.comb += [
            data_port.adr.eq(data_counter),
            expected_data.eq(data_port.dat_r),
        ]

        data_fsm = FSM(reset_state="IDLE")
        self.submodules += data_fsm
        data_fsm.act("IDLE",
            If(self.start,
                NextValue(data_counter, 0),
                NextValue(self.errors, 0),
                NextState("RUN")
            ),
            NextValue(self.ticks, 0)
        )

        data_fsm.act("RUN",
            dma.source.ready.eq(1),
            If(dma.source.valid,
                NextValue(data_counter, data_counter + 1),
                If(dma.source.data != expected_data,
                    NextValue(self.errors, self.errors + 1)
                ),
                If(data_counter == (len(init) - 1),
                    NextState("DONE")
                )
            ),
            NextValue(self.ticks, self.ticks + 1)
        )
        data_fsm.act("DONE",
            self.done.eq(1)
        )

# LiteDRAMBISTChecker ------------------------------------------------------------------------------

class LiteDRAMBISTChecker(Module, AutoCSR):
    """DRAM memory pattern checker.

    Parameters
    ----------
    dram_port : port
        Port on the DRAM memory controller to read from (Native or AXI).

    fifo_depth : int
        How many read requests can be outstanding at once (depth of the DMA reader FIFOs).

    Attributes
    ----------
    reset : in
        Reset the module
    start : in
        Start the checking

    done : out
        The module has completed checking

    base : in
        DRAM byte address to start from (aligned to the port data width).
    end : in
        Max DRAM byte address.
    length : in
        Number of bytes to check (a multiple of the port data width in bytes).

    random_data : in
        Enable random data (LFSR)
    random_addr : in
        Enable a deterministic scrambled traversal. Every word in (end - base) is visited before
        the sequence repeats.

    ticks: out
        Duration of the check.

    errors : out
        Number of DRAM words which don't match.
    """
    def __init__(self, dram_port, fifo_depth=16):
        ashift, awidth = get_ashift_awidth(dram_port)
        self.reset       = CSR()
        self.start       = CSR()
        self.done        = CSRStatus()
        self.base        = CSRStorage(awidth)
        self.end         = CSRStorage(awidth)
        self.length      = CSRStorage(awidth)
        self.random      = CSRStorage(fields=[
            CSRField("data", size=1),
            CSRField("addr", size=1),
        ])
        self.ticks       = CSRStatus(32)
        self.errors      = CSRStatus(32)

        # # #

        clock_domain = dram_port.clock_domain

        core = _LiteDRAMBISTChecker(dram_port, fifo_depth=fifo_depth)
        core = ClockDomainsRenamer(clock_domain)(core)
        self.submodules.core = core

        if clock_domain != "sys":
            control_layout = [
                ("reset", 1),
                ("start", 1),
                ("base",   awidth),
                ("end",    awidth),
                ("length", awidth),
                ("random_data", 1),
                ("random_addr", 1),
            ]
            status_layout = [
                ("done",    1),
                ("ticks",  32),
                ("errors", 32),
            ]
            control_cdc = stream.AsyncFIFO(control_layout)
            control_cdc = ClockDomainsRenamer({"write" : "sys", "read": clock_domain})(control_cdc)
            status_cdc  = stream.AsyncFIFO(status_layout)
            status_cdc  = ClockDomainsRenamer({"write" : clock_domain, "read": "sys"})(status_cdc)
            self.submodules += control_cdc, status_cdc
            cfg_base        = Signal(awidth)
            cfg_end         = Signal(awidth)
            cfg_length      = Signal(awidth)
            cfg_random_data = Signal()
            cfg_random_addr = Signal()
            # Control CDC In
            self.comb += [
                control_cdc.sink.valid.eq(self.reset.wr_stb |
                    (self.start.wr_stb & self.start.wr_data)),
                control_cdc.sink.reset.eq(self.reset.wr_stb),
                control_cdc.sink.start.eq(self.start.wr_stb & self.start.wr_data),
                control_cdc.sink.base.eq(self.base.storage),
                control_cdc.sink.end.eq(self.end.storage),
                control_cdc.sink.length.eq(self.length.storage),
                control_cdc.sink.random_data.eq(self.random.fields.data),
                control_cdc.sink.random_addr.eq(self.random.fields.addr),
            ]
            # Control CDC Out
            self.comb += [
                control_cdc.source.ready.eq(1),
                core.reset.eq(control_cdc.source.valid & control_cdc.source.reset),
                core.start.eq(control_cdc.source.valid & control_cdc.source.start),
                core.base.eq(Mux(control_cdc.source.valid, control_cdc.source.base, cfg_base)),
                core.end.eq(Mux(control_cdc.source.valid, control_cdc.source.end, cfg_end)),
                core.length.eq(Mux(control_cdc.source.valid, control_cdc.source.length, cfg_length)),
                core.random_data.eq(Mux(control_cdc.source.valid,
                    control_cdc.source.random_data, cfg_random_data)),
                core.random_addr.eq(Mux(control_cdc.source.valid,
                    control_cdc.source.random_addr, cfg_random_addr)),
            ]
            sync = getattr(self.sync, clock_domain)
            sync += [
                If(control_cdc.source.valid,
                    cfg_base.eq(control_cdc.source.base),
                    cfg_end.eq(control_cdc.source.end),
                    cfg_length.eq(control_cdc.source.length),
                    cfg_random_data.eq(control_cdc.source.random_data),
                    cfg_random_addr.eq(control_cdc.source.random_addr),
                )
            ]
            # Status CDC In
            self.comb += [
                status_cdc.sink.valid.eq(1),
                status_cdc.sink.done.eq(core.done),
                status_cdc.sink.ticks.eq(core.ticks),
                status_cdc.sink.errors.eq(core.errors),
            ]
            # Status CDC Out
            self.comb += status_cdc.source.ready.eq(1)
            self.sync += [
                If(status_cdc.source.valid,
                    self.done.status.eq(status_cdc.source.done),
                    self.ticks.status.eq(status_cdc.source.ticks),
                    self.errors.status.eq(status_cdc.source.errors),
                )
            ]
        else:
            self.comb += [
                core.reset.eq(self.reset.wr_stb),
                core.start.eq(self.start.wr_stb & self.start.wr_data),
                self.done.status.eq(core.done),
                core.base.eq(self.base.storage),
                core.end.eq(self.end.storage),
                core.length.eq(self.length.storage),
                core.random_data.eq(self.random.fields.data),
                core.random_addr.eq(self.random.fields.addr),
                self.ticks.status.eq(core.ticks),
                self.errors.status.eq(core.errors),
            ]
