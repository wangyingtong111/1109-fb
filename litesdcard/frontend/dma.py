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

# SD Block2Mem Block Tracker -----------------------------------------------------------------------

class SDBlock2MemTracker(LiteXModule):
    """Track, block by block, what the card side accepted and what the memory really saved.

    Block2mem has two progresses that do not move together: the card side hands bytes over as soon
    as they arrive, while the memory only confirms a bus word once the width converter has packed
    it and the Wishbone writer has acknowledged it. A byte accepted from the card is therefore not
    a byte the external memory has saved, and the difference must stay visible per block.

    The tracker keeps ``depth`` block slots. The slot receiving the card stream (``head``) and the
    oldest slot (``tail``, the one software reads) are tracked separately, so the block being
    accepted and the block still draining towards memory never share a counter. Every slot has:

    - the accepted card-side range,
    - the confirmed memory-side range (clamped to the accepted bytes, so a partial last word never
      reports bytes the card did not send),
    - the number of physical bus words written back (the writer rounds the short tail up to one
      word, which is a physical boundary, not an accepted one),
    - terminal flags: ``complete`` (the card sent the block end), ``written`` (the whole block was
      confirmed by memory), ``discarded`` (the block ended before its configured size) and
      ``pending`` (bytes accepted but not yet confirmed, "still to save").

    The state is only re-armed on the first accepted byte of a new block, or by ``clear``. It is
    deliberately *not* cleared when the DMA is disabled: a read after disable must still tell the
    saved prefix apart from the old, not-yet-saved part of the block that was stopped. A disable
    asserts ``flush`` (the datapath is reset), and the tracker retires the open slots so the words
    that flush drops are never credited to a later block; a confirmation that lands in the disable
    cycle itself still keeps its block. Bytes a block never accepted cannot enter the next block,
    because the next block starts in another slot with freshly armed counters.

    The tracker is purely observational: it follows stream handshakes and memory acknowledgements
    combinationally and adds no wait state, so a continuously acknowledged transfer keeps its one
    word per acknowledgement rate, and a block shows its completion in the same cycle its last
    word is confirmed (one registered flag later in the DMA status).
    """
    def __init__(self, block_bytes=512, depth=2):
        assert block_bytes >= 1
        assert depth >= 1
        # Slots are allocated and addressed modulo depth; a power of two lets a small signal wrap.
        assert depth & (depth - 1) == 0, "depth must be a power of two"
        self.block_bytes    = block_bytes
        self.depth          = depth
        self.sink_accept    = sink_accept    = Signal()
        self.sink_first     = sink_first     = Signal()
        self.sink_last      = sink_last      = Signal()
        self.mem_confirm    = mem_confirm    = Signal()
        self.bytes_per_word = bytes_per_word = Signal(max=block_bytes + 1, reset=block_bytes)
        self.clear          = clear          = Signal()
        # ``flush`` is asserted by the DMA while it is disabled: the FIFO and the converter are
        # reset, so the words a block still had in flight are dropped and will never be written.
        # A slot stops taking confirmations once flushed (its remaining bytes are "not saved"),
        # but the acknowledgement of the very cycle the flush starts still lands, so an
        # acknowledgement that arrives with the disable keeps the block it belongs to.
        self.flush          = flush          = Signal()

        addr_bits = bits_for(block_bytes + 1)

        # Per-slot state.
        accepted   = Array([Signal(addr_bits, name=f"accepted{i}")   for i in range(depth)])
        confirmed  = Array([Signal(addr_bits, name=f"confirmed{i}")  for i in range(depth)])
        phys_words = Array([Signal(addr_bits, name=f"phys{i}")       for i in range(depth)])
        valid      = Array([Signal(name=f"valid{i}")                 for i in range(depth)])
        complete   = Array([Signal(name=f"complete{i}")              for i in range(depth)])
        written    = Array([Signal(name=f"written{i}")               for i in range(depth)])
        discarded  = Array([Signal(name=f"discarded{i}")             for i in range(depth)])
        # A retired slot was flushed by a disable: it keeps its saved prefix readable but takes no
        # further confirmation (those would belong to a later transfer on the same datapath).
        retired    = Array([Signal(name=f"retired{i}")               for i in range(depth)])
        # Allocation order: acknowledgements arrive in the order the blocks were accepted, so a
        # late one still reaches the block that owns its position, even after that block lost the
        # card stream (disable or a new block start).
        seq = Array([Signal(32, name=f"seq{i}") for i in range(depth)])
        self._accepted, self._confirmed = accepted, confirmed
        self._phys_words                = phys_words
        self._valid, self._complete     = valid, complete
        self._written, self._discarded  = written, discarded
        self._retired, self._seq        = retired, seq

        # Slot bookkeeping. head receives the card stream, tail is the oldest held slot (the one
        # software reads), count is the number of slots holding a block.
        head  = Signal(max=depth)
        tail  = Signal(max=depth)
        count = Signal(max=depth + 1)
        seq_counter = Signal(32)

        new_block   = sink_accept & sink_first
        block_end   = sink_accept & sink_last
        queue_empty = count == 0
        queue_full  = count == depth

        # One block start per ``first`` pulse: latch the first accepted byte that carries first,
        # so a stalled stream that keeps first asserted (or resumes) does not start the block
        # twice. The latch clears when first goes low, arming the next block.
        first_seen = Signal()
        self.sync += [
            If(clear,
                first_seen.eq(0),
            ).Elif(new_block,
                first_seen.eq(1),
            ).Elif(~sink_first,
                first_seen.eq(0),
            )
        ]
        block_start = new_block & ~first_seen

        # Slot used by the bytes of this cycle. On a block start the slot is resolved
        # combinationally (slot 0 when empty, otherwise the slot after head) so the very first
        # byte already lands in the new slot.
        head_next = Array([(i + 1) % depth for i in range(depth)])
        write_idx = Signal(max=depth)
        self.comb += write_idx.eq(Mux(block_start,
                                      Mux(queue_empty, 0, head_next[head]),
                                      head))
        write_sel = Array([write_idx == i for i in range(depth)])

        # Memory confirmations reach the datapath in allocation order, one word per acknowledgement.
        # Only the oldest slot that still owes unconfirmed accepted bytes may take it, so an
        # acknowledgement is never credited twice, never to a short block whose accepted bytes are
        # already covered, and never to a block whose remaining words a disable flushed.
        eligible = [valid[i] & ~retired[i] & (confirmed[i] < accepted[i]) for i in range(depth)]
        confirm_sel = [Signal(name=f"csel{i}") for i in range(depth)]
        for i in range(depth):
            older = [~(eligible[j] & (seq[j] < seq[i])) for j in range(depth) if j != i]
            self.comb += confirm_sel[i].eq(Reduce("AND", [eligible[i]] + older))

        # # #

        for i in range(depth):
            is_rearm   = block_start & write_sel[i]
            do_accept  = sink_accept & write_sel[i]
            is_confirm = mem_confirm & confirm_sel[i]
            # Values after this beat. The accepted count is bumped by the byte of the cycle, so a
            # confirmation that lands in the same cycle as the last byte is clamped to the new
            # (not the stale) accepted count; otherwise a full block could stall one word short.
            acc_next   = Mux(do_accept, accepted[i] + 1, accepted[i])
            raw_conf   = confirmed[i] + bytes_per_word
            conf_next  = Mux(is_confirm,
                             Mux(raw_conf > acc_next, acc_next, raw_conf),
                             confirmed[i])
            self.sync += [
                If(clear,
                    valid[i].eq(0),
                    accepted[i].eq(0),
                    confirmed[i].eq(0),
                    phys_words[i].eq(0),
                    complete[i].eq(0),
                    written[i].eq(0),
                    discarded[i].eq(0),
                    retired[i].eq(0),
                    seq[i].eq(0),
                ).Elif(is_rearm,
                    # A block start re-arms its slot: un-accepted bytes of the old block never
                    # enter the new one. The other slot keeps its exact state, so a late
                    # acknowledgement still belongs to the block that owns that position.
                    valid[i].eq(1),
                    accepted[i].eq(1),
                    confirmed[i].eq(0),
                    phys_words[i].eq(0),
                    complete[i].eq(0),
                    written[i].eq(0),
                    discarded[i].eq(0),
                    retired[i].eq(0),
                    seq[i].eq(seq_counter),
                ).Else(
                    # A disable flushes the datapath: the words a block still had in flight are
                    # dropped and will never be written, so a retired slot stops taking
                    # confirmations. Its accepted/confirmed ranges stay readable, which is exactly
                    # the "saved prefix vs. not-yet-saved part" a read after disable must explain.
                    If(flush & valid[i],
                        retired[i].eq(1),
                    ),
                    # Card side.
                    If(do_accept,
                        accepted[i].eq(acc_next),
                        complete[i].eq(block_end),
                        # A block that ends before its configured size is explicitly discarded,
                        # not left looking pending.
                        discarded[i].eq(block_end & (acc_next != block_bytes)),
                    ),
                    # Memory side: count the physical word and advance the confirmed range.
                    If(is_confirm,
                        phys_words[i].eq(phys_words[i] + 1),
                        confirmed[i].eq(conf_next),
                    ),
                    # A block reads as written only once its whole configured size has really been
                    # accepted and confirmed by memory, so a partial in-flight block never does.
                    If((acc_next >= block_bytes) & (conf_next >= block_bytes),
                        written[i].eq(1),
                    ),
                )
            ]

        self.sync += [
            If(clear,
                seq_counter.eq(0),
            ).Elif(block_start,
                seq_counter.eq(seq_counter + 1),
            )
        ]

        # Queue pointers. A terminal slot is kept (not freed) so its state stays readable after a
        # disable; a later block re-arms it, which bounds the storage to ``depth`` blocks whatever
        # the history. A block that starts on a full queue takes the oldest slot: its terminal
        # state was already visible to software.
        self.sync += [
            If(clear,
                head.eq(0),
                tail.eq(0),
                count.eq(0),
            ).Elif(block_start,
                head.eq(write_idx),
                tail.eq(Mux((count <= 1) | queue_full, write_idx, tail)),
                count.eq(Mux(queue_full, depth, count + 1)),
            )
        ]

        # Software-visible view: the oldest held slot. Counters read 0 when nothing is held.
        vis_accepted   = Signal(addr_bits)
        vis_confirmed  = Signal(addr_bits)
        vis_phys_words = Signal(addr_bits)
        vis_complete   = Signal()
        vis_written    = Signal()
        vis_discarded  = Signal()
        vis_pending    = Signal()
        self.accepted_bytes  = vis_accepted
        self.confirmed_bytes = vis_confirmed
        self.physical_words  = vis_phys_words
        self.block_complete  = vis_complete
        self.block_written   = vis_written
        self.block_discarded = vis_discarded
        self.block_pending   = vis_pending
        self.active          = Signal()
        self.idle            = Signal()
        self.comb += [
            self.active.eq(count != 0),
            vis_accepted.eq(accepted[tail]),
            vis_confirmed.eq(confirmed[tail]),
            vis_phys_words.eq(phys_words[tail]),
            vis_complete.eq(complete[tail]),
            vis_written.eq(written[tail]),
            vis_discarded.eq(discarded[tail]),
            # Pending: the block ended (or was stopped) with bytes accepted that memory has not
            # confirmed yet, and it is not already discarded. It is the "still to save" verdict,
            # distinct from a discard; both stay per block.
            vis_pending.eq(valid[tail] & ~written[tail] & ~discarded[tail] &
                           (vis_accepted != vis_confirmed)),
            # Idle once nothing is held, or the visible block reached a terminal state.
            self.idle.eq((count == 0) | vis_written | vis_discarded),
        ]


# SD Block2Mem DMA ---------------------------------------------------------------------------------

class SDBlock2MemDMA(LiteXModule):
    """Block to Memory DMA

    Receive a stream of blocks and write it to memory through DMA.

    A block tracker records, for every block, the range accepted from the card and the range the
    external memory has confirmed. A block only reads as successfully written once its whole size
    has been acknowledged by memory, so a partial in-flight write is never mistaken for a complete
    block, and a block stopped by a disable keeps its saved prefix readable independently of its
    unsaved part.
    """
    def __init__(self, bus, endianness, fifo_depth=512, block_bytes=512, track_depth=2):
        self.bus  = bus
        self.sink = stream.Endpoint([("data", 8)])
        self.irq  = Signal()

        # # #

        # Submodules
        fifo      = ResetInserter()(stream.SyncFIFO([("data", 8)], fifo_depth, buffered=True))
        converter = ResetInserter()(stream.Converter(8, bus.data_width, reverse=True))
        self.submodules += fifo, converter
        self.dma = WishboneDMAWriter(bus, with_csr=True, endianness=endianness)

        # Flush FIFO/Converter when disabled (no stale bytes at the start of the next transfer).
        self.comb += [
            fifo.reset.eq(~self.dma._enable.storage),
            converter.reset.eq(~self.dma._enable.storage),
        ]

        # Flow
        start   = Signal()
        connect = Signal()
        self.comb += start.eq(self.sink.valid & self.sink.first)
        self.sync += [
            If(~self.dma._enable.storage,
                connect.eq(0)
            ).Elif(start,
                connect.eq(1)
            )
        ]
        accepting = Signal()
        self.comb += accepting.eq(self.dma._enable.storage & (start | connect))
        self.comb += [
            If(accepting,
                self.sink.connect(fifo.sink)
            ).Else(
                self.sink.ready.eq(1)
            ),
            fifo.source.connect(converter.sink),
            converter.source.connect(self.dma.sink),
        ]

        # Block tracking: card-side acceptance vs. memory-side confirmation.
        # ------------------------------------------------------------------
        self.tracker = tracker = SDBlock2MemTracker(block_bytes=block_bytes, depth=track_depth)
        self.submodules += tracker
        word_bytes = bus.data_width//8
        self.comb += [
            # The DMA flushes the datapath while disabled; the tracker retires the open slots so
            # the words the flush drops are not later credited to a new block, while their saved
            # prefix stays readable.
            tracker.flush.eq(~self.dma._enable.storage),
            # Only bytes that really entered the datapath are accepted by the card side: a byte
            # the disabled DMA drops (or one arriving before the first of a block) is not data.
            tracker.sink_accept.eq(self.sink.valid & self.sink.ready & accepting),
            tracker.sink_first.eq(self.sink.first),
            tracker.sink_last.eq(self.sink.last),
            # One confirmation per acknowledged bus word.
            tracker.mem_confirm.eq(self.dma.sink.valid & self.dma.sink.ready),
            tracker.bytes_per_word.eq(word_bytes),
        ]

        # The tracker survives a disable (only an explicit clear or the next block re-arms it), so a
        # read after disable still explains the saved and the unsaved ranges of the stopped block.
        self._tracker_clear   = CSRStorage(1, description="Write 1 to clear the block tracker state.")
        self._tracker_active  = CSRStatus(1, description="The block tracker currently holds block state.")
        count_bits = bits_for(block_bytes + 1)
        self._block_accepted  = CSRStatus(count_bits,
            description="Bytes of the visible block accepted from the card side.")
        self._block_confirmed = CSRStatus(count_bits,
            description="Bytes of the visible block confirmed written by the external memory, "
            "clamped to the accepted range so a partial-word tail is not over-counted.")
        self._block_phys_words = CSRStatus(count_bits,
            description="Physical bus words written back for the visible block.")
        self._block_status    = CSRStatus(4, description="Block status: bit0 complete (the card "
            "sent the block end), bit1 written (the whole block confirmed by memory), bit2 "
            "discarded (the block ended before its configured size or was stopped with nothing "
            "saved), bit3 pending (bytes accepted but not yet confirmed by memory).")
        self.comb += [
            tracker.clear.eq(self._tracker_clear.re),
            self._block_accepted.status.eq(tracker.accepted_bytes),
            self._block_confirmed.status.eq(tracker.confirmed_bytes),
            self._block_phys_words.status.eq(tracker.physical_words),
            self._block_status.status.eq(Cat(
                tracker.block_complete,
                tracker.block_written,
                tracker.block_discarded,
                tracker.block_pending)),
            self._tracker_active.status.eq(tracker.active),
        ]

        # IRQ / Generate IRQ on DMA done rising edge
        done_d = Signal()
        self.sync += done_d.eq(self.dma._done.status)
        self.sync += self.irq.eq(self.dma._done.status & ~done_d)

# SD Mem2Block DMA ---------------------------------------------------------------------------------

class SDMem2BlockDMA(LiteXModule):
    """Memory to Block DMA

    Read data from memory through DMA and generate a stream of blocks.
    """
    def __init__(self, bus, endianness, fifo_depth=512):
        self.bus    = bus
        self.source = stream.Endpoint([("data", 8)])
        self.irq    = Signal()

        # # #

        # Submodules
        self.dma = WishboneDMAReader(bus, with_csr=True, endianness=endianness)
        converter = ResetInserter()(stream.Converter(bus.data_width, 8, reverse=True))
        fifo      = ResetInserter()(stream.SyncFIFO([("data", 8)], fifo_depth, buffered=True))
        self.submodules += converter, fifo

        # Flush DMA FIFO/Converter/FIFO when disabled (no prefetched bytes of an aborted transfer
        # at the start of the next one).
        ResetInserter()(self.dma.fifo)
        self.comb += [
            self.dma.fifo.reset.eq(~self.dma._enable.storage),
            converter.reset.eq(~self.dma._enable.storage),
            fifo.reset.eq(~self.dma._enable.storage),
        ]

        # Flow
        self.comb += [
            self.dma.source.connect(converter.sink),
            converter.source.connect(fifo.sink),
            fifo.source.connect(self.source),
        ]

        # IRQ / Generate IRQ on DMA done rising edge
        done_d = Signal()
        self.sync += done_d.eq(self.dma._done.status)
        self.sync += self.irq.eq(self.dma._done.status & ~done_d)
