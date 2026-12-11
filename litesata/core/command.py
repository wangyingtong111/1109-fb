#
# This file is part of LiteSATA.
#
# Copyright (c) 2015-2019 Florent Kermarrec <florent@enjoy-digital.fr>
# Copyright (c) 2016 Olof Kindgren <olof.kindgren@gmail.com>
# SPDX-License-Identifier: BSD-2-Clause

from litesata.common import *

# PIO Setup Byte Range Tracker ---------------------------------------------------------------------

class PIOSetupRangeTracker(Module):
    """Tracks the byte range announced by a PIO Setup FIS for the Data FIS that follows.

    The PIO Setup FIS carries the exact number of bytes the device will transfer in the next
    Data FIS (its ``transfer_count`` field).  The link delivers data as 32-bit dwords, so a
    range may start at a non-zero byte offset and may end in the middle of the last dword.

    The tracker only stores the *active* setup (a few counters); it never allocates storage
    proportional to the declared span.  A zero-length setup is a valid, empty range: it is
    acknowledged by the command layer but no data dword belongs to it.
    """
    def __init__(self, width=16):
        # Inputs: capture a setup / consume one (presented or drained) data dword.
        self.activate = Signal()
        self.accept   = Signal()
        self.start    = Signal(width)  # Byte offset at which this setup's range begins.
        self.length   = Signal(width)  # Number of bytes the setup allows.

        # Queryable state of the currently effective setup.
        self.active         = Signal()
        self.range_start    = Signal(width)
        self.range_length   = Signal(width)
        self.range_consumed = Signal(width)
        self.is_zero_length = Signal()
        self.in_range       = Signal()
        self.at_end         = Signal()

        # # #

        dwords = Signal(width)  # Physical dwords seen since the setup became effective.

        self.sync += [
            If(self.activate,
                # A new setup takes over: record its range and restart the consumption tracking.
                self.active.eq(1),
                self.range_start.eq(self.start),
                self.range_length.eq(self.length),
                self.range_consumed.eq(0),
                dwords.eq(0),
            ).Elif(self.accept,
                # Every dword of the Data FIS advances the physical position; the accepted bytes
                # are the part of the dword that still lies inside the allowed range.
                dwords.eq(dwords + 1),
                # Position of this dword's first/last byte relative to the range start.
                If((dwords * 4 + 4) <= self.range_length,
                    # Fully contained dword: all four bytes are in range.
                    self.range_consumed.eq(self.range_consumed + 4)
                ).Elif(dwords * 4 < self.range_length,
                    # Partial final dword: only the remaining bytes belong to the range.
                    self.range_consumed.eq(self.range_length)
                )
            )
        ]

        # Byte position of the next dword relative to the range start.
        dword_byte_pos = Signal(width + 2)
        self.comb += dword_byte_pos.eq(dwords * 4)

        self.comb += [
            self.is_zero_length.eq(self.active & (self.range_length == 0)),
            # A dword belongs to the range when its first byte is still inside it.  A partial last
            # dword (range ending mid-dword) is in range; any dword past it is not.
            self.in_range.eq(self.active & (dword_byte_pos < self.range_length)),
            self.at_end.eq(self.active & (self.range_consumed >= self.range_length)),
        ]

# Layouts ------------------------------------------------------------------------------------------

tx_to_rx = [
    ("write",    1),
    ("read",     1),
    ("identify", 1),
    ("count",    16)
]

rx_to_tx = [
    ("dma_activate", 1),
    ("d2h_error",    1)
]

# LiteSATA Command TX ------------------------------------------------------------------------------

class LiteSATACommandTX(Module):
    def __init__(self, transport):
        self.sink    = sink    = stream.Endpoint(command_tx_description(32))
        self.to_rx   = to_rx   = stream.Endpoint(tx_to_rx)
        self.from_rx = from_rx = stream.Endpoint(rx_to_tx)

        # # #

        self.comb += [
            transport.sink.pm_port.eq(0),
            transport.sink.features.eq(0),
            transport.sink.lba.eq(sink.sector),
            transport.sink.device.eq(0xe0),
            transport.sink.count.eq(sink.count),
            transport.sink.icc.eq(0),
            transport.sink.control.eq(0),
            transport.sink.data.eq(sink.data)
        ]

        is_write       = Signal()
        is_read        = Signal()
        is_identify    = Signal()
        dwords_counter = Signal(max=fis_max_dwords)

        self.fsm = fsm = FSM(reset_state="IDLE")
        self.submodules += fsm
        fsm.act("IDLE",
            sink.ready.eq(0),
            If(sink.valid,
                NextState("SEND_CMD")
            ).Else(
                sink.ready.eq(1)
            )
        )
        self.sync += \
            If(fsm.ongoing("IDLE"),
                is_write.eq(sink.write),
                is_read.eq(sink.read),
                is_identify.eq(sink.identify),
            )

        fsm.act("SEND_CMD",
            transport.sink.valid.eq(sink.valid),
            transport.sink.last.eq(1),
            transport.sink.c.eq(1),
            If(transport.sink.valid & transport.sink.ready,
                If(is_write,
                    NextState("WAIT_DMA_ACTIVATE")
                ).Else(
                    sink.ready.eq(1),
                    NextState("IDLE")
                )
            )
        )
        fsm.act("WAIT_DMA_ACTIVATE",
            NextValue(dwords_counter, 0),
            If(from_rx.dma_activate,
                NextState("SEND_DATA")
            ).Elif(from_rx.d2h_error,
                sink.ready.eq(1),
                NextState("IDLE")
            )
        )
        fsm.act("SEND_DATA",
            transport.sink.valid.eq(sink.valid),
            transport.sink.last.eq((dwords_counter == (fis_max_dwords-1)) | sink.last),
            sink.ready.eq(transport.sink.ready),
            If(sink.valid & sink.ready,
                NextValue(dwords_counter, dwords_counter + 1),
                If(sink.last,
                    NextState("IDLE")
                ).Elif(dwords_counter == (fis_max_dwords-1),
                    NextState("WAIT_DMA_ACTIVATE")
                )
            )
        )
        self.comb += \
            If(fsm.ongoing("SEND_DATA"),
                transport.sink.type.eq(fis_types["DATA"]),
            ).Else(
                transport.sink.type.eq(fis_types["REG_H2D"]),
                If(is_write,
                    transport.sink.command.eq(regs["WRITE_DMA_EXT"])
                ).Elif(is_read,
                    transport.sink.command.eq(regs["READ_DMA_EXT"]),
                ).Else(
                    transport.sink.command.eq(regs["IDENTIFY_DEVICE"]),
                )
            )
        self.comb += [
            If(sink.valid,
                to_rx.write.eq(sink.write),
                to_rx.read.eq(sink.read),
                to_rx.identify.eq(sink.identify),
                to_rx.count.eq(sink.count)
            )
        ]

# LiteSATA Command RX ------------------------------------------------------------------------------

class LiteSATACommandRX(Module):
    def __init__(self, transport):
        self.source  = source  = stream.Endpoint(command_rx_description(32))
        self.to_tx   = to_tx   = stream.Endpoint(rx_to_tx)
        self.from_tx = from_tx = stream.Endpoint(tx_to_rx)

        # Debug
        self.d2h_status = Signal(8)
        self.d2h_errors = Signal(8)

        # # #

        def test_type(name):
            return transport.source.type == fis_types[name]

        is_identify     = Signal()
        is_dma_activate = Signal()
        read_ndwords    = Signal(max=sectors2dwords(2**16))
        dwords_counter  = Signal(max=sectors2dwords(2**16))
        read_done       = Signal()

        self.sync += \
            If(from_tx.read,
                read_ndwords.eq(from_tx.count*sectors2dwords(1) - 1)
            ).Elif(from_tx.identify,
                # IDENTIFY returns exactly one 512-byte data block.
                read_ndwords.eq(sectors2dwords(1) - 1)
            )
        self.comb += read_done.eq(dwords_counter == read_ndwords)

        # A command completed with ERR or DF (Device Fault) in the Status register has failed.
        status_fault = Signal()
        self.comb += status_fault.eq(
            transport.source.status[reg_d2h_status["err"]] |
            transport.source.status[reg_d2h_status["df"]]
        )

        d2h_error     = Signal()
        clr_d2h_error = Signal()
        set_d2h_error = Signal()
        self.sync += \
            If(clr_d2h_error,
                d2h_error.eq(0)
            ).Elif(set_d2h_error,
                d2h_error.eq(1)
            )

        read_error     = Signal()
        clr_read_error = Signal()
        set_read_error = Signal()
        self.sync += \
            If(clr_read_error,
                read_error.eq(0)
            ).Elif(set_read_error,
                read_error.eq(1)
            )

        update_d2h = Signal()
        self.sync += \
            If(update_d2h,
                self.d2h_status.eq(transport.source.status),
                self.d2h_errors.eq(transport.source.errors)
            )

        # E_Status of the last PIO Setup FIS: the Status of the device at the end of the Data FIS that
        # follows. ERR or DF there fails the IDENTIFY.
        pio_e_status        = Signal(8)
        pio_e_status_fault  = Signal()
        update_pio_e_status = Signal()
        update_d2h_e_status = Signal()
        self.sync += [
            If(update_pio_e_status,
                pio_e_status.eq(transport.source.e_status)
            ),
            If(update_d2h_e_status,
                self.d2h_status.eq(pio_e_status)
            )
        ]
        self.comb += pio_e_status_fault.eq(is_identify & (
            pio_e_status[reg_d2h_status["err"]] |
            pio_e_status[reg_d2h_status["df"]]
        ))

        # Byte range of the Data FIS announced by the effective PIO Setup FIS.  A new setup takes
        # over at the byte right after the previous range.  The range is latched directly on the
        # handshake cycle of the PIO Setup state (its payload is on the transport source then), and a
        # "captured" flag makes the latch one-shot per setup even if the FIS lingers and the FSM
        # revisits the state.  Only the active setup is stored: a few counters, never the declared span.
        self.submodules.pio_range = pio_range = PIOSetupRangeTracker()
        pio_setup_handshake = Signal()  # High on the valid&ready handshake of the PIO Setup state.
        pio_setup_captured  = Signal()  # One-shot: the current visit already latched its range.
        pio_range_activate  = Signal()  # One-cycle pulse fed to the tracker.
        pio_range_accept    = Signal()
        pio_range_base      = Signal(16)  # Start offset of the current effective setup.
        # The tracker captures its range straight from the values valid on the activation cycle:
        # the running base (this setup's start) and the FIS transfer_count (its length) on the bus.
        self.comb += [
            pio_range.start.eq(pio_range_base),
            pio_range.length.eq(transport.source.transfer_count),
        ]
        self.sync += [
            If(pio_range_activate,
                # Advance the base to where the next adjacent setup will begin.
                pio_range_base.eq(pio_range_base + transport.source.transfer_count)
            )
        ]
        # Expose the queryable range semantics of the effective setup.
        self.pio_range_active      = pio_range.active
        self.pio_range_start       = pio_range.range_start
        self.pio_range_length      = pio_range.range_length
        self.pio_range_consumed    = pio_range.range_consumed
        self.pio_range_zero_length = pio_range.is_zero_length

        # A data dword is presented to the user only when no PIO range bounds the transfer, or the
        # dword actually overlaps the active range.  DMA reads have no PIO Setup and stay ungated.
        present_data = Signal()
        self.comb += present_data.eq(~pio_range.active | pio_range.in_range)

        self.fsm = fsm = FSM(reset_state="IDLE")
        self.submodules += fsm
        fsm.act("IDLE",
            NextValue(dwords_counter, 0),
            NextValue(pio_range_base, 0),
            NextValue(pio_setup_captured, 0),
            transport.source.ready.eq(1),
            clr_d2h_error.eq(1),
            clr_read_error.eq(1),
            If(from_tx.write,
                NextState("WAIT_WRITE_ACTIVATE_OR_REG_D2H")
            ).Elif(from_tx.read,
                NextState("WAIT_READ_DATA_OR_REG_D2H"),
            ).Elif(from_tx.identify,
                NextState("WAIT_PIO_SETUP_D2H"),
            )
        )
        self.sync += \
            If(fsm.ongoing("IDLE"),
                is_identify.eq(from_tx.identify)
            )
        fsm.act("WAIT_WRITE_ACTIVATE_OR_REG_D2H",
            transport.source.ready.eq(1),
            If(transport.source.valid,
                If(test_type("DMA_ACTIVATE_D2H"),
                    is_dma_activate.eq(1),
                ).Elif(test_type("REG_D2H"),
                    update_d2h.eq(1),
                    set_d2h_error.eq(status_fault),
                    NextState("PRESENT_WRITE_RESPONSE")
                )
            )
        )
        fsm.act("PRESENT_WRITE_RESPONSE",
            source.valid.eq(1),
            source.last.eq(1),
            source.write.eq(1),
            source.end.eq(1),
            source.failed.eq(transport.source.error | d2h_error),
            If(source.valid & source.ready,
                NextState("IDLE")
            )
        )
        fsm.act("WAIT_READ_DATA_OR_REG_D2H",
            NextValue(pio_setup_captured, 0),
            transport.source.ready.eq(1),
            If(transport.source.valid,
                transport.source.ready.eq(0),
                If(test_type("DATA"),
                    # Per-dword routing (present in-range vs. drain the rest) is handled inside the
                    # data state from the live range, so no setup-dependent branch is needed here.
                    NextState("PRESENT_READ_DATA")
                ).Elif(test_type("PIO_SETUP_D2H") & is_identify,
                    # A drive can split a PIO data-in transfer into several
                    # DRQ blocks, each preceded by its own PIO Setup FIS.
                    NextState("PRESENT_PIO_SETUP_D2H")
                ).Elif(test_type("REG_D2H"),
                    update_d2h.eq(1),
                    set_d2h_error.eq(status_fault),
                    NextState("PRESENT_READ_RESPONSE")
                ).Else(
                    # Unexpected FIS (DMA Activate, PIO Setup on a READ): drop it (one beat).
                    transport.source.ready.eq(1)
                )
            )
        )
        fsm.act("WAIT_PIO_SETUP_D2H",
            NextValue(pio_setup_captured, 0),
            transport.source.ready.eq(1),
            If(transport.source.valid,
                transport.source.ready.eq(0),
                If(test_type("PIO_SETUP_D2H"),
                    NextState("PRESENT_PIO_SETUP_D2H")
                ).Elif(test_type("REG_D2H"),
                    # The device aborted the command (no data phase).
                    update_d2h.eq(1),
                    set_d2h_error.eq(status_fault),
                    NextState("PRESENT_READ_RESPONSE")
                ).Else(
                    NextState("FLUSH")
                )
            )
        )
        fsm.act("PRESENT_PIO_SETUP_D2H",
            transport.source.ready.eq(1),
            If(transport.source.valid & transport.source.last,
                update_d2h.eq(1),
                update_pio_e_status.eq(1),
                If(status_fault,
                    set_d2h_error.eq(1),
                    NextState("PRESENT_READ_RESPONSE")
                ).Else(
                    # A zero-length setup is a valid control transfer; its range is empty so the
                    # following data (if any) is drained rather than received.
                    NextState("WAIT_READ_DATA_OR_REG_D2H")
                )
            )
        )

        # PIO Setup handshake, valid-qualified to the dedicated FSM state.  The "captured" flag makes
        # the activation one-shot per setup (a lingering FIS that revisits the state cannot latch
        # twice); it is cleared again in IDLE for the next command.
        self.comb += pio_setup_handshake.eq(
            fsm.ongoing("PRESENT_PIO_SETUP_D2H") &
            transport.source.valid & transport.source.last & ~status_fault
        )
        self.comb += pio_range_activate.eq(pio_setup_handshake & ~pio_setup_captured)
        self.sync += [
            If(pio_range_activate,
                pio_setup_captured.eq(1)
            )
        ]
        self.comb += [
            pio_range.activate.eq(pio_range_activate),
            pio_range.accept.eq(pio_range_accept),
        ]

        fsm.act("PRESENT_READ_DATA",
            set_read_error.eq(transport.source.error),
            # In-range (or ungated) dwords are presented; foreign/out-of-range dwords are drained on
            # the same stream without a state change, so the routing never lags behind a dword.
            source.valid.eq(transport.source.valid & present_data),
            source.last.eq(transport.source.last),
            source.read.eq(~is_identify),
            source.identify.eq(is_identify),
            source.failed.eq(transport.source.error | (source.last & pio_e_status_fault)),
            source.end.eq(is_identify & read_done),
            source.data.eq(transport.source.data),
            # Accept a presented dword when the user is ready; a drained dword is accepted at once.
            transport.source.ready.eq(source.ready | ~present_data),
            If(transport.source.valid & transport.source.ready,
                # Every received dword advances the PIO range consumption (presented or drained).
                pio_range_accept.eq(is_identify & pio_range.active),
                If(present_data,
                    If(~read_done, NextValue(dwords_counter, dwords_counter + 1)),
                ),
                If(transport.source.last,
                    update_d2h_e_status.eq(is_identify),
                    If(is_identify & ~read_done & pio_e_status_fault,
                        # Partial identify data block ended with an error (E_Status): the device
                        # sends nothing more, present a failed response.
                        set_d2h_error.eq(1),
                        NextState("PRESENT_READ_RESPONSE")
                    ).Elif(is_identify & ~read_done,
                        # Partial identify data block: more DATA (and possibly
                        # PIO Setup) FISes follow for the remaining dwords.
                        NextState("WAIT_READ_DATA_OR_REG_D2H")
                    ).Elif(is_identify,
                        NextState("IDLE")
                    ).Else(
                        NextState("WAIT_READ_DATA_OR_REG_D2H")
                    )
                )
            )
        )

        fsm.act("PRESENT_READ_RESPONSE",
            source.valid.eq(1),
            source.last.eq(1),
            source.read.eq(~is_identify),
            source.identify.eq(is_identify),
            source.end.eq(1),
            source.failed.eq(~read_done | read_error | d2h_error),
            If(source.valid & source.ready,
                NextState("IDLE")
            )
        )

        fsm.act("FLUSH",
            transport.source.ready.eq(1),
            If(transport.source.valid & transport.source.last,
               NextState("WAIT_PIO_SETUP_D2H")
            )
        )
        self.comb += [
            to_tx.dma_activate.eq(is_dma_activate),
            to_tx.d2h_error.eq(d2h_error)
        ]

# LiteSATA Command ---------------------------------------------------------------------------------

class LiteSATACommand(Module):
    def __init__(self, transport):
        self.submodules.tx = LiteSATACommandTX(transport)
        self.submodules.rx = LiteSATACommandRX(transport)
        self.comb += [
            self.rx.to_tx.connect(self.tx.from_rx),
            self.tx.to_rx.connect(self.rx.from_tx)
        ]
        self.sink, self.source = self.tx.sink, self.rx.source
