#
# This file is part of LiteSDCard.
#
# Copyright (c) 2020-2023 Florent Kermarrec <florent@enjoy-digital.fr>
# SPDX-License-Identifier: BSD-2-Clause

from migen import *

from litex.gen import *

from litex.soc.interconnect.csr import *
from litex.soc.interconnect import stream

from litex.soc.cores.dma import WishboneDMAReader, WishboneDMAWriter

# Wishbone DMA with transfer bookkeeping -----------------------------------------------------------

class SDWishboneDMAReader(WishboneDMAReader):
    """Wishbone DMA reader with separate accepted/confirmed ranges.

    ``accepted`` counts the bytes taken from memory in the current (or last) run,
    ``confirmed`` counts the bytes delivered to the card-side stream in whole
    confirmation blocks (512 bytes by default for full-size transfers).  A
    disabled transfer keeps both values and its configuration, so enabling the
    same ``base``/``length`` again resumes at the confirmed block instead of
    replaying the part already handed to the card.  The prefetched, unconfirmed
    tail is dropped on disable, as before.
    """
    def __init__(self, bus, endianness="little", fifo_depth=16, block_length=0, **kwargs):
        kwargs.pop("with_csr", None)
        WishboneDMAReader.__init__(
            self,
            bus,
            endianness  = endianness,
            fifo_depth  = fifo_depth,
            with_csr    = False,
            **kwargs,
        )
        self.confirm = Signal()
        self.add_resumable_ctrl(block_length=block_length)
        self.add_resumable_csr()

    def add_resumable_ctrl(self, default_base=0, default_length=0, default_enable=0, default_loop=0, block_length=0):
        self.base   = Signal(64, reset=default_base)
        self.length = Signal(32, reset=default_length)
        self.enable = Signal(reset=default_enable)
        self.done   = Signal()
        self.error  = Signal()
        self.loop   = Signal(reset=default_loop)
        self.offset = Signal(32)

        # Transfer bookkeeping.
        self.accepted          = Signal(32)
        self.confirmed         = Signal(32)
        self.confirmed_bytes   = Signal(32)
        self.accepted_round    = Signal(32)
        self.confirmed_round   = Signal(32)
        self.in_flight         = Signal(32)
        self.resumed           = Signal()
        self.complete          = Signal()
        self.accepted_range    = self.accepted
        self.confirmed_range   = self.confirmed
        self.committed         = self.confirmed
        self.acked             = self.confirmed
        self.inflight          = self.in_flight
        self.accepted_words    = Signal(32)
        self.confirmed_words   = Signal(32)
        self.accept_strobe     = Signal()
        self.confirm_strobe    = Signal()

        # # #

        shift      = log2_int(self.bus.data_width//8)
        word_bytes = self.bus.data_width//8
        if block_length:
            if block_length & (block_length - 1):
                raise ValueError("block_length must be a power of two")
            confirm_shift = max(log2_int(block_length), shift)
        else:
            confirm_shift = None
        self.block_length  = block_length
        self.block_granule = (1 << confirm_shift) if confirm_shift is not None else 0

        def _round(value, length):
            if confirm_shift is not None:
                return ((value >> confirm_shift) << confirm_shift) if confirm_shift else value
            word_rounded = ((value >> shift) << shift) if shift else value
            block_rounded = (value >> 9) << 9
            return Mux(length >= 512, block_rounded, word_rounded)

        base         = Signal(self.bus.adr_width)
        length       = Signal(self.bus.adr_width)
        unaligned    = Signal()
        if shift:
            self.comb += [
                base.eq(self.base[shift:]),
                length.eq(self.length[shift:]),
                unaligned.eq((self.base[:shift] != 0) | (self.length[:shift] != 0)),
            ]
        else:
            self.comb += [
                base.eq(self.base),
                length.eq(self.length),
                unaligned.eq(0),
            ]

        # Last stopped run.  The snapshot is only updated while enabled, so a
        # disable freezes the result even if software changes base/length.
        snap_valid           = Signal()
        snap_base            = Signal(64)
        snap_length          = Signal(32)
        snap_accepted        = Signal(32)
        snap_confirmed       = Signal(32)
        snap_confirmed_bytes = Signal(32)
        snap_accepted_round  = Signal(32)
        snap_confirmed_round = Signal(32)
        snap_offset          = Signal(32)
        self.snap_offset     = snap_offset
        self.snap_confirmed  = snap_confirmed
        self.snap_accepted   = snap_accepted
        self.snap_confirmed_bytes = snap_confirmed_bytes

        # Current run.
        enable_d       = Signal()
        start_pulse    = Signal()
        start_pending  = Signal()
        resume_now     = Signal()
        resume_start   = Signal(32)
        start_skip     = Signal(32)
        active_start   = Signal(32)
        active_length  = Signal(32)
        active_start_w = Signal(self.bus.adr_width)
        active_words   = Signal(32)
        active_words_w = Signal(self.bus.adr_width)
        round_accepted = Signal(32)
        round_confirmed = Signal(32)
        live_accepted  = Signal(32)
        live_confirmed = Signal(32)
        accepted_sum   = Signal(33)
        confirmed_sum  = Signal(33)
        self.resume_start = active_start
        self.resume_start_comb = resume_start
        self.active_start = active_start
        self.active_start_word = active_start_w
        self.active_words = active_words_w
        self.start_pending = start_pending

        self.sync += enable_d.eq(self.enable)
        self.comb += [
            start_pulse.eq(self.enable & ~enable_d),
            resume_now.eq(
                snap_valid &
                (self.base == snap_base) &
                (self.length == snap_length) &
                (live_confirmed != 0) &
                (live_confirmed < snap_length)
            ),
            resume_start.eq(Mux(resume_now,
                _round(live_confirmed, self.length),
                0,
            )),
            start_skip.eq(0),
            active_words.eq(Mux(resume_now,
                (self.length - resume_start + (word_bytes - 1)) >> shift,
                length,
            )),
        ]
        # A byte is confirmed when the card side accepts it on the outer stream.
        self.sync += [
            If(~self.enable,
                start_pending.eq(0),
            ),
            If(start_pulse,
                active_start.eq(resume_start),
                active_length.eq(self.length),
                active_start_w.eq(base + (resume_start >> shift)),
                active_words_w.eq(active_words),
                round_accepted.eq(0),
                round_confirmed.eq(0),
                start_pending.eq(1),
                snap_base.eq(self.base),
                snap_length.eq(self.length),
                snap_valid.eq(1),
                self.resumed.eq(resume_now),
            ),
            If(self.sink.valid & self.sink.ready,
                round_accepted.eq(round_accepted + word_bytes),
            ),
            If(self.confirm & self.enable,
                round_confirmed.eq(round_confirmed + 1),
            ),
            # Freeze the result of the last enabled cycle.
            If(snap_valid,
                snap_accepted.eq(live_accepted),
                snap_confirmed.eq(live_confirmed),
                snap_confirmed_bytes.eq(Mux(confirmed_sum > active_length, active_length, confirmed_sum)),
                snap_accepted_round.eq(round_accepted),
                snap_confirmed_round.eq(round_confirmed),
                snap_offset.eq(self.offset),
            ),
        ]

        self.comb += [
            accepted_sum.eq(active_start + round_accepted),
            confirmed_sum.eq(active_start + round_confirmed),
            live_accepted.eq(Mux(accepted_sum > active_length, active_length, accepted_sum)),
            live_confirmed.eq(Mux(confirmed_sum > active_length, active_length,
                _round(confirmed_sum, active_length),
            )),
            self.confirmed_bytes.eq(Mux(confirmed_sum > active_length, active_length, confirmed_sum)),
            self.accepted_words.eq(self.accepted >> shift),
            self.confirmed_words.eq(self.confirmed >> shift),
            self.accept_strobe.eq(self.sink.valid & self.sink.ready),
            self.confirm_strobe.eq(self.confirm & self.enable),
        ]

        self.comb += [
            self.accepted.eq(live_accepted),
            self.confirmed.eq(live_confirmed),
            self.accepted_round.eq(Mux(live_accepted > active_start, live_accepted - active_start, 0)),
            self.confirmed_round.eq(Mux(live_confirmed > active_start, live_confirmed - active_start, 0)),
            self.in_flight.eq(Mux(live_accepted > live_confirmed,
                live_accepted - live_confirmed, 0)),
            self.complete.eq(
                self.enable &
                (live_accepted == active_length) &
                (live_confirmed == active_length)
            ),
        ]

        # Flow control.  Assign every driven field in every state, so the
        # generated logic has no incomplete combinational assignment.
        self.fsm = fsm = ResetInserter()(FSM(reset_state="IDLE"))
        self.comb += fsm.reset.eq(~self.enable)
        fsm.act("IDLE",
            self.sink.valid.eq(0),
            self.sink.last.eq(0),
            self.sink.address.eq(0),
            self.done.eq(0),
            self.error.eq(0),
            NextValue(self.offset, 0),
            If(start_pending,
                NextValue(start_pending, 0),
                If(unaligned,
                    NextState("ERROR"),
                ).Elif(active_words_w == 0,
                    NextState("DONE"),
                ).Else(
                    NextState("RUN"),
                )
            )
        )
        fsm.act("RUN",
            self.sink.valid.eq(1),
            self.sink.last.eq(self.offset + 1 == active_words_w),
            self.sink.address.eq(active_start_w + self.offset),
            self.done.eq(0),
            self.error.eq(0),
            If(self.sink.valid & self.sink.ready,
                NextValue(self.offset, self.offset + 1),
                If(self.sink.last,
                    If(self.loop,
                        NextValue(self.offset, 0),
                    ).Else(
                        NextState("DONE"),
                    )
                )
            )
        )
        fsm.act("DONE",
            self.sink.valid.eq(0),
            self.sink.last.eq(0),
            self.sink.address.eq(0),
            self.done.eq(1),
            self.error.eq(0),
        )
        fsm.act("ERROR",
            self.sink.valid.eq(0),
            self.sink.last.eq(0),
            self.sink.address.eq(0),
            self.done.eq(1),
            self.error.eq(1),
        )

    def add_resumable_csr(self, default_base=0, default_length=0, default_enable=0, default_loop=0):
        self._base     = CSRStorage(64, reset=default_base,   description="DMA Reader base address.")
        self._length   = CSRStorage(32, reset=default_length, description="DMA Reader transfer length in bytes.")
        self._enable   = CSRStorage(reset=default_enable,     description="DMA Reader enable.")
        self._done     = CSRStatus(1,                         description="DMA Reader transfer done.")
        self._loop     = CSRStorage(reset=default_loop,       description="DMA Reader loop enable.")
        self._offset   = CSRStatus(32,                        description="DMA Reader current transfer offset.")
        self._error    = CSRStatus(1, description="DMA Reader rejected a non-word-aligned base or length. Cleared when disabled.")
        self._accepted = CSRStatus(32, description="DMA Reader bytes accepted from memory in the last transfer.")
        self._confirmed = CSRStatus(32, description="DMA Reader bytes confirmed by the card side in the last transfer.")
        self._confirmed_bytes = CSRStatus(32, description="DMA Reader bytes delivered to the card side, without the partial-word rounding of confirmed.")
        self._accepted_round  = CSRStatus(32, description="DMA Reader bytes accepted from memory in this run.")
        self._confirmed_round = CSRStatus(32, description="DMA Reader bytes confirmed by the card side in this run.")
        self._in_flight       = CSRStatus(32, description="DMA Reader accepted bytes not yet confirmed by the card side.")
        self._resumed         = CSRStatus(1,  description="DMA Reader resumed an interrupted transfer.")

        # # #

        self.comb += [
            self.base.eq(self._base.storage),
            self.length.eq(self._length.storage),
            self.enable.eq(self._enable.storage),
            self.loop.eq(self._loop.storage),
            self._done.status.eq(self.done),
            self._offset.status.eq(self.offset),
            self._error.status.eq(self.error),
            self._accepted.status.eq(self.accepted),
            self._confirmed.status.eq(self.confirmed),
            self._confirmed_bytes.status.eq(self.confirmed_bytes),
            self._accepted_round.status.eq(self.accepted_round),
            self._confirmed_round.status.eq(self.confirmed_round),
            self._in_flight.status.eq(self.in_flight),
            self._resumed.status.eq(self.resumed),
        ]


class SDWishboneDMAWriter(WishboneDMAWriter):
    """Wishbone DMA writer with separate accepted/confirmed ranges.

    ``accepted`` counts the bytes admitted from the card side,
    ``confirmed`` counts the bytes committed to memory in whole confirmation
    blocks (512 bytes by default for full-size transfers).  Re-enabling the same
    ``base``/``length`` resumes at the confirmed block, so blocks already written
    are not written again.
    """
    def __init__(self, bus, endianness="little", block_length=0, **kwargs):
        kwargs.pop("with_csr", None)
        WishboneDMAWriter.__init__(
            self,
            bus,
            endianness = endianness,
            with_csr   = False,
            **kwargs,
        )
        self.accept       = Signal()
        self.source_valid = Signal()
        self.running      = Signal()
        self.add_resumable_ctrl(block_length=block_length)
        self.add_resumable_csr()

    def add_resumable_ctrl(self, default_base=0, default_length=0, default_enable=0, default_loop=0, block_length=0):
        self.base   = Signal(64, reset=default_base)
        self.length = Signal(32, reset=default_length)
        self.enable = Signal(reset=default_enable)
        self.done   = Signal()
        self.error  = Signal()
        self.loop   = Signal(reset=default_loop)
        self.offset = Signal(32)

        self.accepted          = Signal(32)
        self.confirmed         = Signal(32)
        self.accepted_round    = Signal(32)
        self.confirmed_round   = Signal(32)
        self.in_flight         = Signal(32)
        self.resumed           = Signal()
        self.complete          = Signal()
        self.accepted_range    = self.accepted
        self.confirmed_range   = self.confirmed
        self.committed         = self.confirmed
        self.acked             = self.confirmed
        self.inflight          = self.in_flight
        self.accepted_words    = Signal(32)
        self.confirmed_words   = Signal(32)
        self.accept_strobe     = Signal()
        self.confirm_strobe    = Signal()

        # # #

        shift      = log2_int(self.bus.data_width//8)
        word_bytes = self.bus.data_width//8
        if block_length:
            if block_length & (block_length - 1):
                raise ValueError("block_length must be a power of two")
            confirm_shift = max(log2_int(block_length), shift)
        else:
            confirm_shift = None
        self.block_length  = block_length
        self.block_granule = (1 << confirm_shift) if confirm_shift is not None else 0

        def _round(value, length):
            if confirm_shift is not None:
                return ((value >> confirm_shift) << confirm_shift) if confirm_shift else value
            word_rounded = ((value >> shift) << shift) if shift else value
            block_rounded = (value >> 9) << 9
            return Mux(length >= 512, block_rounded, word_rounded)

        base      = Signal(self.bus.adr_width)
        length    = Signal(self.bus.adr_width)
        unaligned = Signal()
        if shift:
            self.comb += [
                base.eq(self.base[shift:]),
                length.eq(self.length[shift:]),
                unaligned.eq((self.base[:shift] != 0) | (self.length[:shift] != 0)),
            ]
        else:
            self.comb += [
                base.eq(self.base),
                length.eq(self.length),
                unaligned.eq(0),
            ]

        snap_valid           = Signal()
        snap_base            = Signal(64)
        snap_length          = Signal(32)
        snap_accepted        = Signal(32)
        snap_confirmed       = Signal(32)
        snap_accepted_round  = Signal(32)
        snap_confirmed_round = Signal(32)
        snap_offset          = Signal(32)
        self.snap_offset     = snap_offset
        self.snap_confirmed  = snap_confirmed
        self.snap_accepted   = snap_accepted

        enable_d        = Signal()
        start_pulse     = Signal()
        start_pending   = Signal()
        resume_now      = Signal()
        resume_start    = Signal(32)
        active_start    = Signal(32)
        active_length   = Signal(32)
        active_start_w  = Signal(self.bus.adr_width)
        active_words    = Signal(32)
        active_words_w  = Signal(self.bus.adr_width)
        round_accepted  = Signal(32)
        round_confirmed = Signal(32)
        live_accepted   = Signal(32)
        live_confirmed  = Signal(32)
        accepted_sum    = Signal(33)
        confirmed_sum   = Signal(33)
        resume_start_w  = Signal(32)
        self.resume_start = active_start
        self.resume_start_comb = resume_start
        self.active_start = active_start
        self.active_start_word = active_start_w
        self.active_words = active_words_w
        self.start_pending = start_pending

        self.sync += enable_d.eq(self.enable)
        self.comb += [
            start_pulse.eq(self.enable & ~enable_d),
            resume_now.eq(
                snap_valid &
                (self.base == snap_base) &
                (self.length == snap_length) &
                (live_confirmed != 0) &
                (live_confirmed < snap_length)
            ),
            # Only whole bus words are committed; keep a partial word in the
            # new run, since it was never written.
            resume_start_w.eq(_round(live_confirmed, self.length)),
            resume_start.eq(Mux(resume_now, resume_start_w, 0)),
            active_words.eq(Mux(resume_now, (self.length - resume_start) >> shift, length)),
        ]
        self.sync += [
            If(~self.enable,
                start_pending.eq(0),
            ),
            If(start_pulse,
                active_start.eq(resume_start),
                active_length.eq(self.length),
                active_start_w.eq(base + (resume_start >> shift)),
                active_words_w.eq(active_words),
                round_accepted.eq(0),
                round_confirmed.eq(0),
                start_pending.eq(1),
                snap_base.eq(self.base),
                snap_length.eq(self.length),
                snap_valid.eq(1),
                self.resumed.eq(resume_now),
            ),
            If(self.accept & self.enable,
                round_accepted.eq(round_accepted + 1),
            ),
            If(self.sink.valid & self.sink.ready,
                round_confirmed.eq(round_confirmed + word_bytes),
            ),
            If(snap_valid,
                snap_accepted.eq(live_accepted),
                snap_confirmed.eq(live_confirmed),
                snap_accepted_round.eq(round_accepted),
                snap_confirmed_round.eq(round_confirmed),
                snap_offset.eq(self.offset),
            ),
        ]

        self.comb += [
            accepted_sum.eq(active_start + round_accepted),
            confirmed_sum.eq(active_start + round_confirmed),
            live_accepted.eq(Mux(accepted_sum > active_length, active_length, accepted_sum)),
            live_confirmed.eq(Mux(confirmed_sum > active_length, active_length,
                _round(confirmed_sum, active_length))),
        ]

        self.comb += [
            self.accepted.eq(live_accepted),
            self.confirmed.eq(live_confirmed),
            self.accepted_round.eq(Mux(live_accepted > active_start, live_accepted - active_start, 0)),
            self.confirmed_round.eq(Mux(live_confirmed > active_start, live_confirmed - active_start, 0)),
            self.in_flight.eq(Mux(live_accepted > live_confirmed,
                live_accepted - live_confirmed, 0)),
            self.complete.eq(
                self.enable &
                (live_accepted == active_length) &
                (live_confirmed == active_length)
            ),
            self.accepted_words.eq(self.accepted >> shift),
            self.confirmed_words.eq(self.confirmed >> shift),
            self.accept_strobe.eq(self.accept & self.enable),
            self.confirm_strobe.eq(self.sink.valid & self.sink.ready),
        ]

        self.fsm = fsm = ResetInserter()(FSM(reset_state="IDLE"))
        self.comb += fsm.reset.eq(~self.enable)
        fsm.act("IDLE",
            self.sink.valid.eq(0),
            self.sink.last.eq(0),
            self.sink.address.eq(0),
            self.running.eq(0),
            self.done.eq(0),
            self.error.eq(0),
            NextValue(self.offset, 0),
            If(start_pending,
                NextValue(start_pending, 0),
                If(unaligned,
                    NextState("ERROR"),
                ).Elif(active_words_w == 0,
                    NextState("DONE"),
                ).Else(
                    NextState("RUN"),
                )
            )
        )
        fsm.act("RUN",
            self.sink.valid.eq(self.source_valid),
            self.sink.last.eq(self.offset + 1 == active_words_w),
            self.sink.address.eq(active_start_w + self.offset),
            self.running.eq(1),
            self.done.eq(0),
            self.error.eq(0),
            If(self.sink.valid & self.sink.ready,
                NextValue(self.offset, self.offset + 1),
                If(self.sink.last,
                    If(self.loop,
                        NextValue(self.offset, 0),
                    ).Else(
                        NextState("DONE"),
                    )
                )
            )
        )
        fsm.act("DONE",
            self.sink.valid.eq(0),
            self.sink.last.eq(0),
            self.sink.address.eq(0),
            self.running.eq(0),
            self.done.eq(1),
            self.error.eq(0),
        )
        fsm.act("ERROR",
            self.sink.valid.eq(0),
            self.sink.last.eq(0),
            self.sink.address.eq(0),
            self.running.eq(0),
            self.done.eq(1),
            self.error.eq(1),
        )

    def add_resumable_csr(self, default_base=0, default_length=0, default_enable=0, default_loop=0):
        self._base     = CSRStorage(64, reset=default_base,   description="DMA Writer base address.")
        self._length   = CSRStorage(32, reset=default_length, description="DMA Writer transfer length in bytes.")
        self._enable   = CSRStorage(reset=default_enable,     description="DMA Writer enable.")
        self._done     = CSRStatus(1,                         description="DMA Writer transfer done.")
        self._loop     = CSRStorage(reset=default_loop,       description="DMA Writer loop enable.")
        self._offset   = CSRStatus(32,                        description="DMA Writer current transfer offset.")
        self._error    = CSRStatus(1, description="DMA Writer rejected a non-word-aligned base or length. Cleared when disabled.")
        self._accepted = CSRStatus(32, description="DMA Writer bytes admitted from the card side in the last transfer.")
        self._confirmed = CSRStatus(32, description="DMA Writer bytes committed to memory in the last transfer.")
        self._confirmed_bytes = CSRStatus(32, description="DMA Writer bytes committed to memory in the last transfer.")
        self._accepted_round  = CSRStatus(32, description="DMA Writer bytes admitted from the card side in this run.")
        self._confirmed_round = CSRStatus(32, description="DMA Writer bytes committed to memory in this run.")
        self._in_flight       = CSRStatus(32, description="DMA Writer admitted bytes not yet committed to memory.")
        self._resumed         = CSRStatus(1,  description="DMA Writer resumed an interrupted transfer.")

        # # #

        self.comb += [
            self.base.eq(self._base.storage),
            self.length.eq(self._length.storage),
            self.enable.eq(self._enable.storage),
            self.loop.eq(self._loop.storage),
            self._done.status.eq(self.done),
            self._offset.status.eq(self.offset),
            self._error.status.eq(self.error),
            self._accepted.status.eq(self.accepted),
            self._confirmed.status.eq(self.confirmed),
            self._confirmed_bytes.status.eq(self.confirmed),
            self._accepted_round.status.eq(self.accepted_round),
            self._confirmed_round.status.eq(self.confirmed_round),
            self._in_flight.status.eq(self.in_flight),
            self._resumed.status.eq(self.resumed),
        ]

# SD Block2Mem DMA ---------------------------------------------------------------------------------

class SDBlock2MemDMA(LiteXModule):
    """Block to Memory DMA

    Receive a stream of blocks and write it to memory through DMA.
    """
    def __init__(self, bus, endianness, fifo_depth=512, block_length=0):
        self.bus  = bus
        self.sink = stream.Endpoint([("data", 8)])
        self.irq  = Signal()

        # # #

        # Submodules
        fifo      = ResetInserter()(stream.SyncFIFO([("data", 8)], fifo_depth, buffered=True))
        converter = ResetInserter()(stream.Converter(8, bus.data_width, reverse=True))
        self.submodules += fifo, converter
        self.dma = dma = SDWishboneDMAWriter(bus, endianness=endianness, block_length=block_length)

        # Flush FIFO/Converter when disabled (no stale bytes at the start of the next transfer).
        self.comb += [
            fifo.reset.eq(~dma.enable),
            converter.reset.eq(~dma.enable),
        ]

        # Flow
        start      = Signal()
        connect    = Signal()
        enable_d   = Signal()
        in_skip    = Signal(32)
        skip_active = Signal()
        self.comb += [
            start.eq(self.sink.valid & self.sink.first),
            skip_active.eq(in_skip != 0),
        ]
        self.sync += [
            enable_d.eq(dma.enable),
            If(~dma.enable,
                connect.eq(0),
                in_skip.eq(0),
            ).Elif(dma.enable & ~enable_d,
                in_skip.eq(dma.resume_start_comb),
            ),
            If(start,
                connect.eq(1)
            ),
            If(skip_active & self.sink.valid & self.sink.ready,
                in_skip.eq(in_skip - 1),
            ),
        ]

        # Defaults precede the conditional flow, so no combinational path is
        # left unassigned (no latches in the generated RTL).
        self.comb += [
            self.sink.ready.eq(0),
            fifo.sink.valid.eq(0),
            fifo.sink.first.eq(0),
            fifo.sink.last.eq(0),
            fifo.sink.data.eq(0),
            If(skip_active,
                # Confirmed prefix of a replayed transfer: consume and drop it.
                self.sink.ready.eq(1),
            ).Elif(dma.enable & (start | connect),
                self.sink.connect(fifo.sink),
            ).Else(
                self.sink.ready.eq(1),
            ),
            fifo.source.connect(converter.sink),
            dma.sink.data.eq(converter.source.data),
            dma.source_valid.eq(converter.source.valid),
            converter.source.ready.eq(dma.running & dma.sink.ready),
            dma.accept.eq(
                self.sink.valid & self.sink.ready &
                dma.enable & (start | connect) & ~skip_active
            ),
        ]

        # Report the two ranges side by side.
        self.accepted        = dma.accepted
        self.confirmed       = dma.confirmed
        self.confirmed_bytes = dma.confirmed
        self.committed       = dma.committed
        self.acked           = dma.acked
        self.accepted_range  = dma.accepted_range
        self.confirmed_range = dma.confirmed_range
        self.in_flight       = dma.in_flight
        self.inflight        = dma.inflight
        self.accepted_words  = dma.accepted_words
        self.confirmed_words = dma.confirmed_words
        self.accept_strobe   = dma.accept_strobe
        self.confirm_strobe  = dma.confirm_strobe
        self.complete        = dma.complete

        # IRQ / Generate IRQ on DMA done rising edge
        done_d = Signal()
        self.sync += done_d.eq(self.dma._done.status)
        self.sync += self.irq.eq(self.dma._done.status & ~done_d)

# SD Mem2Block DMA ---------------------------------------------------------------------------------

class SDMem2BlockDMA(LiteXModule):
    """Memory to Block DMA

    Read data from memory through DMA and generate a stream of blocks.
    """
    def __init__(self, bus, endianness, fifo_depth=512, block_length=0):
        self.bus    = bus
        self.source = stream.Endpoint([("data", 8)])
        self.irq    = Signal()

        # # #

        # Submodules
        self.dma = dma = SDWishboneDMAReader(bus, endianness=endianness, block_length=block_length)
        converter = ResetInserter()(stream.Converter(bus.data_width, 8, reverse=True))
        fifo      = ResetInserter()(stream.SyncFIFO([("data", 8)], fifo_depth, buffered=True))
        self.submodules += converter, fifo

        # Flush DMA FIFO/Converter/FIFO when disabled (no prefetched bytes of an aborted transfer
        # at the start of the next one).
        ResetInserter()(dma.fifo)
        self.comb += [
            dma.fifo.reset.eq(~dma.enable),
            converter.reset.eq(~dma.enable),
            fifo.reset.eq(~dma.enable),
        ]

        # Flow.  On resume, the first word is read before the confirmed byte, so
        # drop the already-confirmed leading bytes at the card-side output.
        shift       = log2_int(bus.data_width//8)
        enable_d    = Signal()
        out_skip    = Signal(32)
        skip_active = Signal()
        self.out_skip = out_skip
        self.comb += skip_active.eq(out_skip != 0)
        self.sync += [
            enable_d.eq(dma.enable),
            If(~dma.enable,
                out_skip.eq(0),
            ).Elif(dma.enable & ~enable_d,
                out_skip.eq(dma.resume_start_comb[:shift] if shift else 0),
            ),
            If(skip_active & fifo.source.valid,
                out_skip.eq(out_skip - 1),
            ),
        ]

        self.comb += [
            dma.source.connect(converter.sink),
            converter.source.connect(fifo.sink),
            self.source.valid.eq(0),
            self.source.first.eq(0),
            self.source.last.eq(0),
            self.source.data.eq(0),
            fifo.source.ready.eq(0),
            If(skip_active,
                fifo.source.ready.eq(1),
            ).Else(
                fifo.source.connect(self.source),
            ),
            dma.confirm.eq(fifo.source.valid & fifo.source.ready & ~skip_active),
        ]

        # Report the two ranges side by side.
        self.accepted        = dma.accepted
        self.confirmed       = dma.confirmed
        self.confirmed_bytes = dma.confirmed_bytes
        self.committed       = dma.committed
        self.acked           = dma.acked
        self.accepted_range  = dma.accepted_range
        self.confirmed_range = dma.confirmed_range
        self.in_flight       = dma.in_flight
        self.inflight        = dma.inflight
        self.accepted_words  = dma.accepted_words
        self.confirmed_words = dma.confirmed_words
        self.accept_strobe   = dma.accept_strobe
        self.confirm_strobe  = dma.confirm_strobe
        self.complete        = dma.complete

        # IRQ / Generate IRQ on DMA done rising edge
        done_d = Signal()
        self.sync += done_d.eq(self.dma._done.status)
        self.sync += self.irq.eq(self.dma._done.status & ~done_d)
