#
# This file is part of LiteSPI.
#
# Copyright (c) 2026 LiteSPI Developers
# SPDX-License-Identifier: BSD-2-Clause

from migen import *

from litex.gen import *
from litex.soc.interconnect import stream


class MMAPWritePageTracker(LiteXModule):
    """Fixed-capacity observer for MMAP flash page-program transactions.

    The tracker is observe-only. The MMAP FSM pulses ``start`` when a page program command gets
    its address phase, ``byte_tick`` for each programmed byte and ``complete`` when WIP reports
    that the program has finished. A completed transaction is stored as one coherent record in a
    fixed-depth FIFO. A slow record reader only fills the FIFO; it never applies backpressure to
    the MMAP or SPI channel. Overflow is sticky and counted so software can determine that records
    were lost without confusing that observation loss with a write failure.

    The current transaction has an explicit state separate from its sequence number and payload
    summary: an unused tracker is empty, a started transaction is pending and a completed
    transaction whose data may be zero is done.
    """

    STATE_EMPTY   = 0
    STATE_PENDING = 1
    STATE_DONE    = 2

    def __init__(self, page_size, total_pages, record_depth=16, sequence_width=16):
        self.page_size      = page_size
        self.record_depth   = record_depth
        self.sequence_width = sequence_width

        self.start          = Signal()
        self.start_address  = Signal(32)
        self.byte_tick      = Signal()
        self.byte_data      = Signal(8)
        self.complete       = Signal()
        self.pop            = Signal()
        self.clear_overflow = Signal()

        page_width   = max(1, bits_for(max(1, total_pages - 1)))
        offset_width = log2_int(page_size) if (page_size & (page_size - 1)) == 0 else bits_for(page_size - 1)
        length_width = bits_for(page_size)

        self.page_width   = page_width
        self.offset_width = offset_width
        self.length_width = length_width
        self.power_of_two_page = (page_size & (page_size - 1)) == 0

        self.state           = Signal(2, reset=self.STATE_EMPTY)
        self.sequence        = Signal(sequence_width, reset=0)
        self.completed      = Signal(sequence_width, reset=0)
        self.active_sequence = Signal(sequence_width, reset=0)
        self.active_address  = Signal(32, reset=0)
        self.active_page    = Signal(page_width, reset=0)
        self.active_offset  = Signal(offset_width, reset=0)
        self.active_length  = Signal(length_width, reset=0)
        self.active_first   = Signal(8, reset=0)

        self.overflow = Signal(reset=0)
        self.dropped  = Signal(sequence_width, reset=0)

        record_layout = [
            ("sequence",   sequence_width),
            ("address",    32),
            ("page",       page_width),
            ("offset",     offset_width),
            ("length",     length_width),
            ("first_data", 8),
        ]
        self.record_layout = record_layout

        self.events = events = stream.SyncFIFO(record_layout, record_depth)
        self.event          = events.source
        self.event_occupancy = events.level
        self.event_empty    = Signal(reset=1)
        self.event_full      = Signal(reset=0)

        if self.power_of_two_page:
            page_value   = self.start_address[offset_width:offset_width + page_width]
            offset_value = self.start_address[:offset_width]
        else:
            page_value   = 0
            offset_value = 0

        page_decode   = Signal(page_width)
        offset_decode = Signal(offset_width)
        self.comb += [
            page_decode.eq(page_value),
            offset_decode.eq(offset_value),
            self.event_empty.eq(~events.source.valid),
            self.event_full.eq(~events.sink.ready),
            events.source.ready.eq(self.pop),
        ]

        push_record = self.complete & events.sink.ready
        self.comb += [
            events.sink.valid.eq(push_record),
            events.sink.sequence.eq(self.active_sequence),
            events.sink.address.eq(self.active_address),
            events.sink.page.eq(self.active_page),
            events.sink.offset.eq(self.active_offset),
            events.sink.length.eq(self.active_length),
            events.sink.first_data.eq(self.active_first),
        ]

        max_count = (1 << sequence_width) - 1
        self.sync += [
            If(self.clear_overflow,
                self.overflow.eq(0),
            ),
            If(self.start,
                self.state.eq(self.STATE_PENDING),
                self.active_sequence.eq(self.sequence),
                self.sequence.eq(self.sequence + 1),
                self.active_address.eq(self.start_address),
                self.active_page.eq(page_decode),
                self.active_offset.eq(offset_decode),
                self.active_length.eq(0),
                self.active_first.eq(0),
            ).Elif(self.byte_tick,
                self.active_length.eq(self.active_length + 1),
                If(self.active_length == 0,
                    self.active_first.eq(self.byte_data),
                ),
            ),
            If(self.complete,
                self.state.eq(self.STATE_DONE),
                self.completed.eq(self.completed + 1),
                If(~events.sink.ready,
                    self.overflow.eq(1),
                    If(self.dropped < max_count,
                        self.dropped.eq(self.dropped + 1),
                    ),
                ),
            ),
        ]
