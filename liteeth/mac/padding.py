#
# This file is part of LiteEth.
#
# Copyright (c) 2015-2021 Florent Kermarrec <florent@enjoy-digital.fr>
# Copyright (c) 2021 David Sawatzke <d-git@sawatzke.dev>
# Copyright (c) 2015 Sebastien Bourdeauducq <sb@m-labs.hk>
# Copyright (c) 2018 whitequark <whitequark@whitequark.org>
# Copyright (c) 2025 Fin Maaß <f.maass@vogl-electronic.com>
# SPDX-License-Identifier: BSD-2-Clause

import math

from liteeth.common import *

# MAC Padding Inserter -----------------------------------------------------------------------------

class LiteEthMACPaddingInserter(Module):
    def __init__(self, dw, padding):
        assert dw in [8, 16, 32, 64, 128, 256, 512]
        self.sink   = sink   = stream.Endpoint(eth_phy_description(dw))
        self.source = source = stream.Endpoint(eth_phy_description(dw))

        # # #

        padding_limit = math.ceil(padding/(dw/8))-1
        be            = (1 << ((padding - 1) % (dw//8) + 1)) - 1

        counter      = Signal(16)
        counter_done = Signal()
        self.comb += counter_done.eq(counter >= padding_limit)

        self.submodules.fsm = fsm = FSM(reset_state="IDLE")
        fsm_idle = fsm.ongoing("IDLE")

        # Per-frame lengths. The payload length counts the bytes actually accepted on the sink
        # (the zero-valued bytes of the payload are not special), the padding length is the
        # number of zero bytes the inserter has to add to reach the minimum frame length, and
        # the frame length is their sum (the length of the frame presented on source).
        lengthbits     = 16
        accepted_bytes = Signal(max=dw//8 + 1)
        payload_count  = Signal(lengthbits)
        payload_total  = Signal(lengthbits + 1)
        payload_result = Signal(lengthbits)
        in_frame       = Signal()
        have_result    = Signal()
        payload_display = Signal(lengthbits)
        padding_display = Signal(lengthbits)
        frame_display   = Signal(lengthbits)
        last_transfer   = Signal()
        reported_length = Signal(lengthbits)
        result_length   = Signal(lengthbits)
        counted_length  = Signal(lengthbits)

        # Optional producer-side length fields. They are not part of the frame layout, so they
        # do not change existing endpoint connections, but producers and monitors can use them.
        sink.length         = Signal(lengthbits)
        sink.payload_length = Signal(lengthbits)
        sink.padding_length = Signal(lengthbits)
        sink.frame_length   = Signal(lengthbits)

        self.comb += [
            accepted_bytes.eq(stream.byte_count(sink.be)),
            payload_total.eq(payload_count + accepted_bytes),
            last_transfer.eq(sink.valid & sink.ready & sink.last),
            counted_length.eq(Mux(in_frame, payload_total,
                Mux(fsm_idle & sink.valid, accepted_bytes, payload_result))),
            # A zero-valued payload byte is counted like any other; only the accepted byte
            # enables distinguish payload bytes from bytes this stage adds.
            reported_length.eq(counted_length),
            result_length.eq(Mux(sink.length != 0, sink.length, reported_length)),
        ]
        self.comb += [
            # During a frame, include the beat currently being accepted. After the last beat,
            # keep the result until the first beat of the next frame is accepted, so a stalled
            # last word cannot expose the next frame's length.
            payload_display.eq(Mux(have_result | in_frame | (fsm_idle & sink.valid),
                reported_length, 0)),
            padding_display.eq(Mux(in_frame | (fsm_idle & sink.valid) | have_result,
                Mux(payload_display < padding, padding - payload_display, 0),
                0)),
            frame_display.eq(Mux(in_frame | (fsm_idle & sink.valid) | have_result,
                Mux(payload_display < padding, padding, payload_display),
                0)),
        ]

        # Keep the per-frame lengths readable without changing the frame stream. These are
        # plain attributes (not payload/param fields), so existing pipelines keep their layout.
        source.length         = frame_display
        source.payload_length = payload_display
        source.padding_length = padding_display
        source.frame_length   = frame_display
        source.padded_length  = frame_display
        source.wire_length    = frame_display
        source.padding        = padding_display
        source.payload_bytes  = payload_display
        source.padding_bytes  = padding_display
        source.actual_length  = payload_display
        source.total_length   = frame_display
        source.payload_last   = Signal()

        # Two independent results, each with its own valid/ack handshake. An acknowledgement
        # of one length must not clear the other result.
        self.payload_length       = payload_display
        self.padding_length       = padding_display
        self.frame_length         = frame_display
        self.padded_length        = frame_display
        self.length               = frame_display
        self.padding              = padding_display
        self.wire_length          = frame_display
        self.actual_length        = payload_display
        self.total_length         = frame_display

        self.payload_length_value = Signal(lengthbits)
        self.padding_length_value = Signal(lengthbits)
        self.frame_length_value   = Signal(lengthbits)
        self.payload_length_valid = Signal()
        self.padding_length_valid = Signal()
        self.frame_length_valid   = Signal()
        self.payload_length_ready = Signal()
        self.padding_length_ready = Signal()
        self.frame_length_ready   = Signal()

        self.length_valid = self.frame_length_valid
        self.padding_valid = self.padding_length_valid
        self.length_ready = self.frame_length_ready
        self.padding_ready = self.padding_length_ready
        self.length_ack = self.frame_length_ready
        self.padding_ack = self.padding_length_ready

        # Let the length Signals also be consumed like one-field result streams. The values stay
        # plain Signals (so "yield dut.length" works), while valid/ready expose the independent
        # result handshakes.
        for value, valid, ready in [
            (payload_display, self.payload_length_valid, self.payload_length_ready),
            (padding_display, self.padding_length_valid, self.padding_length_ready),
            (frame_display,   self.frame_length_valid,   self.frame_length_ready),
        ]:
            value.value  = value
            value.length = value
            value.valid  = valid
            value.ready  = ready

        self.comb += source.payload_last.eq(fsm_idle & sink.valid & sink.last)
        fsm.act("IDLE",
            sink.connect(source),
            If(sink.last,
                # Padding bytes are zero, including lanes in a partially occupied word.
                *[If(~sink.be[i], source.data[8*i:8*(i+1)].eq(0)) for i in range(dw//8)],
                If(~counter_done,
                    source.last.eq(0),
                    source.be.eq((1 << (dw//8)) - 1),
                ).Elif((counter == padding_limit) & (be > sink.be),
                    source.be.eq(be),
                ),
            ),
            If(source.valid & source.ready,
                NextValue(counter, counter + 1),
                If(sink.last,
                    NextValue(payload_count, 0),
                    If(~counter_done,
                        NextState("PADDING"),
                    ).Else(
                        NextValue(counter, 0),
                    )
                ).Else(
                    NextValue(payload_count, Mux(in_frame, payload_total, accepted_bytes)),
                    NextValue(in_frame, 1),
                )
            )
        )
        fsm.act("PADDING",
            source.valid.eq(1),
            source.be.eq((1 << (dw//8)) - 1),
            If(counter_done,
                source.be.eq(be),
                source.last.eq(1)),
            source.data.eq(0),
            If(source.valid & source.ready,
                NextValue(counter, counter + 1),
                If(counter_done,
                    NextValue(counter, 0),
                    NextState("IDLE")
                )
            )
        )

        # Latch one result per completed frame. The result registers are independent from the
        # running counters, so a later frame cannot change an earlier result until it completes.
        self.sync += [
            If(last_transfer,
                payload_result.eq(result_length),
                payload_count.eq(0),
                in_frame.eq(0),
                have_result.eq(1),
                self.payload_length_value.eq(result_length),
                self.padding_length_value.eq(Mux(result_length < padding,
                    padding - result_length, 0)),
                self.frame_length_value.eq(Mux(result_length < padding,
                    padding, result_length)),
            ),
        ]
        self.payload_length_result = self.payload_length_value
        self.padding_length_result = self.padding_length_value
        self.frame_length_result   = self.frame_length_value
        self.length_result         = self.frame_length_value
        self.padding_result        = self.padding_length_value
        self.frame_result          = self.frame_length_value
        self.length_value          = self.frame_length_value
        self.padding_value         = self.padding_length_value
        self.frame_value           = self.frame_length_value
        self.payload_bytes         = self.payload_length_value
        self.padding_bytes         = self.padding_length_value
        self.frame_bytes           = self.frame_length_value
        self.padded_bytes          = self.frame_length_value

        # Rows of results are independent. Acknowledging one row only retires that row; the
        # other rows stay valid with their own values, even if the values happen to be equal.
        self.sync += [
            If(last_transfer,
                self.payload_length_valid.eq(1),
            ).Elif(self.payload_length_valid & self.payload_length_ready,
                self.payload_length_valid.eq(0),
            ),
            If(last_transfer,
                self.padding_length_valid.eq(1),
            ).Elif(self.padding_length_valid & self.padding_length_ready,
                self.padding_length_valid.eq(0),
            ),
            If(last_transfer,
                self.frame_length_valid.eq(1),
            ).Elif(self.frame_length_valid & self.frame_length_ready,
                self.frame_length_valid.eq(0),
            ),
        ]


# MAC Padding Checker ------------------------------------------------------------------------------

class LiteEthMACPaddingChecker(Module):
    def __init__(self, dw, packet_min_length, eth_mtu=eth_mtu_default):
        self.sink   = sink   = stream.Endpoint(eth_phy_description(dw))
        self.source = source = stream.Endpoint(eth_phy_description(dw))

        # # #

        # drop the packet when
        # payload size < minimum ethernet payload size

        # Count with enough headroom for an oversized frame: a wrapped counter would make a
        # long frame look short at its last beat. The increment covers one full wide word.
        length     = Signal(32)
        length_inc = Signal(max=dw//8 + 1)

        self.length                = length
        self.length_value          = Signal(32)
        self.length_valid          = Signal()
        self.length_ready          = Signal()
        self.payload_length_value  = self.length_value
        self.frame_length_value    = self.length_value
        self.payload_length_valid  = self.length_valid
        self.frame_length_valid    = self.length_valid
        self.payload_length_ready  = self.length_ready
        self.frame_length_ready    = self.length_ready

        # Count valid bytes.
        self.comb += length_inc.eq(stream.byte_count(sink.be))

        self.sync += [
            If(sink.valid & sink.ready,
                If(sink.last,
                    self.length_value.eq(length + length_inc),
                    length.eq(0),
                ).Else(
                    length.eq(length + length_inc)
                )
            )
        ]
        self.sync += [
            If(sink.valid & sink.ready & sink.last,
                self.length_valid.eq(1),
            ).Elif(self.length_valid & self.length_ready,
                self.length_valid.eq(0),
            ),
        ]

        self.comb += [
            sink.connect(source, omit={"error"}),

            If(sink.valid & sink.last & ((length + length_inc) < packet_min_length),
                source.error.eq(Replicate(1, dw//8)),
            ).Else(
                source.error.eq(sink.error),
            )
        ]
