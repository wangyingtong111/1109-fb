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

        # # #

        state  = Signal(n_state)
        curval = [state[i] for i in range(n_state)]
        curval += [0]*(n_out - n_state)
        for i in range(n_out):
            nv = ~reduce(xor, [curval[tap] for tap in taps])
            curval.insert(0, nv)
            curval.pop()

        self.sync += state.eq(Cat(*curval[:n_state]))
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

        # # #

        self.sync += self.o.eq(self.o + 1)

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
        self.o = Signal(n_out)

        # # #

        lfsr  = LFSR(n_out, n_state, taps)
        count = Counter(n_out)
        self.submodules += lfsr, count

        self.comb += \
            If(self.random_enable,
                self.o.eq(lfsr.o)
            ).Else(
                self.o.eq(count.o)
            )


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

# BISTAddressSequencer -----------------------------------------------------------------------------

class BISTAddressSequencer(Module):
    """Bounded word-offset address sequencer.

    Produces word offsets that always stay inside ``[0, n_words)`` so that, once added to the
    window base, no access ever leaves the authorized window, whatever the (non power-of-2) window
    size, base offset or port data width.

    In sequential mode the offsets are simply ``0, 1, ...`` and a valid offset is produced every
    cycle, so the original full-window read/write rate is preserved.

    In random mode the offsets follow a deterministic bounded linear-congruential sequence: an
    LCG over the next power of two above ``n_words`` (an odd step makes it a permutation of the
    whole power-of-2 span), re-sampling whenever a value falls outside ``n_words``. The sequence is
    therefore fully repeatable with the same configuration, visits every in-window offset, and the
    generator and checker replay the exact same offsets even when their command channels stall or
    are paused independently.

    Attributes
    ----------
    n_words : in
        Window size in port words (the authorized range length).
    random : in
        Select the scattered (LCG) sequence instead of the incremental one.
    offset : out
        Current word offset, always in ``[0, n_words)``.
    valid : out
        ``offset`` is valid this cycle. Constantly high in sequential mode; pulses only after a
        valid (in-window) sample in random mode.
    advance : in
        Consume the current offset and compute the next one. The sequencer only steps when the
        downstream command is accepted, so backpressure never drops or reorders offsets.
    """
    # Fixed odd step: combined with the power-of-2 modulus it is coprime, guaranteeing the LCG
    # cycles through the whole power-of-2 span without repeating (an odd step permutes 2**k).
    LCG_STEP = 0x15555555

    def __init__(self, awidth):
        self.n_words = Signal(awidth)
        self.random  = Signal()
        self.offset  = Signal(awidth)
        self.valid   = Signal()
        self.advance = Signal()

        # # #

        # Next power of two above n_words, expressed as a bit mask (modulus - 1). Computed
        # combinationally from the runtime window size, so no power-of-2 restriction remains.
        span = self.n_words - 1
        for shift in [1, 2, 4, 8, 16]:
            if shift < awidth:
                span = span | (span >> shift)
        mod_mask = span

        # LCG state over the power-of-2 span; odd step => permutation of the whole span. It starts
        # at the value following 0; the walk 0, step, 2*step, ... covers the whole power-of-2 span
        # exactly once before wrapping, and 0 is reached again only at the end of the permutation.
        lcg      = Signal(awidth, reset=(self.LCG_STEP & ((1 << awidth) - 1)))
        lcg_next = Signal(awidth)
        self.comb += lcg_next.eq((lcg + self.LCG_STEP) & mod_mask)

        # Sequential offset register, wrapped inside the (possibly non power-of-2) window.
        seq_offset = Signal(awidth)
        seq_next = Signal(awidth)
        self.comb += [
            If(seq_offset == (self.n_words - 1),
                seq_next.eq(0)
            ).Else(
                seq_next.eq(seq_offset + 1)
            )
        ]

        fsm = FSM(reset_state="SEQ")
        self.submodules += fsm
        fsm.act("SEQ",
            If(self.random,
                NextValue(seq_offset, 0),
                NextState("RAND")
            ).Elif(self.advance,
                NextValue(seq_offset, seq_next)
            )
        )
        fsm.act("RAND",
            If(~self.random,
                # The engine always restarts a run at offset 0; leaving random mode reloads it.
                NextValue(seq_offset, 0),
                NextValue(lcg, self.LCG_STEP & ((1 << awidth) - 1)),
                NextState("SEQ")
            ).Elif((lcg >= self.n_words) | self.advance,
                # Step the walk only when (a) the current point is out of the window and must be
                # re-sampled, or (b) an in-window point was just accepted. A valid point is held
                # stable while the downstream command is stalled, so independent backpressure never
                # drops or reorders an offset.
                NextValue(lcg, lcg_next)
            )
        )

        # Presented offset/valid are purely combinational selections of the current state, so the
        # sequential counter and the LCG are never driven both combinationally and sequentially.
        self.comb += [
            If(fsm.ongoing("RAND"),
                self.offset.eq(lcg),
                self.valid.eq(lcg < self.n_words),
            ).Else(
                self.offset.eq(seq_offset),
                self.valid.eq(~self.random),
            )
        ]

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

        # Data generator / bounded address sequencer ----------------------------------------------
        data_gen = Generator(31, n_state=31, taps=[27, 30]) # PRBS31
        addr_seq = BISTAddressSequencer(awidth)
        self.submodules += data_gen, addr_seq
        self.comb += data_gen.random_enable.eq(self.random_data)
        # Authorized window size, in port words. Any (non power-of-2) size is supported and every
        # produced offset stays inside it, so no access can ever reach an unauthorized neighbor.
        n_words = Signal(awidth)
        self.comb += [
            n_words.eq((self.end - self.base) >> ashift),
            addr_seq.n_words.eq(n_words),
            addr_seq.random.eq(self.random_addr),
        ]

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
            dma.sink.valid.eq(addr_seq.valid),
            addr_seq.advance.eq(dma.sink.ready),
            If(dma.sink.ready & addr_seq.valid,
                self.run_cascade_out.eq(1),
                data_gen.ce.eq(1),
                NextValue(cmd_counter, cmd_counter + 1),
                If(cmd_counter == (self.length[ashift:] - 1),
                    NextState("AWAIT_FIFO_EMPTY")
                ).Elif(~self.run_cascade_in,
                    NextState("WAIT")
                )
            ),
            NextValue(self.ticks, self.ticks + 1)
        )
        fsm.act("AWAIT_FIFO_EMPTY",
            If(~dma.fifo.source.valid,
                NextState("DONE"),
            ),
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

        self.comb += dma_sink_addr.eq(self.base[ashift:] + addr_seq.offset)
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
        Enable scattered (bounded LCG) address. Always stays within [base, end); a
        window-length run visits every authorized word exactly once and is reproducible with
        the same settings.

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
            # Control CDC In
            self.comb += [
                control_cdc.sink.valid.eq(self.reset.wr_stb | self.start.wr_stb),
                control_cdc.sink.reset.eq(self.reset.wr_stb),
                control_cdc.sink.start.eq(self.start.wr_stb),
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
            ]
            sync = getattr(self.sync, clock_domain)
            sync += [
                If(control_cdc.source.valid,
                    core.base.eq(control_cdc.source.base),
                    core.end.eq(control_cdc.source.end),
                    core.length.eq(control_cdc.source.length),
                    core.random_data.eq(control_cdc.source.random_data),
                    core.random_addr.eq(control_cdc.source.random_addr),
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
                core.start.eq(self.start.wr_stb),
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

        # Data generator / bounded address sequencer ----------------------------------------------
        data_gen = Generator(31, n_state=31, taps=[27, 30]) # PRBS31
        addr_seq = BISTAddressSequencer(awidth)
        self.submodules += data_gen, addr_seq
        self.comb += data_gen.random_enable.eq(self.random_data)
        # Authorized window size, in port words. Any (non power-of-2) size is supported and every
        # produced offset stays inside it, so no access can ever reach an unauthorized neighbor.
        n_words = Signal(awidth)
        self.comb += [
            n_words.eq((self.end - self.base) >> ashift),
            addr_seq.n_words.eq(n_words),
            addr_seq.random.eq(self.random_addr),
        ]

        # DMA --------------------------------------------------------------------------------------
        dma = LiteDRAMDMAReader(dram_port, fifo_depth=fifo_depth)
        self.submodules += dma

        # Address FSM ------------------------------------------------------------------------------
        cmd_counter = Signal(dram_port.address_width, reset_less=True)

        cmd_fsm = FSM(reset_state="IDLE")
        self.submodules += cmd_fsm
        cmd_fsm.act("IDLE",
            If(self.start,
                NextValue(cmd_counter, 0),
                NextState("WAIT")
            )
        )
        cmd_fsm.act("WAIT",
            If(self.run_cascade_in,
                NextState("RUN")
            )
        )
        cmd_fsm.act("RUN",
            dma.sink.valid.eq(addr_seq.valid),
            addr_seq.advance.eq(dma.sink.ready),
            If(dma.sink.ready & addr_seq.valid,
                self.run_cascade_out.eq(1),
                NextValue(cmd_counter, cmd_counter + 1),
                If(cmd_counter == (self.length[ashift:] - 1),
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

        self.comb += dma_sink_addr.eq(self.base[ashift:] + addr_seq.offset)

        # Data FSM ---------------------------------------------------------------------------------
        data_counter = Signal(dram_port.address_width, reset_less=True)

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
                data_gen.ce.eq(1),
                NextValue(data_counter, data_counter + 1),
                If(dma.source.data != Replicate(
                                          data_gen.o,
                                          ceil(dram_port.data_width / len(data_gen.o)),
                                      )[:dram_port.data_width],
                    NextValue(self.errors, self.errors + 1)
                ),
                If(data_counter == (self.length[ashift:] - 1),
                    NextState("DONE")
                )
            ),
            NextValue(self.ticks, self.ticks + 1)
        )
        data_fsm.act("DONE",
            self.done.eq(1)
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
        Enable scattered (bounded LCG) address. Always stays within [base, end); a
        window-length run visits every authorized word exactly once and is reproducible with
        the same settings.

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
            # Control CDC In
            self.comb += [
                control_cdc.sink.valid.eq(self.reset.wr_stb | self.start.wr_stb),
                control_cdc.sink.reset.eq(self.reset.wr_stb),
                control_cdc.sink.start.eq(self.start.wr_stb),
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
            ]
            sync = getattr(self.sync, clock_domain)
            sync += [
                If(control_cdc.source.valid,
                    core.base.eq(control_cdc.source.base),
                    core.end.eq(control_cdc.source.end),
                    core.length.eq(control_cdc.source.length),
                    core.random_data.eq(control_cdc.source.random_data),
                    core.random_addr.eq(control_cdc.source.random_addr),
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
                core.start.eq(self.start.wr_stb),
                self.done.status.eq(core.done),
                core.base.eq(self.base.storage),
                core.end.eq(self.end.storage),
                core.length.eq(self.length.storage),
                core.random_data.eq(self.random.fields.data),
                core.random_addr.eq(self.random.fields.addr),
                self.ticks.status.eq(core.ticks),
                self.errors.status.eq(core.errors),
            ]
