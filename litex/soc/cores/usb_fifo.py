#
# This file is part of LiteX.
#
# Copyright (c) 2015-2022 Florent Kermarrec <florent@enjoy-digital.fr>
# SPDX-License-Identifier: BSD-2-Clause

import math

from migen import *
from migen.fhdl.specials import Tristate
from migen.genlib.cdc import MultiReg

from litex.gen import *

from litex.soc.interconnect import stream

from litex.build.io import SDRTristate

# Layout/Helpers -----------------------------------------------------------------------------------

def phy_description(dw):
    payload_layout = [("data", dw)]
    return stream.EndpointDescription(payload_layout)


def anti_starvation(module, timeout):
        en = Signal()
        max_time = Signal()
        if timeout:
            t = timeout - 1
            time = Signal(max=t+1)
            module.comb += max_time.eq(time == 0)
            module.sync += If(~en,
                    time.eq(t)
                ).Elif(~max_time,
                    time.eq(time - 1)
                )
        else:
            module.comb += max_time.eq(0)
        return en, max_time

# FT245 Synchronous FIFO Mode ----------------------------------------------------------------------

class FT245PHYSynchronous(LiteXModule):
    """FT245 synchronous FIFO PHY with explicit bus-turnaround semantics.

    The FT245 data bus is bidirectional and read/write data can be pending at the same
    time.  A direction change therefore goes through a registered turnaround state in
    which neither side is allowed to drive or sample the bus:

    - The FPGA output enable (``data_oe``) is only asserted in WRITE.  Since the output
      enable is registered in the SDR tristate, it has been released before READ tries
      to sample.
    - The FTDI output enable (``oe_n``), the read strobe (``rd_n``) and the write strobe
      (``wr_n``) are registered and are all inactive during a turnaround.
    - A read is only committed while the FTDI side actually owns the pins
      (``read_active``, OE#/RD# low and RXF# low), so a byte coincidentally left by the
      previous write cannot be mistaken for a new read sample.

    Read samples go through a small USB-domain skid FIFO.  The strobe is stopped one
    entry before it would overflow, so CDC/FIFO back-pressure cannot drop the current
    FTDI byte nor make it be sampled twice.  Write bytes stay in ``write_data`` until
    WR# was actually asserted with TXE# low; a forced direction change or a read request
    only holds that byte for a later acknowledgement instead of re-acking it.

    Back-to-back transfers inside one direction keep their original one-byte-per-cycle
    throughput; the dead turnaround cycle is only paid when the direction changes.  With
    both directions continuously requesting, the anti-starvation timers bound one
    direction's uninterrupted ownership to ``read_time``/``write_time`` cycles plus one
    turnaround cycle before the other direction gets ownership.

    ``read_strobe`` is the ownership-qualified RD# sample window, ``read_sample`` is its
    registered edge, ``read_commit``/``write_commit`` expose acceptance into the PHY's
    local buffer, and ``read_ack``/``write_ack`` expose acceptance by the downstream CDC
    and by the FTDI respectively.
    """
    def __init__(self, pads, clk_freq,
        fifo_depth = 64,
        read_time  = 128,
        write_time = 128,
        read_skid_depth = 4):
        self.dw     = dw = len(pads.data)
        self.pads   = pads
        self.sink   = stream.Endpoint(phy_description(dw))
        self.source = stream.Endpoint(phy_description(dw))

        # # #

        # Pads Reset.
        # -----------
        pads.oe_n.reset = 1
        pads.rd_n.reset = 1
        pads.wr_n.reset = 1

        # Read CDC/FIFO (FTDI --> SoC).
        # -----------------------------
        self.read_cdc  = stream.ClockDomainCrossing(phy_description(dw),
            cd_from         = "usb",
            cd_to           = "sys",
            with_common_rst = True
        )
        self.read_fifo = stream.SyncFIFO(phy_description(dw), fifo_depth)
        self.comb += self.read_cdc.source.connect(self.read_fifo.sink)
        self.comb += self.read_fifo.source.connect(self.source)
        read_fifo_almost_full = (self.read_fifo.level > (fifo_depth - 4))
        read_fifo_almost_full_usb = Signal()
        self.specials += MultiReg(read_fifo_almost_full, read_fifo_almost_full_usb)

        # Read Sampling Skid (FTDI --> CDC).
        # ----------------------------------
        # The data input is registered in the SDR tristate and the CDC may back-pressure
        # for several cycles. Keep a small skid so every accepted RD# strobe is latched
        # exactly once, independent of the CDC/sys-FIFO occupancy. Assert almost-full one
        # entry before the FIFO is full: rd_n itself is registered, so this reserves the
        # last slot for the strobe already in flight when reading is stopped.
        assert read_skid_depth >= 2
        self.read_skid = read_skid = ClockDomainsRenamer("usb")(
            stream.SyncFIFO(phy_description(dw), read_skid_depth)
        )
        read_skid_almost_full = Signal()
        self.comb += read_skid_almost_full.eq(read_skid.level >= (read_skid_depth - 1))

        # Write FIFO/CDC (SoC --> FTDI).
        # ------------------------------
        self.write_fifo = stream.SyncFIFO(phy_description(dw), fifo_depth)
        self.write_cdc  = stream.ClockDomainCrossing(phy_description(dw),
            cd_from         = "sys",
            cd_to           = "usb",
            with_common_rst = True
        )
        self.comb += self.sink.connect(self.write_fifo.sink)
        self.comb += self.write_fifo.source.connect(self.write_cdc.sink)

        # Read / Write Anti-Starvation.
        # -----------------------------
        read_time_en,  max_read_time  = anti_starvation(self, read_time)
        write_time_en, max_write_time = anti_starvation(self, write_time)

        write_data  = Signal(dw)
        write_valid = Signal()

        # Read / Write Detection.
        # -----------------------
        self.wants_write = wants_write = Signal()
        self.wants_read  = wants_read  = Signal()
        self.comb += [
            wants_write.eq(~pads.txe_n & (write_valid | self.write_cdc.source.valid)),
            wants_read.eq( ~pads.rxf_n & ~read_skid_almost_full & ~read_fifo_almost_full_usb),
        ]

        # Data Bus Tristate.
        # ------------------
        self.data_w  = data_w  = Signal(dw)
        self.data_r  = data_r  = Signal(dw)
        self.data_oe = data_oe = Signal()
        for i in range(dw):
            self.specials += SDRTristate(
                io  = pads.data[i],
                o   = data_w[i],
                oe  = data_oe,
                i   = data_r[i],
                clk = ClockSignal("usb")
            )
        if hasattr(pads, "be"):
            for i in range(dw//8):
                self.specials += SDRTristate(
                    io  = pads.be[i],
                    o   = Signal(reset=0b1),
                    oe  = data_oe,
                    i   = Signal(),
                    clk = ClockSignal("usb")
                )

        write_done       = write_valid & ~pads.wr_n & ~pads.txe_n
        write_load       = self.write_cdc.source.valid & (~write_valid | write_done)
        write_next_valid = (write_valid & ~write_done) | write_load
        read_to_write    = wants_write & (~wants_read | max_read_time)
        write_to_read    = wants_read & (~wants_write | max_write_time)

        # Direction Ownership / Sampling Strobes.
        # ---------------------------------------
        # These are kept as explicit observable signals for simulation/LiteScope.  At most
        # one of read_active/write_active can be asserted; both are low in turnaround.
        self.read_active  = read_active  = Signal()
        self.write_active = write_active = Signal()
        self.bus_turn     = bus_turn     = Signal()
        self.write_data   = write_data
        self.write_valid  = write_valid
        self.read_strobe  = read_strobe  = Signal()
        self.read_sample  = read_sample  = Signal()
        self.read_commit  = Signal()
        self.read_ack     = Signal()
        self.write_sample = write_sample = Signal()
        self.write_commit = Signal()
        self.write_ack    = Signal()

        # Read / Write FSM.
        # -----------------
        fsm = FSM(reset_state="READ")
        fsm = ClockDomainsRenamer("usb")(fsm)
        self.fsm = fsm
        self.comb += bus_turn.eq(
            fsm.ongoing("READ-TO-WRITE") | fsm.ongoing("WRITE-TO-READ"))
        fsm.act("READ",
            # Ownership.
            read_active.eq(1),
            # Arbitration.
            read_time_en.eq(1),
            If(wants_write,
                If(~wants_read | max_read_time,
                    NextState("READ-TO-WRITE")
                )
            ),
            # Control/Data-Path.
            data_oe.eq(0),
            # Do not leave a read strobe active over the next turnaround cycle: when the
            # arbitration decision is to switch, release OE#/RD# at the same edge.
            NextValue(pads.oe_n, ~wants_read | read_to_write),
            NextValue(pads.rd_n, pads.oe_n | ~(wants_read & ~read_to_write)),
            NextValue(pads.wr_n, 1),
        )

        # A pin strobe is legal only when the FPGA is in READ and the FTDI has actually
        # taken the pins over: our output buffer is off, the FTDI output enable (OE# low)
        # is on, RD# is low and RXF# says a byte is present.  The SDR input data is
        # registered, so the strobe is registered into read_sample and the byte is
        # committed on the following cycle together with data_r.  This gives one
        # sample per RD# cycle while preserving back-to-back throughput.
        self.comb += [
            read_strobe.eq(read_active & ~data_oe & ~pads.oe_n &
                ~pads.rd_n & ~pads.rxf_n),
            read_skid.sink.valid.eq(read_sample),
            read_skid.sink.data.eq(data_r),
            read_skid.source.connect(self.read_cdc.sink),
            self.read_ack.eq(self.read_cdc.sink.valid & self.read_cdc.sink.ready),
        ]
        self.sync.usb += [
            read_sample.eq(read_strobe),
            # Registered acceptance pulses (clean one-cycle strobes for probing).
            self.read_commit.eq(read_sample & read_skid.sink.ready),
            self.write_commit.eq(write_load),
        ]

        # Write acknowledgement: only a real WR# cycle with TXE# low retires the retained
        # write word.  A write aborted by a direction change is still held in
        # write_valid/write_data and is acknowledged at most once later.
        self.comb += [
            write_sample.eq(write_active & data_oe & write_valid &
                ~pads.wr_n & ~pads.txe_n),
            self.write_ack.eq(write_sample),
        ]

        fsm.act("READ-TO-WRITE",
            # Turnaround: host released the bus, FTDI is not driving yet.
            data_oe.eq(0),
            NextValue(pads.oe_n, 1),
            NextValue(pads.rd_n, 1),
            NextValue(pads.wr_n, 1),
            NextState("WRITE")
        )
        fsm.act("WRITE",
            # Ownership.
            write_active.eq(1),
            # Arbitration.
            write_time_en.eq(1),
            If(write_to_read,
                NextState("WRITE-TO-READ")
            ),
            # Control/Data-Path.
            data_oe.eq(1),
            NextValue(pads.oe_n, 1),
            NextValue(pads.rd_n, 1),
            If(write_load,
                data_w.eq(self.write_cdc.source.data),
            ).Else(
                data_w.eq(write_data),
            ),
            self.write_cdc.source.ready.eq(write_load),
            NextValue(write_valid, write_next_valid),
            If(write_load,
                NextValue(write_data, self.write_cdc.source.data),
            ),
            NextValue(pads.wr_n, ~(write_next_valid & ~pads.txe_n & ~write_to_read)),
        )
        fsm.act("WRITE-TO-READ",
            # Turnaround: our output buffer is off and the FTDI has one dead cycle to
            # take the bus before OE#/RD# may be asserted again.
            data_oe.eq(0),
            NextValue(pads.oe_n, 1),
            NextValue(pads.rd_n, 1),
            NextValue(pads.wr_n, 1),
            NextState("READ")
        )

    def get_litescope_probes(self):
        return  [
            # Physical.
            self.pads.oe_n,
            self.pads.rd_n,
            self.pads.wr_n,
            self.pads.txe_n,
            self.pads.rxf_n,
            self.data_w,
            self.data_r,
            self.data_oe,

            # Core.
            self.wants_write,
            self.wants_read,
            self.read_active,
            self.write_active,
            self.bus_turn,
            self.write_data,
            self.write_valid,
            self.read_strobe,
            self.read_sample,
            self.read_commit,
            self.read_ack,
            self.write_sample,
            self.write_commit,
            self.write_ack,
            self.fsm,

            # FIFOs.
            self.write_fifo.source,
            self.read_skid.source,
            self.read_cdc.sink,
        ]

# FT245 Asynchronous FIFO Mode ---------------------------------------------------------------------

class FT245PHYAsynchronous(LiteXModule):
    def __init__(self, pads, clk_freq,
        fifo_depth = 8,
        read_time  = 128,
        write_time = 128):
        dw = len(pads.data)
        self.clk_freq = clk_freq

        # timings
        tRD          = self.ns(30) # RD# active pulse width (t4)
        tRDDataSetup = self.ns(14) # RD# to DATA (t3)
        tWRDataSetup = self.ns(5)  # DATA to WR# active setup time (t8)
        tWR          = self.ns(30) # WR# active pulse width (t10)
        tMultiReg    = 2

        # Read fifo (FTDI --> SoC).
        self.read_fifo = read_fifo = stream.SyncFIFO(phy_description(dw), fifo_depth)

        # Write fifo (SoC --> FTDI).
        self.write_fifo = write_fifo = stream.SyncFIFO(phy_description(dw), fifo_depth)

        # Sink / Source interfaces.
        self.sink   = write_fifo.sink
        self.source = read_fifo.source

        # Read / Write arbitration.
        wants_write = Signal()
        wants_read  = Signal()

        txe_n = Signal()
        rxf_n = Signal()

        self.specials += [
            MultiReg(pads.txe_n, txe_n),
            MultiReg(pads.rxf_n, rxf_n)
        ]

        self.comb += [
            wants_write.eq(~txe_n & write_fifo.source.valid),
            wants_read.eq(~rxf_n & read_fifo.sink.ready),
        ]

        read_time_en,  max_read_time  = anti_starvation(self, read_time)
        write_time_en, max_write_time = anti_starvation(self, write_time)

        read_done  = Signal()
        write_done = Signal()
        commuting  = Signal()

        self.fsm = fsm = FSM(reset_state="READ")
        fsm.act("READ",
            read_time_en.eq(1),
            If(wants_write & read_done,
                If(~wants_read | max_read_time,
                    commuting.eq(1),
                    NextState("RTW")
                )
            )
        )
        fsm.act("RTW",
            NextState("WRITE")
        )
        fsm.act("WRITE",
            write_time_en.eq(1),
            If(wants_read & write_done,
                If(~wants_write | max_write_time,
                    commuting.eq(1),
                    NextState("WTR")
                )
            )
        )
        fsm.act("WTR",
            NextState("READ")
        )

        # databus tristate
        data_w       = Signal(dw)
        data_r_async = Signal(dw)
        data_r       = Signal(dw)
        data_oe      = Signal()
        self.specials += [
            Tristate(pads.data, data_w, data_oe, data_r_async),
            MultiReg(data_r_async, data_r)
        ]

        # read actions
        pads.rd_n.reset = 1

        read_counter = Signal(8)

        self.read_fsm = read_fsm = FSM(reset_state="IDLE")
        read_fsm.act("IDLE",
            read_done.eq(1),
            NextValue(read_counter, 0),
            If(fsm.ongoing("READ") & wants_read,
                If(~commuting,
                    NextState("PULSE_RD_N")
                )
            )
        )
        read_fsm.act("PULSE_RD_N",
            pads.rd_n.eq(0),
            NextValue(read_counter, read_counter + 1),
            If(read_counter == max(tRD-1, tRDDataSetup + tMultiReg -1),
                NextState("ACQUIRE_DATA")
            )
        )
        read_fsm.act("ACQUIRE_DATA",
            read_fifo.sink.valid.eq(1),
            read_fifo.sink.data.eq(data_r),
            NextState("WAIT_RXF_N")
        )
        read_fsm.act("WAIT_RXF_N",
            If(rxf_n,
                NextState("IDLE")
            )
        )

        # write actions
        pads.wr_n.reset = 1

        write_counter = Signal(8)

        self.write_fsm = write_fsm = FSM(reset_state="IDLE")
        write_fsm.act("IDLE",
            write_done.eq(1),
            NextValue(write_counter, 0),
            If(fsm.ongoing("WRITE") & wants_write,
                If(~commuting,
                    NextState("SET_DATA")
                )
            )
        )
        write_fsm.act("SET_DATA",
            data_oe.eq(1),
            data_w.eq(write_fifo.source.data),
            NextValue(write_counter, write_counter + 1),
            If(write_counter == (tWRDataSetup-1),
                NextValue(write_counter, 0),
                NextState("PULSE_WR_N")
            )
        )
        write_fsm.act("PULSE_WR_N",
            data_oe.eq(1),
            data_w.eq(write_fifo.source.data),
            pads.wr_n.eq(0),
            NextValue(write_counter, write_counter + 1),
            If(write_counter == (tWR-1),
                NextState("WAIT_TXE_N")
            )
        )
        write_fsm.act("WAIT_TXE_N",
            If(txe_n,
                write_fifo.source.ready.eq(1),
                NextState("IDLE")
            )
        )

    def ns(self, t, margin=True):
        clk_period_ns = 1e9/self.clk_freq
        if margin:
            t += clk_period_ns/2
        return math.ceil(t/clk_period_ns)

# FT245 FIFO Mode PHY (Automatic Asynchronous/Synchronous selection) -------------------------------

def FT245PHY(pads, *args, **kwargs):
    # autodetect PHY
    if hasattr(pads, "clkout"):
        return FT245PHYSynchronous(pads, *args, **kwargs)
    else:
        return FT245PHYAsynchronous(pads, *args, **kwargs)
