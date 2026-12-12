#
# This file is part of LiteSPI
#
# Copyright (c) 2020 Antmicro <www.antmicro.com>
# Copyright (c) 2025-2026 Fin Maaß <f.maass@vogl-electronic.com>
# SPDX-License-Identifier: BSD-2-Clause

from migen import *

from litex.gen import *

from litespi.common import *
from litespi.clkgen import DDRLiteSPIClkGen
from litespi.cscontrol import LiteSPICSControl

from litex.soc.interconnect import stream
from litex.soc.interconnect.csr import *

from litex.build.io import DDRTristate

# LiteSPI DDR PHY Core -----------------------------------------------------------------------------

class LiteSPIDDRPHYCore(LiteXModule):
    """LiteSPI PHY DDR instantiator

    The ``LiteSPIDDRPHYCore`` class provides a generic PHY that can be connected to the ``LiteSPICore``.

    It supports single/dual/quad/octal output reads from the flash chips.

    You can use this class only with devices that supports the DDR primitives.

    The following diagram shows how each clock configuration option relates to outputs and input sampling in DDR mode:

    .. wavedrom:: ../../doc/ddr-timing-diagram.json

    Parameters
    ----------
    pads : Object
        SPI pads description.

    flash : SpiNorFlashModule
        SpiNorFlashModule configuration object.

    extra_latency : int or float
        Additional input pipeline latency, in steps of 0.5. Each 0.5 extends the pipeline drain by
        one sys cycle.

    clock_domain : str
        Name of the LiteSPI clock domain.

    default_divisor : int
        Default SCK divisor.

    lane_oe : bool
        Drive the output enable on both DDR lanes instead of the single-edge path. When enabled,
        the PHY releases the second lane of the last data bit at the falling edge where the device
        may start driving, so an early response does not overlap the address tail. The default
        keeps the single-edge direction of the existing interface.

    response_depth : int
        Number of completed transfers that can be held for the Core while a new transfer is
        accepted. The default of 2 covers one returned word and one transfer in progress.

    Attributes
    ----------
    source : Endpoint(spi_phy2core_layout), out
        Data stream.

    sink : Endpoint(spi_core2phy_layout), in
        Control stream.

    cs : Signal(), in
        Flash CS signal.

    clk_divisor : CSRStorage
        Register which holds the default SCK divisor.
    """
    def __init__(self, pads, flash, extra_latency=0, clock_domain="sys", default_divisor=1,
        lane_oe=False, response_depth=2, **kwargs):
        self.source           = source = stream.Endpoint(spi_phy2core_layout)
        self.sink             = sink   = stream.Endpoint(spi_core2phy_layout)
        self.cs                        = Signal().like(pads.cs_n)
        self._spi_clk_divisor = spi_clk_divisor = Signal(len(sink.clk_div))

        if response_depth < 1:
            raise ValueError("DDR PHY response_depth must be at least 1")
        self.lane_oe         = lane_oe
        self.response_depth  = response_depth

        self._default_divisor = default_divisor
        self.clk_divisor      = CSRStorage(
            len(sink.clk_div),
            reset=self._default_divisor,
            description="SPI clock divisor.",
        )

        # # #

        # Resynchronize CSR Clock Divisor to LiteSPI Clock Domain.
        self.submodules += ResyncReg(self.clk_divisor.storage, spi_clk_divisor, clock_domain)

        if hasattr(pads, "miso"):
            bus_width = 1
            dq        = Cat(pads.mosi, pads.miso)
        else:
            bus_width = len(pads.dq)
            dq        = pads.dq

        assert bus_width in [1, 2, 4, 8]

        if flash:
            # Check if number of pads matches configured mode.
            assert flash.check_bus_width(bus_width)
            assert not flash.ddr

        # Clock Generator.
        self.clkgen = clkgen = DDRLiteSPIClkGen(
            pads          = pads,
            div_width     = len(sink.clk_div),
            extra_latency = extra_latency,
        )
        self.comb += clkgen.div.eq(spi_clk_divisor)

        # CS control.
        self.cs_control = cs_control = LiteSPICSControl(pads, self.cs, **kwargs)

        # Lane 0 is output while sys is high and lane 1 while sys is low.
        dq_o  = Array([Signal(len(dq)) for _ in range(2)])
        dq_i  = Array([Signal(len(dq)) for _ in range(2)])
        dq_oe = Signal(len(dq))
        dq_oe_lane0 = Signal(len(dq))
        dq_oe_lane1 = Signal(len(dq))
        self.dq_oe        = dq_oe
        self.dq_oe_lane0  = dq_oe_lane0
        self.dq_oe_lane1  = dq_oe_lane1

        # WP#/HOLD# high: x1 pads, or DQ2/DQ3 of x4 pads when the module never uses them for data.
        wp_hold_mask = spi_wp_hold_x4_mask(bus_width, flash)
        if hasattr(pads, "miso"):
            self.comb += spi_wp_hold_x1(pads)
        self.specials += DDRTristate(
            io  = dq,
            o1  =  dq_o[0] | wp_hold_mask,  o2 =  dq_o[1] | wp_hold_mask,
            oe1 = dq_oe_lane0 | wp_hold_mask,
            oe2 = (dq_oe_lane1 | wp_hold_mask) if lane_oe else None,
            i1  =  dq_i[0],  i2 =  dq_i[1]
        )

        # Data Shift Registers.
        sr_out_cnt     = Signal(len(sink.len), reset_less=True)
        sr_in_cnt      = Signal(len(sink.len), reset_less=True)
        sr_out_load    = Signal()
        sr_out_shift   = Signal()
        sr_out         = Signal(len(sink.data), reset_less=True)
        sr_out_shifted = Signal(len(sink.data), reset_less=True)
        sr_in_shift    = Signal()
        sr_in          = Signal(len(sink.data), reset_less=True)
        current_data   = Signal(len(dq))
        next_data      = Signal(len(dq))
        last_width     = Signal.like(sink.width)
        no_read        = Signal()

        # Completed transfers are held here instead of blocking the next command on source.ready.
        # A command is only accepted when there is room for its response, so a response can never
        # overwrite an unread one; holding source at 0 for a long time does not add storage.
        response_data = [Signal(len(sink.data), reset_less=True) for _ in range(response_depth)]
        response_ptr_max = max(2, response_depth)
        resp_wr        = Signal(max=response_ptr_max)
        resp_rd        = Signal(max=response_ptr_max)
        resp_level     = Signal(max=response_depth + 1)
        resp_do        = Signal(len(sink.data))
        resp_push      = Signal()
        resp_push_data = Signal(len(sink.data))
        resp_pop       = Signal()
        resp_space     = Signal()
        resp_bypass    = Signal()
        resp_push_store = Signal()
        self.response_level = resp_level

        self.comb += [
            resp_do.eq(Array(response_data)[resp_rd]),
            resp_bypass.eq(resp_push & (resp_level == 0)),
            resp_pop.eq((resp_level != 0) & source.ready),
            resp_space.eq((resp_level < response_depth) | resp_pop),
            resp_push_store.eq(resp_push & resp_space & ~(resp_bypass & source.ready)),
            source.valid.eq((resp_level != 0) | resp_bypass),
            source.data.eq(Mux(resp_level != 0, resp_do, resp_push_data)),
        ]

        self.sync += [
            If(resp_push_store,
                Case(resp_wr, {
                    i : response_data[i].eq(resp_push_data)
                    for i in range(response_depth)
                }),
                If(resp_wr == response_depth - 1,
                    resp_wr.eq(0),
                ).Else(
                    resp_wr.eq(resp_wr + 1),
                ),
            ),
            If(resp_pop,
                If(resp_rd == response_depth - 1,
                    resp_rd.eq(0),
                ).Else(
                    resp_rd.eq(resp_rd + 1),
                ),
            ),
            If(resp_push_store & ~resp_pop,
                resp_level.eq(resp_level + 1),
            ).Elif(~resp_push_store & resp_pop,
                resp_level.eq(resp_level - 1),
            ),
        ]

        # Determine if the transfer only drives DQ and can skip the input-pipeline drain.
        self.sync += If(sr_out_load,
            Case(sink.width, {
                "default" : no_read.eq(0),
                1 : no_read.eq(sink.mask[0]),
                2 : no_read.eq(sink.mask[:2] == 0b11),
                4 : no_read.eq(sink.mask[:4] == 0b1111),
                8 : no_read.eq(sink.mask == 0xff),
            })
        )

        # Keep DQ stable until SCK falls. For odd divisors SCK falls between the two DDR lanes;
        # for even divisors it falls at the beginning of lane 0.
        self.comb += [
            sr_out_shifted.eq(sr_out << last_width),
            Case(last_width, {
                1 : [current_data.eq(sr_out[-1:]), next_data.eq(sr_out_shifted[-1:])],
                2 : [current_data.eq(sr_out[-2:]), next_data.eq(sr_out_shifted[-2:])],
                4 : [current_data.eq(sr_out[-4:]), next_data.eq(sr_out_shifted[-4:])],
                8 : [current_data.eq(sr_out[-8:]), next_data.eq(sr_out_shifted[-8:])],
            }),
            dq_o[0].eq(Mux(clkgen.negedge[0], next_data, current_data)),
            dq_o[1].eq(Mux(clkgen.negedge != 0, next_data, current_data)),
        ]

        self.sync += If(sr_out_load,
            sr_out.eq(sink.data << (len(sink.data) - sink.len)),
            sr_in.eq(0),
            sr_out_cnt.eq(sink.len),
            sr_in_cnt.eq(sink.len),
        ).Elif(sr_out_shift,
            sr_out.eq(sr_out_shifted),
            sr_out_cnt.eq(sr_out_cnt - last_width),
        )

        # SCK rising edges are always aligned to lane 0.
        self.sync += If(sr_in_shift,
            Case(last_width, {
                1 : sr_in.eq(Cat(dq_i[0][1],  sr_in)), # 1: pads.miso
                2 : sr_in.eq(Cat(dq_i[0][:2], sr_in)),
                4 : sr_in.eq(Cat(dq_i[0][:4], sr_in)),
                8 : sr_in.eq(Cat(dq_i[0][:8], sr_in)),
            }),
            sr_in_cnt.eq(sr_in_cnt - last_width),
        )

        # FSM.
        self.fsm = fsm = FSM(reset_state="WAIT-CMD-DATA")
        fsm.act("WAIT-CMD-DATA",
            # Wait for CS, a command from the Core and room for its completed transfer.
            If(cs_control.enable & sink.valid & resp_space,
                clkgen.start.eq(1),
                NextValue(last_width, sink.width),
                NextValue(dq_oe, sink.mask),
                sr_out_load.eq(1),
                sink.ready.eq(1),
                If(sink.clk_div > 0,
                    clkgen.div.eq(sink.clk_div),
                ),
                NextState("XFER"),
            )
        )
        fsm.act("XFER",
            clkgen.en.eq(1),

            # Capture registered input data after each delayed SCK rising edge.
            If(clkgen.sample,
                sr_in_shift.eq(1),
            ),

            # Advance output data after each SCK falling edge.
            If(clkgen.negedge != 0,
                sr_out_shift.eq(1),
                If(sr_out_cnt == last_width,
                    clkgen.en.eq(0),
                    NextValue(dq_oe, 0),
                    If(no_read | (sr_in_cnt == 0) | (clkgen.sample & (sr_in_cnt == last_width)),
                        NextState("SEND-STATUS-DATA"),
                    ).Else(
                        NextState("XFER-END"),
                    )
                )
            )
        )
        fsm.act("XFER-END",
            # Drain input events that are still crossing the IDDR/fabric pipeline.
            If(clkgen.sample,
                sr_in_shift.eq(1),
                If(sr_in_cnt == last_width,
                    NextState("SEND-STATUS-DATA"),
                )
            )
        )
        fsm.act("SEND-STATUS-DATA",
            # The input shift register is stable in this state: publish it as an independent
            # completion and return to accept the next command without waiting for source.ready.
            resp_push.eq(1),
            resp_push_data.eq(sr_in),
            If(resp_space,
                NextState("WAIT-CMD-DATA"),
            )
        )

        # Keep lane 0 driven through the last rising sampling edge and release at the following
        # physical edge. Lane 1 is the second half of an SCK period; with ``lane_oe`` it is
        # released at the same handover, so an early device response gets its half without
        # truncating the last address bit. The default keeps the single-edge direction.
        last_group = Signal()
        release_now = Signal()
        release_pending = Signal()
        self.last_group = last_group
        self.release_now = release_now
        self.release_pending = release_pending
        self.sync += If(sr_out_load,
            release_pending.eq(0),
        ).Elif(release_now,
            release_pending.eq(1),
        )
        self.comb += [
            last_group.eq(fsm.ongoing("XFER") & (sr_out_cnt == last_width)),
            release_now.eq(last_group & (clkgen.negedge != 0)),
            dq_oe_lane0.eq(Mux(release_pending, 0, dq_oe)),
            If(lane_oe,
                dq_oe_lane1.eq(Mux(release_now | release_pending, 0, dq_oe)),
            ).Else(
                dq_oe_lane1.eq(dq_oe),
            ),
        ]

        # Live state for debuggers and pin-level checks.
        self.busy = Signal()
        self.comb += self.busy.eq(
            (resp_level != 0) |
            fsm.ongoing("XFER") |
            fsm.ongoing("XFER-END") |
            fsm.ongoing("SEND-STATUS-DATA")
        )
        self.sink_ready   = sink.ready
        self.source_valid = source.valid
