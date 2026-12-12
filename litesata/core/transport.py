#
# This file is part of LiteSATA.
#
# Copyright (c) 2015-2019 Florent Kermarrec <florent@enjoy-digital.fr>
# SPDX-License-Identifier: BSD-2-Clause

from litesata.common import *


def test_type(name, signal):
    return signal == fis_types[name]

# Transport TX -------------------------------------------------------------------------------------

class LiteSATATransportTX(Module):
    def __init__(self, link):
        self.sink = sink = stream.Endpoint(transport_tx_description(32))

        # # #

        cmd_ndwords = max(fis_reg_h2d_header.length, fis_data_header.length)
        encoded_cmd = Signal(cmd_ndwords*32)

        counter       = Signal(max=cmd_ndwords+1)
        counter_ce    = Signal()
        counter_reset = Signal()
        self.sync += \
            If(counter_reset,
                counter.eq(0)
            ).Elif(counter_ce,
                counter.eq(counter + 1)
            )

        cmd_len       = Signal(len(counter))
        cmd_with_data = Signal()

        cmd_send  = Signal()
        data_send = Signal()
        cmd_done  = Signal()

        fis_type        = Signal(8)
        update_fis_type = Signal()

        def test_type_tx(name):
            return test_type(name, sink.type)

        self.fsm = fsm = FSM(reset_state="IDLE")
        self.submodules += fsm
        fsm.act("IDLE",
            sink.ready.eq(0),
            counter_reset.eq(1),
            update_fis_type.eq(1),
            If(sink.valid,
                If(test_type_tx("REG_H2D"),
                    NextState("SEND_CTRL_CMD")
                ).Elif(test_type_tx("DATA"),
                    NextState("SEND_DATA_CMD")
                ).Else(
                    sink.ready.eq(1)
                )
            ).Else(
                sink.ready.eq(1)
            )
        )
        self.sync += \
            If(update_fis_type, fis_type.eq(link.source.data[:8]))

        fsm.act("SEND_CTRL_CMD",
            fis_reg_h2d_header.encode(sink, encoded_cmd),
            cmd_len.eq(fis_reg_h2d_header.length-1),
            cmd_send.eq(1),
            If(cmd_done,
                sink.ready.eq(1),
                NextState("IDLE")
            )
        )
        fsm.act("SEND_DATA_CMD",
            sink.ready.eq(0),
            fis_data_header.encode(sink, encoded_cmd),
            cmd_len.eq(fis_data_header.length-1),
            cmd_with_data.eq(1),
            cmd_send.eq(1),
            If(cmd_done,
                NextState("SEND_DATA")
            )
        )
        fsm.act("SEND_DATA",
            data_send.eq(1),
            sink.ready.eq(link.sink.ready),
            If(sink.valid & sink.last & sink.ready,
                NextState("IDLE")
            )
        )

        cmd_cases = {}
        for i in range(cmd_ndwords):
            cmd_cases[i] = [link.sink.data.eq(encoded_cmd[32*i:32*(i+1)])]

        self.comb += [
            counter_ce.eq(sink.valid & link.sink.ready),
            cmd_done.eq((counter == cmd_len) &
                        link.sink.valid &
                        link.sink.ready),
            If(cmd_send,
                link.sink.valid.eq(sink.valid),
                link.sink.last.eq((counter == cmd_len) & ~cmd_with_data),
                Case(counter, cmd_cases)
            ).Elif(data_send,
                link.sink.valid.eq(sink.valid),
                link.sink.last.eq(sink.last),
                link.sink.data.eq(sink.data)
            )
        ]

# Transport RX -------------------------------------------------------------------------------------

# Depth of the control-FIS header holding queue. A complete header is pushed as one indivisible
# value and presented from a stable snapshot until the backend reads it. The default of 1 keeps the
# existing one-response-at-a-time ports unchanged; increasing it allows that many complete headers
# to be held while the backend stops reading.
transport_rx_header_depth = 1


class _HeaderHolding(Module):
    """First-word-fall-through queue for complete control headers."""
    def __init__(self, width, depth):
        self.sink_valid   = Signal()
        self.sink_ready   = Signal()
        self.sink_data    = Signal(width)
        self.source_valid = Signal()
        self.source_ready = Signal()
        self.source_data  = Signal(width)

        # # #

        storage = [Signal(width) for _ in range(depth)]
        wr_idx  = Signal(max=depth + 1)
        rd_idx  = Signal(max=depth + 1)
        level   = Signal(max=depth + 1)

        write = self.sink_valid & self.sink_ready
        read  = self.source_valid & self.source_ready

        self.comb += [
            self.sink_ready.eq(level < depth),
            self.source_valid.eq(level > 0),
            self.source_data.eq(Array(storage)[rd_idx]),
        ]

        # Array elements can be read with a dynamic index but must be written with a Case.
        storage_cases = {i: storage[i].eq(self.sink_data) for i in range(depth)}
        self.sync += [
            If(write,
                Case(wr_idx, storage_cases),
                If(wr_idx == depth - 1,
                    wr_idx.eq(0)
                ).Else(
                    wr_idx.eq(wr_idx + 1)
                )
            ),
            If(read,
                If(rd_idx == depth - 1,
                    rd_idx.eq(0)
                ).Else(
                    rd_idx.eq(rd_idx + 1)
                )
            ),
            If(write & ~read,
                level.eq(level + 1)
            ).Elif(read & ~write,
                level.eq(level - 1)
            ),
        ]


class LiteSATATransportRX(Module):
    def __init__(self, link, header_depth=transport_rx_header_depth):
        self.source = source = stream.Endpoint(transport_rx_description(32))

        # Independent receive statuses:
        # - header_receiving: a supported control header is still being received (or is waiting
        #   for a free holding slot).
        # - header_pending:   a complete control header is held for the backend.
        # - truncated:        a control FIS ended before or after its defined header length; no
        #   response is emitted for it.
        # - truncated_len:    number of dwords actually received when the bad FIS ended.
        # - empty_data:       a well-formed DATA FIS carried no payload dword.
        self.header_receiving = Signal()
        self.header_pending   = Signal()
        self.truncated        = Signal()
        self.truncated_len    = Signal(max=fis_max_dwords + 1)
        self.empty_data       = Signal()

        # # #

        cmd_ndwords = max(fis_reg_d2h_header.length,
                          fis_dma_activate_d2h_header.length,
                          fis_pio_setup_d2h_header.length,
                          fis_data_header.length)
        encoded_cmd = Signal(cmd_ndwords*32)

        # `counter` is the header slot being captured. `frame_count` counts every dword of the
        # current frame, so truncation diagnostics report the real frame length, including an
        # overlong control FIS.
        counter        = Signal(max=cmd_ndwords+1)
        counter_ce     = Signal()
        counter_reset  = Signal()
        frame_count    = Signal(max=fis_max_dwords + 1)
        frame_count_ce = Signal()
        self.sync += [
            If(counter_reset,
                counter.eq(0),
                frame_count.eq(0),
                encoded_cmd.eq(0)
            ).Elif(counter_ce,
                counter.eq(counter + 1)
            ),
            If(frame_count_ce,
                frame_count.eq(frame_count + 1)
            ),
        ]

        cmd_len = Signal(len(counter))

        cmd_receive  = Signal()
        data_receive = Signal()

        set_truncated  = Signal()
        set_empty_data = Signal()

        def test_type_rx(name):
            return test_type(name, link.source.data[:8])

        # Complete control headers are latched as one {type, fields} value. The presentation path
        # decodes only that snapshot, so fields from successive FISes can never be mixed.
        header_width = 8 + cmd_ndwords*32
        header_hold  = _HeaderHolding(header_width, header_depth)
        self.header_hold = header_hold
        self.submodules += header_hold
        self.comb += self.header_pending.eq(header_hold.source_valid)
        header_type    = header_hold.source_data[:8]
        header_encoded = header_hold.source_data[8:8 + cmd_ndwords*32]

        self.fsm = fsm = FSM(reset_state="IDLE")
        self.submodules += fsm

        fis_type        = Signal(8)
        update_fis_type = Signal()

        fsm.act("IDLE",
            link.source.ready.eq(0),
            counter_reset.eq(1),
            update_fis_type.eq(1),
            If(link.source.valid,
                If(test_type_rx("REG_D2H"),
                    NextState("RECEIVE_CTRL_CMD")
                ).Elif(test_type_rx("DMA_ACTIVATE_D2H"),
                    NextState("RECEIVE_CTRL_CMD")
                ).Elif(test_type_rx("PIO_SETUP_D2H"),
                    NextState("RECEIVE_CTRL_CMD")
                ).Elif(test_type_rx("DATA"),
                    NextState("RECEIVE_DATA_CMD"),
                ).Else(
                    # Unknown FIS: drop it up to its last dword.
                    link.source.ready.eq(1),
                    If(~link.source.last,
                        NextState("DROP")
                    )
                )
            ).Else(
                link.source.ready.eq(1)
            )
        )
        self.sync += \
            If(update_fis_type, fis_type.eq(link.source.data[:8]))

        fsm.act("DROP",
            link.source.ready.eq(1),
            If(link.source.valid & link.source.last,
                NextState("IDLE")
            )
        )
        fsm.act("RECEIVE_CTRL_CMD",
            If(test_type("REG_D2H", fis_type),
                cmd_len.eq(fis_reg_d2h_header.length-1)
            ).Elif(test_type("DMA_ACTIVATE_D2H", fis_type),
                cmd_len.eq(fis_dma_activate_d2h_header.length-1)
            ).Else(
                cmd_len.eq(fis_pio_setup_d2h_header.length-1)
            ),
            cmd_receive.eq(1),
            # Hold the link instead of dropping dwords when no complete header can be stored.
            link.source.ready.eq(header_hold.sink_ready),
            If(link.source.valid & link.source.ready,
                If(link.source.last,
                    If(counter == cmd_len,
                        NextState("PRESENT_CTRL_CMD")
                    ).Else(
                        # Early termination: discard the partial header and never present it.
                        set_truncated.eq(1),
                        NextState("IDLE")
                    )
                ).Elif(counter == cmd_len,
                    # More dwords than the defined header: drain without presenting.
                    NextState("CTRL_OVERFLOW")
                )
            )
        )
        fsm.act("CTRL_OVERFLOW",
            link.source.ready.eq(1),
            If(link.source.valid & link.source.last,
                set_truncated.eq(1),
                NextState("IDLE")
            )
        )
        fsm.act("PRESENT_CTRL_CMD",
            header_hold.sink_valid.eq(1),
            header_hold.sink_data.eq(Cat(fis_type, encoded_cmd)),
            If(header_hold.sink_ready,
                NextState("IDLE")
            )
        )
        fsm.act("RECEIVE_DATA_CMD",
            cmd_len.eq(fis_data_header.length-1),
            cmd_receive.eq(1),
            link.source.ready.eq(1),
            If(link.source.valid & link.source.ready & (counter == cmd_len),
                If(link.source.last,
                    # A DATA FIS made of its single header dword is legal empty data.
                    set_empty_data.eq(1),
                    NextState("PRESENT_EMPTY_DATA")
                ).Else(
                    NextState("PRESENT_DATA")
                )
            )
        )
        fsm.act("PRESENT_EMPTY_DATA",
            NextState("IDLE")
        )
        fsm.act("PRESENT_DATA",
            data_receive.eq(1),
            source.valid.eq(link.source.valid),
            fis_data_header.decode(encoded_cmd, source),
            source.last.eq(link.source.last),
            source.error.eq(link.source.error),
            source.data.eq(link.source.data),
            link.source.ready.eq(source.ready),
            If(source.valid & source.last & source.ready,
                NextState("IDLE")
            )
        )

        cmd_cases = {}
        for i in range(cmd_ndwords):
            cmd_cases[i] = [encoded_cmd[32*i:32*(i+1)].eq(link.source.data)]

        # Only real handshakes touch the header registers: valid=0 bubbles are ignored.
        self.comb += [
            counter_ce.eq(cmd_receive & link.source.valid & link.source.ready),
            frame_count_ce.eq(
                (cmd_receive | fsm.ongoing("CTRL_OVERFLOW")) &
                link.source.valid & link.source.ready
            ),
        ]
        self.sync += \
            If(cmd_receive & link.source.valid & link.source.ready,
                Case(counter, cmd_cases),
            )

        # A new supported frame clears the previous frame's sticky diagnostics. They remain
        # readable until that frame starts, including while the backend is not reading.
        new_frame = fsm.ongoing("IDLE") & link.source.valid & (
            test_type_rx("REG_D2H") |
            test_type_rx("DMA_ACTIVATE_D2H") |
            test_type_rx("PIO_SETUP_D2H") |
            test_type_rx("DATA")
        )

        # Present a complete control header from its stable snapshot. The DATA path owns these
        # signals in PRESENT_DATA; an empty DATA FIS emits no beat.
        self.comb += [
            If(~data_receive,
                source.valid.eq(header_hold.source_valid),
                source.last.eq(1),
                If(test_type("REG_D2H", header_type),
                    fis_reg_d2h_header.decode(header_encoded, source)
                ).Elif(test_type("DMA_ACTIVATE_D2H", header_type),
                    fis_dma_activate_d2h_header.decode(header_encoded, source)
                ).Else(
                    fis_pio_setup_d2h_header.decode(header_encoded, source)
                )
            ),
            header_hold.source_ready.eq(
                header_hold.source_valid & source.ready & ~data_receive
            ),
            self.header_receiving.eq(fsm.ongoing("RECEIVE_CTRL_CMD")),
        ]

        self.sync += [
            If(new_frame,
                self.truncated.eq(0),
                self.truncated_len.eq(0),
                self.empty_data.eq(0)
            ),
            If(set_truncated,
                self.truncated.eq(1),
                self.truncated_len.eq(frame_count + 1)
            ),
            If(set_empty_data,
                self.empty_data.eq(1)
            ),
        ]

# Transport ----------------------------------------------------------------------------------------

class LiteSATATransport(Module):
    def __init__(self, link):
        self.submodules.tx = LiteSATATransportTX(link)
        self.submodules.rx = LiteSATATransportRX(link)
        self.sink, self.source = self.tx.sink, self.rx.source
