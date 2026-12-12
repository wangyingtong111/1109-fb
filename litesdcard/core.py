#
# This file is part of LiteSDCard.
#
# Copyright (c) 2017-2023 Florent Kermarrec <florent@enjoy-digital.fr>
# Copyright (c) 2017 Pierre-Olivier Vauboin <po@lambdaconcept.com>
# Copyright (c) 2018 bunnie <bunnie@kosagi.com>
# SPDX-License-Identifier: BSD-2-Clause

from migen import *
from migen.genlib.cdc import MultiReg

from litex.gen import *

from litex.soc.interconnect.csr import *
from litex.soc.interconnect import stream

from litesdcard.common import *
from litesdcard.crc import CRC

# SDCore -------------------------------------------------------------------------------------------

class SDCore(LiteXModule):
    def __init__(self, phy):
        self.sink   = stream.Endpoint([("data", 8)])
        self.source = stream.Endpoint([("data", 8)])
        self.irq = Signal()

        # Cmd Registers.
        self.cmd_argument = CSRStorage(32, description="SDCard Cmd Argument.")
        self.cmd_command  = CSRStorage(32, fields=[
            CSRField("cmd_type",  offset=0, size=2, description="Core/PHY Cmd transfer type."),
            CSRField("crc",       offset=2, size=1, description="Enable CRC7 check for response."),
            CSRField("data_type", offset=5, size=2, description="Core/PHY Data transfer type."),
            CSRField("cmd",       offset=8, size=6, description="SDCard Cmd.")
        ])
        self.cmd_send     = CSRStorage(description="Run Cmd/Data transfer.")
        self.cmd_response = CSRStatus(128, description="SDCard Cmd Response.")

        # Cmd/Data Event Registers.
        self.cmd_event    = CSRStatus(4, fields=[
            CSRField("done",    size=1, description="Cmd transfer has been executed."),
            CSRField("error",   size=1, description="Cmd transfer has failed due to error(s)."),
            CSRField("timeout", size=1, description="Timeout error."),
            CSRField("crc",     size=1, description="CRC Error."),
        ])
        self.data_event   = CSRStatus(4, fields=[
            CSRField("done",    size=1, description="Data transfer has been executed."),
            CSRField("error",   size=1, description="Data transfer has failed due to error(s)."),
            CSRField("timeout", size=1, description="Timeout Error."),
            CSRField("crc",     size=1, description="CRC Error."),
        ])

        # Block Length/Count Registers.
        self.block_length = CSRStorage(10, description="Data transfer Block Length (in bytes).")
        self.block_count  = CSRStorage(32, description="Data transfer Block Count.")

        # Zero-block control-check observation.
        #
        # `data_event.done` keeps its historical meaning of "the command FSM is back in IDLE", so a
        # zero-block command still provides the existing data completion value. The registers below
        # retain the identity and result of the latest zero-block control check separately; a later
        # real data command updates the command/data progress registers but does not overwrite it.
        self.control_status = CSRStatus(fields=[
            CSRField("busy",           size=1, offset=0, description="The command FSM is outside IDLE."),
            CSRField("waiting",        size=1, offset=1, description="The current command started but its control response has not terminated."),
            CSRField("control_done",   size=1, offset=2, description="A zero-block control check terminated and its retained result is valid."),
            CSRField("control_ok",     size=1, offset=3, description="The retained zero-block control response was legal and carried no payload."),
            CSRField("control_error",  size=1, offset=4, description="The retained zero-block control response failed."),
            CSRField("control_timeout", size=1, offset=5, description="The retained zero-block control response timed out."),
            CSRField("control_crc",    size=1, offset=6, description="The retained zero-block control response had a CRC7 error."),
            CSRField("zero_block",     size=1, offset=7, description="The retained check used block_count=0 with a read/write data type."),
        ], description="Lifecycle and retained result of zero-block control checks, separate from data completion.")
        self.control_command_id = CSRStatus(32, description="Identifier of the retained zero-block control check.")
        self.command_id = CSRStatus(32, description="Identifier of the current/last command started from IDLE.")
        self.data_progress = CSRStatus(fields=[
            CSRField("blocks",      size=32, offset=0, description="Blocks actually handed over by the current/last data command."),
            CSRField("block_count", size=32, offset=32, description="Block count latched for the current/last data command."),
        ], description="Actual data progress owned by the current/last command.")

        # # #

        # Register Mapping -------------------------------------------------------------------------
        cmd_argument = self.cmd_argument.storage
        cmd_command  = self.cmd_command.storage
        cmd_send     = self.cmd_send.wr_stb
        cmd_response = self.cmd_response.status
        cmd_event    = self.cmd_event.status
        data_event   = self.data_event.status
        block_length = self.block_length.storage
        block_count  = self.block_count.storage
        control_command_id = self.control_command_id.status
        command_id_status  = self.command_id.status

        # CRC Inserter/Checkers --------------------------------------------------------------------
        self.crc7_inserter  = crc7_inserter  = CRC(polynom=0x9, taps=7, dw=8)

        # Cmd/Data Signals -------------------------------------------------------------------------
        cmd_type     = Signal(2)
        cmd_crc_en   = Signal()
        cmd_count    = Signal(3)
        cmd_done     = Signal()
        cmd_error    = Signal()
        cmd_timeout  = Signal()
        cmd_crc      = Signal()

        data_type    = Signal(2)
        data_count   = Signal(32)
        data_read_count = Signal(32)
        data_done    = Signal()
        data_error   = Signal()
        data_timeout = Signal()
        data_crc     = Signal()

        cmd          = Signal(6)

        # Command ownership -----------------------------------------------------------------------
        # Command attributes are latched when IDLE accepts `cmd_send`. The command frame, response
        # handling and data phase use this private copy even if software prepares the next command's
        # CSR values immediately. Identifiers give adjacent commands an independent identity without
        # adding a command/data FIFO.
        command_id          = Signal(32, reset=0)
        active_command_id   = Signal(32, reset=0)
        active_cmd_type     = Signal(2)
        active_cmd_crc_en   = Signal()
        active_data_type    = Signal(2)
        active_cmd          = Signal(6)
        active_cmd_argument = Signal(32)
        active_block_length = Signal(10)
        active_block_count  = Signal(32)
        command_start       = Signal()
        data_blocks_done    = Signal(32, reset=0)

        # Retained result of the latest zero-block control check.
        zero_check_valid   = Signal(reset=0)
        zero_check_ok      = Signal(reset=0)
        zero_check_error   = Signal(reset=0)
        zero_check_timeout = Signal(reset=0)
        zero_check_crc     = Signal(reset=0)
        zero_check_id      = Signal(32, reset=0)

        zero_block_command = (active_data_type != SDCARD_CTRL_DATA_TRANSFER_NONE) & \
                             (active_block_count == 0)

        data_read_fifo = ResetInserter()(stream.SyncFIFO(
            [("data", 8), ("status", 3), ("drop", 1)],
            depth=64,
        ))
        self.submodules.data_read_fifo = data_read_fifo

        # Gate the PHY read stream into the bounded read FIFO. A zero-block command never owns a
        # read phase, and bytes/status left by an earlier transaction cannot enter the FIFO while
        # the next command is still sending its command/response. The owner is driven after the FSM
        # is created and opens only for a real nonzero read in the response/data states, preserving
        # the existing early-data path.
        read_owner = Signal()
        fsm_idle   = Signal()
        datar_source = phy.datar.source
        read_fifo_sink = data_read_fifo.sink
        self.comb += [
            read_fifo_sink.data.eq(datar_source.data),
            read_fifo_sink.status.eq(datar_source.status),
            read_fifo_sink.drop.eq(datar_source.drop),
            read_fifo_sink.first.eq(datar_source.first),
            read_fifo_sink.last.eq(datar_source.last),
            read_fifo_sink.valid.eq(datar_source.valid & read_owner),
            datar_source.ready.eq(read_fifo_sink.ready & read_owner),
        ]

        # Data Reader abort: the reader is armed in CMD-RESPONSE, abort it when the Cmd fails.
        datar_abort = Signal()
        if hasattr(phy.datar, "abort"):
            # A new command boundary also resets a reader left by a slow/late previous readback.
            self.comb += phy.datar.abort.eq(datar_abort | command_start)

        self.comb += [
            # Decode type of Cmd/Data from Register.
            cmd_type.eq(active_cmd_type),
            cmd_crc_en.eq(active_cmd_crc_en),
            data_type.eq(active_data_type),
            cmd.eq(active_cmd),

            # Encode Cmd Event to Register.
            self.cmd_event.fields.done.eq(cmd_done),
            self.cmd_event.fields.error.eq(cmd_error),
            self.cmd_event.fields.timeout.eq(cmd_timeout),
            self.cmd_event.fields.crc.eq(cmd_crc),

            # Encode Data Event to Register.
            self.data_event.fields.done.eq(data_done),
            self.data_event.fields.error.eq(data_error),
            self.data_event.fields.timeout.eq(data_timeout),
            self.data_event.fields.crc.eq(data_crc),

            # Independent command/control/data observation.
            self.control_status.fields.busy.eq(~fsm_idle),
            self.control_status.fields.waiting.eq(~fsm_idle & ~cmd_done),
            self.control_status.fields.control_done.eq(zero_check_valid),
            self.control_status.fields.control_ok.eq(zero_check_ok),
            self.control_status.fields.control_error.eq(zero_check_error),
            self.control_status.fields.control_timeout.eq(zero_check_timeout),
            self.control_status.fields.control_crc.eq(zero_check_crc),
            self.control_status.fields.zero_block.eq(zero_check_valid),
            control_command_id.eq(zero_check_id),
            command_id_status.eq(active_command_id),
            self.data_progress.fields.blocks.eq(data_blocks_done),
            self.data_progress.fields.block_count.eq(active_block_count),
        ]

        # Block delimiter for DATA-WRITE
        count = Signal(len(block_length))
        self.sync += [
            If(command_start,
                count.eq(0),
            ).Elif(self.sink.valid & self.sink.ready,
                count.eq(Mux(self.sink.last, 0, count + 1)),
            )
        ]
        self.comb += If(count == (active_block_length - 1), self.sink.last.eq(1))

        # Latch the command that owns the upcoming transaction. `command_start` is high only in the
        # IDLE cycle that accepts `cmd_send`, so these registers change at the command boundary and
        # remain stable through the response and data phases.
        self.sync += If(command_start, [
            command_id.eq(command_id + 1),
            active_command_id.eq(command_id + 1),
            active_cmd_type.eq(self.cmd_command.fields.cmd_type),
            active_cmd_crc_en.eq(self.cmd_command.fields.crc),
            active_data_type.eq(self.cmd_command.fields.data_type),
            active_cmd.eq(self.cmd_command.fields.cmd),
            active_cmd_argument.eq(cmd_argument),
            active_block_length.eq(block_length),
            active_block_count.eq(block_count),
            data_blocks_done.eq(0),
        ])

        # IRQ / Generate IRQ on CMD done rising edge
        done_d     = Signal()
        self.sync += done_d.eq(cmd_done)
        self.sync += self.irq.eq(cmd_done & ~done_d)

        # Main FSM ---------------------------------------------------------------------------------
        self.fsm = fsm = FSM()
        fsm_idle_state       = fsm.ongoing("IDLE")
        cmd_response_state  = fsm.ongoing("CMD-RESPONSE")
        data_read_state     = fsm.ongoing("DATA-READ")
        self.comb += fsm_idle.eq(fsm_idle_state)
        self.comb += read_owner.eq(
            (cmd_response_state | data_read_state) &
            (active_data_type == SDCARD_CTRL_DATA_TRANSFER_READ) &
            (active_block_count != 0)
        )
        fsm.act("IDLE",
            # Set Cmd/Data Done and clear Count.
            NextValue(cmd_done,   1),
            NextValue(data_done,  1),
            NextValue(cmd_count,  0),
            NextValue(data_count, 0),
            NextValue(data_read_count, 0),
            data_read_fifo.reset.eq(1),
            crc7_inserter.reset.eq(1),
            # Wait for a valid Cmd.
            If(cmd_send,
                command_start.eq(1),
                # Clear Cmd/Data Done/Error/Timeout.
                NextValue(cmd_done,     0),
                NextValue(cmd_error,    0),
                NextValue(cmd_timeout,  0),
                NextValue(cmd_crc,      0),
                NextValue(data_done,    0),
                NextValue(data_error,   0),
                NextValue(data_timeout, 0),
                NextValue(data_crc,     0),
                NextState("CMD-SEND")
            )
        )
        fsm.act("CMD-SEND",
            # Send the Cmd to the PHY.
            phy.cmdw.sink.valid.eq(1),
            phy.cmdw.sink.last.eq(cmd_count == (6-1)), # 6 bytes / 48-bit.
            phy.cmdw.sink.cmd_type.eq(cmd_type),
            Case(cmd_count, {
                0: phy.cmdw.sink.data.eq(Cat(cmd, 1, 0)),
                1: phy.cmdw.sink.data.eq(active_cmd_argument[24:32]),
                2: phy.cmdw.sink.data.eq(active_cmd_argument[16:24]),
                3: phy.cmdw.sink.data.eq(active_cmd_argument[ 8:16]),
                4: phy.cmdw.sink.data.eq(active_cmd_argument[ 0: 8]),
                5: phy.cmdw.sink.data.eq(Cat(1, crc7_inserter.crc)),
               }
            ),
            crc7_inserter.din.eq(phy.cmdw.sink.data),
            # On a valid PHY cycle:
            If(phy.cmdw.sink.ready,
                # Increment count.
                NextValue(cmd_count, cmd_count + 1),
                # When the Cmd has been transfered:
                If(phy.cmdw.sink.last,
                    crc7_inserter.reset.eq(1),
                    # If not expecting a response, return to Idle.
                    If(cmd_type == SDCARD_CTRL_RESPONSE_NONE,
                        NextState("IDLE")
                    # Else get the CMD Response.
                    ).Else(
                        NextValue(cmd_count,  0),
                        NextState("CMD-RESPONSE"),
                    )
                ).Else(
                    crc7_inserter.enable.eq(1),
                )
            )
        )
        fsm.act("CMD-RESPONSE",
            # Set the Cmd Response information to the PHY.
            phy.cmdr.sink.valid.eq(1),
            phy.cmdr.sink.cmd_type.eq(cmd_type),
            phy.cmdr.sink.data_type.eq(data_type),
            If(cmd_type == SDCARD_CTRL_RESPONSE_LONG,
                # 136-bit, 17 bytes.
                phy.cmdr.sink.length.eq(136//8)
            ).Else(
                # 48-bit 6 bytes.
                phy.cmdr.sink.length.eq(48//8)
            ),

            # Start looking for read data in parallel with the command response. Some cards
            # can drive DAT before the CMD response has fully completed.
            If(data_type == SDCARD_CTRL_DATA_TRANSFER_READ,
                phy.datar.sink.valid.eq(data_read_count != active_block_count),
                phy.datar.sink.block_length.eq(active_block_length),
                phy.datar.sink.last.eq(data_read_count == (active_block_count - 1)),
                If(phy.datar.sink.ready,
                    NextValue(data_read_count, data_read_count + 1),
                ),
            ),

            # Receive the Cmd Response from the PHY.
            phy.cmdr.source.ready.eq(1),
            crc7_inserter.din.eq(phy.cmdr.source.data),
            If(phy.cmdr.source.valid,
                # On Timeout: set Cmd Error/Timeout and return to Idle.
                If(phy.cmdr.source.status == SDCARD_STREAM_STATUS_TIMEOUT,
                    NextValue(cmd_error,   1),
                    NextValue(cmd_timeout, 1),
                    # Data phase skipped for Data Cmds: set Data Error.
                    If(data_type != SDCARD_CTRL_DATA_TRANSFER_NONE,
                        NextValue(data_error, 1),
                    ),
                    datar_abort.eq(1),
                    If(zero_block_command,
                        NextValue(zero_check_valid,   1),
                        NextValue(zero_check_ok,      0),
                        NextValue(zero_check_error,   1),
                        NextValue(zero_check_timeout, 1),
                        NextValue(zero_check_crc,     0),
                        NextValue(zero_check_id,      active_command_id),
                    ),
                    NextState("IDLE")
                # On last Cmd byte:
                ).Elif(phy.cmdr.source.last,
                    # Send/Receive Data for Data Cmds (none when Block Count is 0).
                    If(active_block_count == 0,
                        NextState("IDLE")
                    ).Elif(data_type == SDCARD_CTRL_DATA_TRANSFER_WRITE,
                        NextState("DATA-WRITE")
                    ).Elif(data_type == SDCARD_CTRL_DATA_TRANSFER_READ,
                        NextState("DATA-READ")
                    # Else return to Idle.
                    ).Else(
                        NextState("IDLE")
                    ),
                    NextValue(cmd_done, 1),
                    If(zero_block_command,
                        NextValue(zero_check_valid, 1),
                        NextValue(zero_check_ok,
                            ~(cmd_crc_en & (crc7_inserter.crc != phy.cmdr.source.data[1:]))),
                        NextValue(zero_check_error,
                            cmd_crc_en & (crc7_inserter.crc != phy.cmdr.source.data[1:])),
                        NextValue(zero_check_timeout, 0),
                        NextValue(zero_check_crc,
                            cmd_crc_en & (crc7_inserter.crc != phy.cmdr.source.data[1:])),
                        NextValue(zero_check_id, active_command_id),
                    ),
                    If(cmd_type == SDCARD_CTRL_RESPONSE_LONG,
                        # 8-bit shift to expose expected 128-bit window to software.
                        NextValue(cmd_response, Cat(phy.cmdr.source.data, cmd_response)),
                    ),
                    If(cmd_crc_en & (crc7_inserter.crc != phy.cmdr.source.data[1:]),
                        # If CRC check enabled and CRC bad, set Cmd Error/CRC and return to Idle
                        NextValue(cmd_error, 1),
                        NextValue(cmd_crc,   1),
                        # Data phase skipped for Data Cmds: set Data Error.
                        If(data_type != SDCARD_CTRL_DATA_TRANSFER_NONE,
                            NextValue(data_error, 1),
                        ),
                        datar_abort.eq(1),
                        NextState("IDLE"),
                    ),
                # Else Shift Cmd Response.
                ).Else(
                    If(cmd_count == 0,
                        NextValue(cmd_count, 1),
                    ),
                    # Skip first byte for long response. Forlong response, we check 120 bits only (without CRC).
                    crc7_inserter.enable.eq(Mux(cmd_type == SDCARD_CTRL_RESPONSE_LONG, cmd_count > 0, 1)),
                    NextValue(cmd_response, Cat(phy.cmdr.source.data, cmd_response))
                )
            )
        )
        fsm.act("DATA-WRITE",
            # Send Data to the PHY.
            self.sink.connect(phy.dataw.sink),
            phy.dataw.sink.last_block.eq(data_count == (active_block_count - 1)),
            # On last PHY Data cycle:
            If(phy.dataw.sink.valid & phy.dataw.sink.ready & phy.dataw.sink.last,
                # Incremennt Data Count.
                NextValue(data_count, data_count + 1),
                # Count the block only after its final byte was accepted by the PHY.
                NextValue(data_blocks_done, data_blocks_done + 1),
                # Transfer is done when Data Count reaches Block Count.
                If(phy.dataw.sink.last_block,
                    NextState("IDLE")
                )
            ),

            # Receive Status from the PHY.
            phy.dataw.source.ready.eq(1),
            If(phy.dataw.source.valid,
                # On Timeout: set Data Timeout and return to Idle.
                If(phy.dataw.source.status == SDCARD_STREAM_STATUS_TIMEOUT,
                    NextValue(data_timeout, 1),
                    NextState("IDLE")
                # Set Data Error when Data has not been accepted.
                ).Elif(phy.dataw.source.status == SDCARD_STREAM_STATUS_CRCERROR,
                    NextValue(data_crc, 1)
                ).Elif(phy.dataw.source.status != SDCARD_STREAM_STATUS_DATAACCEPTED,
                    NextValue(data_error, 1)
                )
            )
        )
        fsm.act("DATA-READ",
            # Send Data Response information to the PHY.
            phy.datar.sink.valid.eq(data_read_count != active_block_count),
            phy.datar.sink.block_length.eq(active_block_length),
            phy.datar.sink.last.eq(data_read_count == (active_block_count - 1)),
            If(phy.datar.sink.ready,
                NextValue(data_read_count, data_read_count + 1),
            ),

            # Receive Data Response and Status from the PHY.
            If(data_read_fifo.source.valid,
                # On valid Data:
                If((data_read_fifo.source.status == SDCARD_STREAM_STATUS_OK) |
                   (data_read_fifo.source.status == SDCARD_STREAM_STATUS_CRCERROR),
                    # Receive Data and drop CRC part.
                    If(data_read_fifo.source.drop,
                        data_read_fifo.source.ready.eq(1)
                    ).Else(
                        data_read_fifo.source.connect(self.source, omit={"status", "drop"}),
                    ),
                    # On last Data:
                    If(data_read_fifo.source.last & data_read_fifo.source.ready,
                        # Increment Data Count.
                        NextValue(data_count, data_count + 1),
                        # The FIFO last beat is the end of the requested block/CRC sequence.
                        NextValue(data_blocks_done, data_blocks_done + 1),
                        # Transfer is Done when Data Count reaches Block Count.
                        If(data_count == (active_block_count - 1),
                            NextState("IDLE")
                        )
                    ),
                    If(data_read_fifo.source.status == SDCARD_STREAM_STATUS_CRCERROR,
                        NextValue(data_crc, 1),
                    ),
                # On Timeout: set Data Timeout and return to Idle.
                ).Elif(data_read_fifo.source.status == SDCARD_STREAM_STATUS_TIMEOUT,
                    NextValue(data_timeout, 1),
                    data_read_fifo.source.ready.eq(1),
                    NextState("IDLE")
                )
            )
        )
