#
# This file is part of LiteSPI
#
# Copyright (c) 2020-2021 Antmicro <www.antmicro.com>
# Copyright (c) 2021 Florent Kermarrec <florent@enjoy-digital.fr>
# SPDX-License-Identifier: BSD-2-Clause

from migen import *

from litex.gen import *

from litespi.common import *
from litespi.clkgen import LiteSPIClkGen
from litespi.cscontrol import LiteSPICSControl

from litex.soc.interconnect import stream
from litex.soc.interconnect.csr import *

from litex.build.io import SDROutput, SDRInput, SDRTristate

# LiteSPI PHY Core ---------------------------------------------------------------------------------

class LiteSPISDRPHYCore(LiteXModule):
    """LiteSPI PHY instantiator

    The ``LiteSPISDRPHYCore`` class provides a generic PHY that can be connected to the ``LiteSPICore``.

    It supports single/dual/quad/octal output reads from the flash chips.

    Parameters
    ----------
    pads : Object
        SPI pads description.

    flash : SpiNorFlashModule
        SpiNorFlashModule configuration object.

    device : str
        Device type used to select a compatible clock-only backend for clockless pads.

    default_divisor : int
        Default frequency divisor for clkgen.

    io : LiteXModule or None
        Optional backend providing virtual clock/CS pads, split DQ signals, bus width, and
        startup-cycle requirements.

    clk_io : LiteXModule or None
        Optional clock-only backend providing a virtual clock pad and startup-cycle requirements.

    startup_cycles : int
        Number of idle SCK rising edges the device needs with CS inactive before a transfer,
        generated once after reset and again after each return from clock-stop mode (see the
        ``sleep`` register). 0 (default) disables the startup phase: the first transfer is not
        delayed. The requirement of a clock backend (``io``/``clk_io``) overlaps with this one,
        the largest of the two is used.

    Attributes
    ----------
    source : Endpoint(spi_phy2core_layout), out
        Data stream.

    sink : Endpoint(spi_core2phy_layout), in
        Control stream.

    cs : Signal(), in
        Flash CS signal.

    clk_divisor : CSRStorage
        Register which holds a clock divisor value applied to clkgen.

    sleep : CSRStorage
        Clock-stop mode request, to be set before the system clock is stopped and cleared once
        it runs again.

    aborted : CSRStatus
        Reports that clock-stop mode aborted an in-flight transfer.
    """
    def __init__(self, pads, flash, device, clock_domain, default_divisor=9, extra_latency=0, io=None, clk_io=None, startup_cycles=0, **kwargs):
        self.source           = source = stream.Endpoint(spi_phy2core_layout)
        self.sink             = sink   = stream.Endpoint(spi_core2phy_layout)
        self.cs               = Signal().like(pads.cs_n)
        self._spi_clk_divisor = spi_clk_divisor = Signal(len(sink.clk_div))

        self._default_divisor = default_divisor

        self.clk_divisor      = clk_divisor = CSRStorage(len(sink.clk_div), reset=self._default_divisor)

        self.mode = mode = CSRStorage(2, reset=0, description="SPI mode: write 0 (mode 0) or 3 (mode 3). Only bit 1 is used, as the SCK idle level (CPOL); bit 0 (CPHA) is ignored: the PHY always shifts out on the falling edge and samples on the rising edge of SCK.")

        self.sleep = CSRStorage(1, reset=0, description="Clock-stop mode of the PHY: write 1 before the system clock is stopped. The PHY aborts any in-flight transfer (see `phy_aborted`), releases CS and stops SCK. Write 0 once the clock runs again: the PHY replays its `startup_cycles` idle SCK edges with CS inactive before accepting the next transfer.")

        self.aborted = CSRStatus(1, description="Set when clock-stop mode (`phy_sleep`) aborted an in-flight transfer: the transfer did not complete and its request must be re-issued. Cleared when the PHY accepts the next transfer.")

        # # #

        if not isinstance(startup_cycles, int) or startup_cycles < 0:
            raise ValueError("SPI PHY startup_cycles must be a non-negative integer")

        if io is not None and clk_io is not None:
            raise ValueError("SPI full I/O and clock-only backends are mutually exclusive")

        if io is not None:
            if pads is not io.pads:
                raise ValueError("SPI I/O backend pads must be used by the PHY")
            self.submodules.io = io

        if io is not None:
            backend_startup_cycles = io.startup_cycles
        else:
            if clk_io is None and not hasattr(pads, "clk"):
                if device is not None and device.startswith("xc7"):
                    from litespi.phy.xilinx import LiteSPISTARTUPE2
                    clk_io = LiteSPISTARTUPE2()
                elif device is not None and device.startswith("LFE5U"):
                    from litespi.phy.lattice import LiteSPIECP5USRMCLK
                    clk_io = LiteSPIECP5USRMCLK()
                else:
                    raise NotImplementedError("No LiteSPI clock backend for device {!r}".format(device))

            if clk_io is not None:
                self.submodules.clk_io = clk_io
                backend_startup_cycles = clk_io.startup_cycles
            else:
                backend_startup_cycles = 0

        # The device and clock backend startup requirements overlap: keep the largest.
        startup_cycles = max(startup_cycles, backend_startup_cycles)

        # Resynchronize CSR Clk Divisor to LiteSPI Clk Domain.
        self.submodules += ResyncReg(clk_divisor.storage, spi_clk_divisor, clock_domain)

        # Resynchronize the clock-stop request to LiteSPI Clk Domain.
        sleep_req = Signal()
        self.submodules += ResyncReg(self.sleep.storage, sleep_req, clock_domain)

        # Determine SPI Bus width and DQs.
        if io is not None:
            bus_width = io.data_width
        elif hasattr(pads, "mosi"):
            bus_width = 1
        else:
            bus_width = len(pads.dq)
        assert bus_width in [1, 2, 4, 8]

        if flash:
            # Check if number of pads matches configured mode.
            assert flash.check_bus_width(bus_width)
            assert not flash.ddr

        # Clock Generator.
        self.clkgen = clkgen = LiteSPIClkGen(
            pads           = pads,
            device         = device,
            div_width      = len(sink.clk_div),
            extra_latency  = extra_latency,
            startup_cycles = startup_cycles,
            clk_io         = clk_io,
        )

        self.submodules += ResyncReg(mode.storage, clkgen.mode, clock_domain)

        # CS control.
        cs = Signal().like(self.cs)
        cs_holdoff = Signal()
        # Keep the flash deselected until clock startup is complete and out of clock-stop mode.
        self.comb += cs.eq(self.cs & Replicate(clkgen.ready & ~cs_holdoff, len(self.cs)))
        self.cs_control = cs_control = LiteSPICSControl(pads, cs, **kwargs)

        spi_clk_divisor_delayed = Signal(len(sink.clk_div))

        self.comb += clkgen.div.eq(spi_clk_divisor_delayed)

        if io is not None:
            dq_o  = io.dq_o
            dq_i  = io.dq_i
            dq_oe = io.dq_oe
        elif hasattr(pads, "mosi"):
            dq_o  = Signal()
            dq_i  = Signal(2)
            dq_oe = Signal() # Unused.
            self.specials += SDROutput(
                i = dq_o,
                o = pads.mosi
            )
            self.specials += SDRInput(
                i = pads.miso,
                o = dq_i[1]
            )
            # WP#/HOLD# high.
            self.comb += spi_wp_hold_x1(pads)
        else:
            dq_o  = Signal().like(pads.dq)
            dq_i  = Signal().like(pads.dq)
            dq_oe = Signal().like(pads.dq)
            # WP#/HOLD# (DQ2/DQ3) high when the module never uses them for data.
            wp_hold_mask = spi_wp_hold_x4_mask(bus_width, flash)
            self.specials += SDRTristate(
                    io = pads.dq,
                    o  = dq_o  | wp_hold_mask,
                    oe = dq_oe | wp_hold_mask,
                    i  = dq_i,
                )

        # Data Shift Registers.
        sr_out_cnt   = Signal(len(sink.len), reset_less=True)
        sr_in_cnt    = Signal(len(sink.len), reset_less=True)
        sr_out_load  = Signal()
        sr_out_shift = Signal()
        sr_out       = Signal().like(sink.data)
        sr_in_shift  = Signal()
        sr_in        = Signal().like(sink.data)

        no_read = Signal()
        last_sink_width = Signal.like(sink.width)

        if not hasattr(pads, "mosi"):
            # Determine if no read is expected based on mask for current transfer width,
            # so we can skip waiting for data in the case of write-only transfers.
            self.sync += If(sr_out_load,
                Case(sink.width, {
                    "default" : no_read.eq(0),
                    2 : no_read.eq(sink.mask == 0b00000011),
                    4 : no_read.eq(sink.mask == 0b00001111),
                    8 : no_read.eq(sink.mask == 0b11111111),
                })
            )

        # Data Out Generation/Load/Shift.
        self.comb += [
            Case(last_sink_width, {
                1 : dq_o.eq(sr_out[-1:]),
                2 : dq_o.eq(sr_out[-2:]),
                4 : dq_o.eq(sr_out[-4:]),
                8 : dq_o.eq(sr_out[-8:]),
            })
        ]
        self.sync += If(sr_out_load,
            sr_out.eq(sink.data << (len(sink.data) - sink.len)),
            sr_in.eq(0),
            sr_out_cnt.eq(sink.len - sink.width),
            sr_in_cnt.eq(sink.len),
        )
        self.sync += If(sr_out_shift,
            sr_out.eq(sr_out << last_sink_width),
            sr_out_cnt.eq(sr_out_cnt - last_sink_width),
        )

        # Data In Shift.
        self.sync += If(sr_in_shift,
            Case(last_sink_width, {
                1 : sr_in.eq(Cat(dq_i[1], sr_in)),
                2 : sr_in.eq(Cat(dq_i[:2], sr_in)),
                4 : sr_in.eq(Cat(dq_i[:4], sr_in)),
                8 : sr_in.eq(Cat(dq_i[:8], sr_in)),
            }),
            sr_in_cnt.eq(sr_in_cnt - last_sink_width),
        )

        # FSM.
        aborted = Signal()
        self.comb += self.aborted.status.eq(aborted)

        self.fsm = fsm = FSM(reset_state="WAIT-CMD-DATA")
        fsm.act("WAIT-CMD-DATA",
            NextValue(spi_clk_divisor_delayed, spi_clk_divisor),
            # Clock-stop mode requested: park the PHY until the system clock runs again.
            If(sleep_req,
                NextState("SLEEP"),
            # Wait for CS and a CMD from the Core.
            ).Elif(cs_control.enable & sink.valid,
                self.clkgen.start.eq(1),
                NextValue(dq_oe, sink.mask),
                NextValue(last_sink_width, sink.width),
                sr_out_load.eq(1),
                sink.ready.eq(1),
                # The next transfer starts from a known state: clear a previous abort.
                NextValue(aborted, 0),
                If(sink.clk_div > 0,
                    clkgen.div.eq(sink.clk_div),
                    NextValue(spi_clk_divisor_delayed, sink.clk_div),
                ),
                # Start XFER.
                NextState("XFER"),
            ),
        )
        fsm.act("XFER",
            If(sleep_req,
                # Abort the transfer: stop SCK, release DQ and report the abort.
                NextValue(dq_oe, 0),
                NextValue(aborted, 1),
                NextState("SLEEP"),
            ).Else(
                # Generate Clk.
                self.clkgen.en.eq(1),

                # Data In Shift.
                If(clkgen.posedge_reg2, sr_in_shift.eq(1)),

                # Data Out Shift.
                If(self.clkgen.negedge,
                    sr_out_shift.eq(1),
                    # End XFer.
                    If(sr_out_cnt == 0,
                        self.clkgen.en.eq(0),
                        NextState("XFER-END"),
                        If(no_read | (sr_in_cnt == 0) | (clkgen.posedge_reg2 & (sr_in_cnt == last_sink_width)),
                            NextState("SEND-STATUS-DATA"),
                        ),
                    ),
                ),
            ),
        )
        fsm.act("XFER-END",
            If(sleep_req,
                NextValue(dq_oe, 0),
                NextValue(aborted, 1),
                NextState("SLEEP"),
            ).Else(
                If(clkgen.posedge_reg2,
                    sr_in_shift.eq(1),
                    If(sr_in_cnt == last_sink_width,
                        # Send Status/Data to Core.
                        NextState("SEND-STATUS-DATA"),
                    ),
                ),
            ),
        )
        self.comb += source.data.eq(sr_in)
        fsm.act("SEND-STATUS-DATA",
            If(sleep_req,
                NextValue(dq_oe, 0),
                NextValue(aborted, 1),
                NextState("SLEEP"),
            ).Else(
                # Send Data In to Core and return to WAIT when accepted.
                source.valid.eq(1),
                NextValue(dq_oe, 0),
                If(source.ready,
                    NextState("WAIT-CMD-DATA"),
                ),
            ),
        )
        # Clock-stopped: CS is held inactive and SCK idle. On wake, re-arm the startup phase so
        # the device sees its idle edges again before the next transfer.
        fsm.act("SLEEP",
            If(~sleep_req,
                clkgen.restart.eq(1),
                NextState("WAIT-CMD-DATA"),
            ),
        )
        self.comb += cs_holdoff.eq(sleep_req | fsm.ongoing("SLEEP"))
