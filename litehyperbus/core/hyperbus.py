#
# This file is part of LiteHyperBus
#
# Copyright (c) 2019-2022 Florent Kermarrec <florent@enjoy-digital.fr>
# Copyright (c) 2019 Antti Lukats <antti.lukats@gmail.com>
# Copyright (c) 2021 Franck Jullien <franck.jullien@collshade.fr>
# SPDX-License-Identifier: BSD-2-Clause

from migen import *
from migen.genlib.misc import timeline

from litex.build.io import DifferentialOutput

from litex.soc.interconnect import wishbone

# HyperRAM -----------------------------------------------------------------------------------------

def hyperram_reg_layout():
    # Separate configuration/register-space request port.
    # stb/we/adr/dat_w are driven by the user; ack/dat_r/error are driven by the core.
    return [
        ("stb",   1, DIR_M_TO_S),
        ("we",    1, DIR_M_TO_S),
        ("adr",   2, DIR_M_TO_S),
        ("dat_w", 16, DIR_M_TO_S),
        ("pending", 1, DIR_S_TO_M), # Transaction accepted, physical end not reached yet.
        ("ack",   1, DIR_S_TO_M),
        ("dat_r", 16, DIR_S_TO_M),
        ("error", 1, DIR_S_TO_M),
    ]


class HyperRAM(Module):
    """HyperRAM

    Provides a very simple/minimal HyperRAM core that should work with all FPGA/HyperRam chips:
    - FPGA vendor agnostic.
    - no setup/chip configuration (use default latency).

    This core favors portability and ease of use over performance.

    The Wishbone ``bus`` always targets HyperRAM memory space. Configuration/register space is
    reached through the independent ``reg`` port, which is arbitrated against memory accesses.
    Every accepted transaction (from either port) latches its own command, direction and target
    space and keeps them until completion, so changing the request type while a transfer is in
    flight never re-interprets it. Each space has its own response slot: memory responses are
    reported on the Wishbone sideband status signals (``rsp_valid``/``rsp_space``/...), register
    responses on the ``reg`` port.
    """
    def __init__(self, pads, latency=6):
        self.pads = pads
        self.bus  = bus = wishbone.Interface()
        self.reg  = reg = Record(hyperram_reg_layout())

        # # #

        clk       = Signal()
        clk_phase = Signal(2)
        cs        = Signal()
        ca        = Signal(48)
        reg_ca    = Signal(48)
        ca_active = Signal()
        sr        = Signal(48)
        sr_new    = Signal(48)
        dq        = self.add_tristate(pads.dq)   if not hasattr(pads.dq,   "oe") else pads.dq
        rwds      = self.add_tristate(pads.rwds) if not hasattr(pads.rwds, "oe") else pads.rwds
        dw        = len(pads.dq)                 if not hasattr(pads.dq,   "oe") else len(pads.dq.o)

        assert dw in [8, 16]

        # Drive Control Signals --------------------------------------------------------------------

        # Rst.
        if hasattr(pads, "rst_n"):
            self.comb += pads.rst_n.eq(1)

        # CSn.
        self.comb += pads.cs_n[0].eq(~cs)
        assert len(pads.cs_n) <= 2
        if len(pads.cs_n) == 2:
            self.comb += pads.cs_n[1].eq(1)

        # Clk.
        if hasattr(pads, "clk"):
            self.comb += pads.clk.eq(clk)
        else:
            self.specials += DifferentialOutput(clk, pads.clk_p, pads.clk_n)

        # Clock Generation (sys_clk/4) -------------------------------------------------------------
        self.sync += clk_phase.eq(clk_phase + 1)
        cases = {}
        cases[1] = clk.eq(cs) # Set pads clk on 90° (if cs is set)
        cases[3] = clk.eq(0)  # Clear pads clk on 270°
        self.sync += Case(clk_phase, cases)

        # Data Shift-In Register -------------------------------------------------------------------
        dqi = Signal(dw)
        self.sync += dqi.eq(dq.i) # Sample on 90° and 270°
        self.comb += [
            sr_new.eq(Cat(dqi, sr[:-dw])),
            If(ca_active,
                sr_new.eq(Cat(dqi[:8], sr[:-8])) # Only 8-bit during Command/Address.
            )
        ]
        self.sync += If(clk_phase[0] == 0, sr.eq(sr_new)) # Shift on 0° and 180°

        # Data Shift-Out Register ------------------------------------------------------------------
        self.comb += [
            bus.dat_r.eq(sr_new),
            If(dq.oe,
                dq.o.eq(sr[-dw:]),
                If(ca_active,
                    dq.o.eq(sr[-8:]) # Only 8-bit during Command/Address.
                )
            )
        ]

        # Transaction Latch (attributes captured at acceptance, never re-interpreted) ----------------
        reg_sel      = Signal() # Selected transaction targets register/config space.
        latched_we   = Signal()
        latched_illegal = Signal() # Latched legality of the accepted register transaction.
        reg_latch    = Signal()
        # Strobe chain marking the physical end of a register transaction and its capture.
        reg_rsp_capture   = Signal()
        reg_rsp_capture_d = Signal()
        rsp_done          = Signal() # Pulse marking the physical end of the current transaction.
        self.sync += If(reg_latch,
            latched_we.eq(reg.we),
            # Identification registers (adr 0/1) are read-only; CR0/CR1 (adr 2/3) are read/write.
            latched_illegal.eq(reg.we & ~reg.adr[1]),
        )
        # reg_sel marks the transaction currently owned by the register port. It asserts at
        # acceptance and clears on the physical-end strobe, so it is independent of the response
        # holding register and a back-to-back register transaction is re-arbitrated cleanly.
        self.sync += If(reg_latch,
            reg_sel.eq(1)
        ).Elif(rsp_done,
            reg_sel.eq(0)
        )

        # Memory-side response slot (sideband status of the last completed memory transaction).
        self.rsp_valid = Signal() # A memory transaction has completed.
        self.rsp_space = Signal() # Target space: 0 = memory, 1 = register/config.
        self.rsp_we    = Signal() # Direction of the completed transaction.
        self.rsp_error = Signal() # Completion status: 1 = rejected illegal address.
        mem_active     = Signal() # A memory transaction is accepted but not physically complete.

        # Register-side response slot (independent from the memory response slot).
        reg_rsp_valid = Signal()
        reg_rsp_data  = Signal(16)
        reg_rsp_error = Signal()

        # Command generation -----------------------------------------------------------------------
        ashift = {8:1, 16:0}[dw]
        self.comb += [
            # Memory space command (Wishbone).
            ca[47].eq(~bus.we),               # R/W#
            ca[46].eq(0),                     # Memory Space.
            ca[45].eq(1),                     # Burst Type (Linear)
            ca[16:45].eq(bus.adr[3-ashift:]), # Row & Upper Column Address
            ca[ashift:3].eq(bus.adr),         # Lower Column Address
            # Register/config space command (independent reg port).
            reg_ca[47].eq(~reg.we),           # R/W#
            reg_ca[46].eq(1),                 # Register Space.
            reg_ca[45].eq(1),                 # Burst Type (Linear).
            Case(reg.adr, {
                0 : reg_ca[0:40].eq(0x00_00_00_00_00), # Identification Register 0.
                1 : reg_ca[0:40].eq(0x00_00_00_00_01), # Identification Register 1.
                2 : reg_ca[0:40].eq(0x00_01_00_00_00), # Configuration Register 0.
                3 : reg_ca[0:40].eq(0x00_01_00_00_01), # Configuration Register 1.
            }),
        ]

        # Latency count starts from the middle of the command (thus the -4). In fixed latency mode
        # (default), latency is 2 x Latency count. We have 4 x sys_clk per RAM clock:
        latency_cycles = (latency * 2 * 4) - 4

        # Bus Latch --------------------------------------------------------------------------------
        bus_adr   = Signal(32)
        bus_we    = Signal()
        bus_sel   = Signal(4)
        bus_latch = Signal()
        self.sync += If(bus_latch,
            If(bus.we,
                sr.eq(Cat(Signal(16), bus.dat_w)),
            ),
            bus_we.eq(bus.we),
            bus_sel.eq(bus.sel),
            bus_adr.eq(bus.adr)
        )

        # Register/data shift register: on a register write, present the 16-bit register value in
        # the high half-word once the command/address phase completes.
        reg_dat_w = Signal(16)
        self.sync += If(reg_latch, reg_dat_w.eq(reg.dat_w))

        # Register transaction is pending between acceptance (latch) and its physical end.
        self.comb += reg.pending.eq(reg_sel & ~reg_rsp_valid)

        # Register port responses are held until the next register transaction completes.
        self.sync += [
            If(reg_latch,
                reg_rsp_valid.eq(0),
                reg_rsp_error.eq(0),
            ),
            If(reg_rsp_capture_d,
                reg_rsp_valid.eq(1),
                reg_rsp_error.eq(latched_illegal),
            )
        ]
        self.sync += [
            reg_rsp_capture.eq(rsp_done & reg_sel),
            reg_rsp_capture_d.eq(reg_rsp_capture),
            If(reg_rsp_capture_d & ~latched_we,
                # sr_new now holds the fully assembled 16-bit register word.
                reg_rsp_data.eq(sr_new[0:16])
            )
        ]
        self.comb += [
            reg.ack.eq(reg_rsp_valid),
            reg.dat_r.eq(reg_rsp_data),
            reg.error.eq(reg_rsp_error),
        ]

        # Shared readback status. Every accepted transaction records its actual space, direction
        # and completion here (the data itself stays in the per-space response slot). A new
        # acceptance clears valid; the physical end sets it. Zero values are still attributed
        # through these explicit flags rather than non-zero data detection.
        self.sync += [
            If(bus_latch | reg_latch,
                self.rsp_valid.eq(0)
            ),
            If(rsp_done,
                self.rsp_valid.eq(1),
                self.rsp_space.eq(reg_sel),
                If(reg_sel,
                    self.rsp_we.eq(latched_we),
                    self.rsp_error.eq(latched_illegal),
                ).Else(
                    self.rsp_we.eq(bus_we),
                    self.rsp_error.eq(0),
                )
            )
        ]
        self.sync += If(bus_latch,
            mem_active.eq(1)
        ).Elif(rsp_done & ~reg_sel,
            mem_active.eq(0)
        )
        # Combinatorial (latch-free) in-progress indication for the memory port.
        self.pending = mem_active

        # FSM (Sequencer) --------------------------------------------------------------------------
        cycles = Signal(8)
        first  = Signal()
        self.submodules.fsm = fsm = FSM(reset_state="IDLE")
        fsm.act("IDLE",
            NextValue(first, 1),
            # Register space has priority over memory; the two ports never run concurrently.
            If(reg.stb & (clk_phase == 0),
                reg_latch.eq(1),
                NextValue(reg_sel, 1),
                If(reg.we & ~reg.adr[1],
                    # Write to a read-only identification register: reject without any command.
                    NextState("REG-ILLEGAL")
                ).Else(
                    NextValue(sr, reg_ca),
                    NextState("SEND-COMMAND-ADDRESS")
                )
            ).Elif(bus.cyc & bus.stb,
                If(clk_phase == 0,
                    NextValue(reg_sel, 0),
                    NextValue(sr, ca),
                    NextState("SEND-COMMAND-ADDRESS")
                )
            )
        )
        # Illegal register addresses (ID registers written, or unmapped) complete with an explicit
        # error status without issuing any physical HyperRAM command or touching memory.
        fsm.act("REG-ILLEGAL",
            rsp_done.eq(1),
            NextState("IDLE")
        )
        fsm.act("SEND-COMMAND-ADDRESS",
            # Set CSn.
            cs.eq(1),
            # Send Command on DQ.
            ca_active.eq(1),
            dq.oe.eq(1),
            # Wait for 6*2 cycles...
            If(cycles == (6*2 - 1),
                NextState("WAIT-LATENCY")
            )
        )
        fsm.act("WAIT-LATENCY",
            # Set CSn.
            cs.eq(1),
            # Wait for Latency cycles...
            If(cycles == (latency_cycles - 1),
                If(reg_sel,
                    If(latched_we,
                        # Load the register value now (same timing point as a memory write) so the
                        # first register data phase shifts out the most-significant byte.
                        NextValue(sr, Cat(Signal(16), reg_dat_w, Signal(16))),
                        NextState("REG-WRITE-DATA0")
                    ).Else(
                        NextState("REG-READ-DATA0")
                    )
                ).Else(
                    # Latch Bus.
                    bus_latch.eq(1),
                    # Early Write Ack (to allow bursting).
                    bus.ack.eq(bus.we),
                    NextState("READ-WRITE-DATA0")
                )
            )
        )
        states = {8:4, 16:2}[dw]
        # Register data phases reuse the same 2-cycle-per-bus-width timing as memory data phases so
        # the 16-bit register value shifts through the full 32-bit data path correctly.
        for n in range(states):
            fsm.act(f"REG-WRITE-DATA{n}",
                cs.eq(1),
                dq.oe.eq(1),
                rwds.oe.eq(1),
                If(cycles == (2 - 1),
                    NextState(f"REG-WRITE-DATA{(n + 1) % states}"),
                    If(n == (states - 1),
                        rsp_done.eq(1),
                        NextState("IDLE")
                    )
                )
            )
        for n in range(states):
            fsm.act(f"REG-READ-DATA{n}",
                cs.eq(1),
                If(cycles == (2 - 1),
                    NextState(f"REG-READ-DATA{(n + 1) % states}"),
                    If(n == (states - 1),
                        rsp_done.eq(1),
                        NextState("IDLE")
                    )
                )
            )
        for n in range(states):
            fsm.act(f"READ-WRITE-DATA{n}",
                # Set CSn.
                cs.eq(1),
                # Send Data on DQ/RWDS (for write).
                If(bus_we,
                    dq.oe.eq(1),
                    rwds.oe.eq(1),
                    *[rwds.o[dw//8-1-i].eq(~bus_sel[4-1-n*dw//8-i]) for i in range(dw//8)],
                ),
                # Wait for 2 cycles (since HyperRAM's Clk = sys_clk/4).
                If(cycles == (2 - 1),
                    # Set next default state (with rollover for bursts).
                    NextState(f"READ-WRITE-DATA{(n + 1)%states}"),
                    # On last state, see if we can continue the burst or if we should end it.
                    If(n == (states - 1),
                        NextValue(first, 0),
                        # Continue burst when a consecutive access is ready.
                        # Bursting is only valid within the same (memory) space and direction.
                        If(~reg_sel & bus.stb & bus.cyc & (bus.we == bus_we) & (bus.adr == (bus_adr + 1)),
                            # Latch Bus.
                            bus_latch.eq(1),
                            # Early Write Ack (to allow bursting).
                            bus.ack.eq(bus.we)
                        # Else end the burst.
                        ).Elif(bus_we | ~first,
                            # Physical end of a single (non-burst) memory transaction.
                            rsp_done.eq(1),
                            NextState("IDLE")
                        )
                    ),
                    # Read Ack (when dat_r ready).
                    If((n == 0) & ~first,
                        bus.ack.eq(~bus_we),
                    )
                )
            )
        fsm.finalize()
        self.sync += cycles.eq(cycles + 1)
        self.sync += If(fsm.next_state != fsm.state, cycles.eq(0))

    def add_tristate(self, pad):
        t = TSTriple(len(pad))
        self.specials += t.get_tristate(pad)
        return t
