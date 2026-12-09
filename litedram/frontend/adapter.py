#
# This file is part of LiteDRAM.
#
# Copyright (c) 2016-2020 Florent Kermarrec <florent@enjoy-digital.fr>
# Copyright (c) 2020 Antmicro <www.antmicro.com>
# SPDX-License-Identifier: BSD-2-Clause

from migen import *

from litex.soc.interconnect import stream

from litedram.common import *

# LiteDRAMNativePortCDC ----------------------------------------------------------------------------

class LiteDRAMNativePortCDC(Module):
    """LiteDRAM port Clock Domain Crossing

    Crosses a native port between two clock domains through asynchronous FIFOs.

    The controller side does not stall on rdata (read data is returned as soon as available), so
    reads are only accepted on port_from while the read data of all the reads in flight fits in
    the rdata FIFO: a slow port_from rdata consumer then stalls the commands instead of losing
    read data. rdata_depth also bounds the read throughput: a read stream only sustains one word
    per cycle when rdata_depth covers the read round-trip latency (in port_from cycles).
    """
    def __init__(self, port_from, port_to,
                 cmd_depth   = 8,
                 wdata_depth = 16,
                 rdata_depth = 32):
        assert port_from.address_width == port_to.address_width
        assert port_from.data_width    == port_to.data_width
        assert port_from.mode          == port_to.mode

        address_width = port_from.address_width
        data_width    = port_from.data_width
        mode          = port_from.mode

        # # #

        cmd_stall = Signal()

        cmd_cdc = stream.ClockDomainCrossing(
            layout  = [("we", 1), ("addr", address_width)],
            cd_from = port_from.clock_domain,
            cd_to   = port_to.clock_domain,
            depth   = cmd_depth,
            with_common_rst = False)
        self.submodules += cmd_cdc
        self.comb += [
            port_from.cmd.connect(cmd_cdc.sink, omit={"valid", "ready"}),
            cmd_cdc.sink.valid.eq(port_from.cmd.valid & ~cmd_stall),
            port_from.cmd.ready.eq(cmd_cdc.sink.ready & ~cmd_stall),
            cmd_cdc.source.connect(port_to.cmd),
        ]

        if mode in ["write", "both"]:
            wdata_cdc = stream.ClockDomainCrossing(
                layout  = [("data", data_width), ("we", data_width//8)],
                cd_from = port_from.clock_domain,
                cd_to   = port_to.clock_domain,
                depth   = wdata_depth,
                with_common_rst = False)
            self.submodules += wdata_cdc
            self.submodules += stream.Pipeline(port_from.wdata, wdata_cdc, port_to.wdata)

        if mode in ["read", "both"]:
            rdata_cdc = stream.ClockDomainCrossing(
                layout  = [("data", data_width)],
                cd_from = port_to.clock_domain,
                cd_to   = port_from.clock_domain,
                depth   = rdata_depth,
                with_common_rst = False)
            self.submodules += rdata_cdc
            self.submodules += stream.Pipeline(port_to.rdata, rdata_cdc, port_from.rdata)

            # Read credits (port_from clock domain): reads accepted minus read data delivered. Every
            # read returns one rdata word, so the reads in flight never exceed the rdata FIFO's depth.
            if port_from.clock_domain != port_to.clock_domain:
                rdata_inflight = Signal(max=rdata_depth + 1)
                rdata_cmd      = Signal()
                rdata_ack      = Signal()
                self.comb += [
                    rdata_cmd.eq(port_from.cmd.valid & port_from.cmd.ready & ~port_from.cmd.we),
                    rdata_ack.eq(port_from.rdata.valid & port_from.rdata.ready),
                    cmd_stall.eq(~port_from.cmd.we & (rdata_inflight == rdata_depth)),
                ]
                sync_from = getattr(self.sync, port_from.clock_domain)
                sync_from += [
                    If(rdata_cmd & ~rdata_ack,
                        rdata_inflight.eq(rdata_inflight + 1)
                    ).Elif(~rdata_cmd & rdata_ack,
                        rdata_inflight.eq(rdata_inflight - 1)
                    )
                ]

# LiteDRAMNativePortDownConverter ------------------------------------------------------------------

class LiteDRAMNativePortDownConverter(Module):
    """LiteDRAM port DownConverter

    This module reduces user port data width to fit controller data width.
    With N = port_from.data_width/port_to.data_width:
    - Address is adapted (multiplied by N + internal increments)
    - A write from the user is splitted and generates N writes to the
    controller.
    - A read from the user generates N reads to the controller and returned
      datas are regrouped in a single data presented to the user.
    """
    def __init__(self, port_from, port_to, reverse=False):
        assert port_from.clock_domain == port_to.clock_domain
        assert port_from.data_width    > port_to.data_width
        assert port_from.mode         == port_to.mode
        if port_from.data_width % port_to.data_width:
            raise ValueError("Ratio must be an int")

        # # #

        ratio = port_from.data_width//port_to.data_width
        mode  = port_from.mode

        cmd_count = Signal(max=ratio)
        cmd_addr  = Signal(len(port_from.cmd.addr))
        cmd_we    = Signal()

        self.submodules.fsm = fsm = FSM(reset_state="IDLE")
        fsm.act("IDLE",
            port_from.cmd.ready.eq(1),
            If(port_from.cmd.valid,
                NextValue(cmd_count, 0),
                NextValue(cmd_addr,  port_from.cmd.addr),
                NextValue(cmd_we,    port_from.cmd.we),
                NextState("CONVERT")
            )
        )
        fsm.act("CONVERT",
            port_to.cmd.valid.eq(1),
            port_to.cmd.we.eq(cmd_we),
            port_to.cmd.addr.eq(cmd_addr*ratio + cmd_count),
            If(port_to.cmd.ready,
                NextValue(cmd_count, cmd_count + 1),
                If(cmd_count == (ratio - 1),
                    NextState("IDLE")
                )
            )
        )

        if mode in ["write", "both"]:
            wdata_converter = stream.StrideConverter(
                description_from = port_from.wdata.description,
                description_to   = port_to.wdata.description,
                reverse          = reverse)
            self.submodules += wdata_converter
            self.submodules += stream.Pipeline(port_from.wdata, wdata_converter, port_to.wdata)

        if mode in ["read", "both"]:
            rdata_converter = stream.StrideConverter(
                description_from = port_to.rdata.description,
                description_to   = port_from.rdata.description,
                reverse          = reverse)
            self.submodules += rdata_converter
            self.submodules += stream.Pipeline(
                port_to.rdata, rdata_converter, port_from.rdata)

# LiteDRAMNativePortUpConverter --------------------------------------------------------------------

class LiteDRAMNativePortUpConverter(Module):
    """LiteDRAM port UpConverter

    This module increase user port data width to fit controller data width.
    With N = port_to.data_width/port_from.data_width:
    - Address is adapted (divided by N)
    - N read from user are regrouped in a single one to the controller
    (when possible, ie when consecutive and bursting)
    - N writes from user are regrouped in a single one to the controller
    (when possible, ie when consecutive and bursting)
    Incomplete writes/reads (i.e. with n < N) are handled automatically in the
    middle of a burst, but last command has to use cmd.last=1 if the last burst
    is not complete (not all N addresses have been used).
    Up to read_depth reads to the controller can be in flight (0: one at a time).

    Read coalescing: a small, fully associative read cache keeps the most recently
    fetched controller (wide) words. Repeated reads to an unchanged controller word are
    served from that cache and do not generate a new controller read, while every user
    read still gets its own rdata item in the order the commands were accepted. A wide
    write (with byte enables) invalidates the matching cached word so that reads accepted
    after the write observe the new bytes; reads accepted (and buffered) before it keep
    the snapshot they were issued with. Writes to unrelated words only invalidate their
    own cache line and never flush in-flight reads.
    """
    def __init__(self, port_from, port_to, reverse=False, read_depth=8, read_cache_depth=None):
        assert port_from.clock_domain == port_to.clock_domain
        assert port_from.data_width    < port_to.data_width
        assert port_from.mode         == port_to.mode
        if port_to.data_width % port_from.data_width:
            raise ValueError("Ratio must be an int")

        # # #

        ratio      = port_to.data_width//port_from.data_width
        mode       = port_from.mode
        chunk_bits = log2_int(ratio)
        line_bits  = len(port_from.cmd.addr) - chunk_bits

        # Command ----------------------------------------------------------------------------------

        # Store the subword request order for the current port_to command.
        # This preserves command order for reads and maps write data back to address lanes.
        # Reads: up to `read_depth` port_to commands are kept in flight (with a pass-through
        # buffer, each read has to return its data before the next one is accepted).
        # Writes: committed only when nothing is outstanding and issued once their data has
        # been assembled.
        cmd_count        = Signal(max=ratio + 1)
        cmd_order        = Signal(ratio*chunk_bits)
        cmd_chunks       = Signal(ratio)
        cmd_sel          = Signal(ratio)
        cmd_selected     = Signal()
        cmd_cached       = Signal()
        cmd_buffer       = stream.SyncFIFO([
            ("we",     1),
            ("count",  len(cmd_count)),
            ("order",  len(cmd_order)),
            ("cached", 1),
            ("line",   line_bits),
        # At least one entry: a miss group must stay buffered while its wide read is issued and
        # until its data is returned (read_depth=0 processes one read at a time).
        ], max(1, read_depth))
        self.submodules += cmd_buffer
        # Store last received command.
        cmd_addr         = Signal.like(port_from.cmd.addr)
        cmd_we           = Signal()
        cmd_last         = Signal()
        # Indicates that we need to proceed to the next port_to command.
        next_cmd         = Signal()
        addr_changed     = Signal()
        # Signals that indicate that write/read conversion has finished.
        wdata_finished   = Signal()
        rdata_finished   = Signal()

        # Read coalescing cache --------------------------------------------------------------------
        # Fully associative table of recent controller (wide) words. A hit on an unchanged word
        # serves the user reads without issuing a controller read; a wide write invalidates its
        # own line. Reads accepted before a write keep the snapshot already buffered for them.
        if read_cache_depth is None:
            # Hold the reads in flight plus a couple of hot words so an unrelated write does not
            # evict a repeatedly read word.
            read_cache_depth = max(2, read_depth + 2)
        assert read_cache_depth >= 1
        slot_bits = max(1, log2_int(read_cache_depth, need_pow2=False))
        cache_valid = Array(Signal(name=f"cache_valid{i}") for i in range(read_cache_depth))
        cache_tag   = Array(Signal(line_bits, name=f"cache_tag{i}")
                            for i in range(read_cache_depth))
        cache_data  = Array(Signal(port_to.data_width, name=f"cache_data{i}")
                            for i in range(read_cache_depth))
        # Round-robin pointer used to pick an allocation slot (a free one when available).
        cache_rr       = Signal(slot_bits)
        line_addr      = Signal(line_bits)
        cache_hit      = Signal()
        cache_hit_slot = Signal(slot_bits)
        cache_free     = Signal()
        cache_free_slot = Signal(slot_bits)
        self.comb += [
            line_addr.eq(cmd_addr[chunk_bits:]),
            cache_hit.eq(0),
            cache_hit_slot.eq(0),
            cache_free.eq(0),
            cache_free_slot.eq(cache_rr),
        ]
        # Fully associative parallel search across every slot (not only the round-robin slot).
        hit_chain  = []
        free_chain = []
        for i in range(read_cache_depth):
            hit_chain = If(cache_valid[i] & (cache_tag[i] == line_addr),
                cache_hit.eq(1),
                cache_hit_slot.eq(i),
            ).Else(*([hit_chain] if hit_chain else []))
            free_chain = If(~cache_valid[i],
                cache_free.eq(1),
                cache_free_slot.eq(i),
            ).Else(*([free_chain] if free_chain else []))
        self.comb += hit_chain
        self.comb += free_chain

        # In-flight misses: lines for which a controller read was issued but whose word has not
        # come back yet. A later group to an in-flight line is not re-issued; once the word
        # returns and fills the cache it is served as a hit, so a physical line is read once.
        # Issues and returns are both in-order, so a small circular buffer is sufficient.
        inflight_depth = max(1, read_depth + 1)
        inflight_pbits = max(1, log2_int(inflight_depth, need_pow2=False))
        inflight_head  = Signal(inflight_pbits)
        inflight_tail  = Signal(inflight_pbits)
        inflight_valid = Array(Signal(name=f"inflight_valid{i}") for i in range(inflight_depth))
        inflight_tag   = Array(Signal(line_bits, name=f"inflight_tag{i}")
                               for i in range(inflight_depth))
        inflight_hit   = Signal()
        inflight_match = Array(Signal(name=f"inflight_match{i}") for i in range(inflight_depth))
        for i in range(inflight_depth):
            self.comb += inflight_match[i].eq(
                inflight_valid[i] & (inflight_tag[i] == line_addr))
        self.comb += inflight_hit.eq(Cat(*inflight_match) != 0)

        # Different order depending on read/write:
        # - read:  new -> fill -> commit -> (miss: rcmd) -> new (hits skip rcmd)
        # - write: new -> fill -> commit -> cmd -> new
        # For writes we have to send the command at the end to prevent situations when, during
        # a burst, LiteDRAM expects data (wdata_ready=1) but write converter is still converting.
        self.submodules.fsm = fsm = FSM()
        fsm.act("NEW",
            port_from.cmd.ready.eq(port_from.cmd.valid),
            If(port_from.cmd.ready,
                NextValue(cmd_addr, port_from.cmd.addr),
                NextValue(cmd_we, port_from.cmd.we),
                NextValue(cmd_last, port_from.cmd.last),
                NextValue(cmd_count, 1),
                NextValue(cmd_order[:chunk_bits], port_from.cmd.addr[:chunk_bits]),
                NextValue(cmd_chunks, cmd_sel),
                # Both reads and writes first group their subword requests in FILL. A read only
                # issues a controller command later (in RCMD) if its word is not cached/in-flight.
                NextState("FILL"),
            )
        )
        # Wide write command (write datapath only; reads use RCMD).
        fsm.act("CMD",
            port_to.cmd.valid.eq(1),
            port_to.cmd.we.eq(cmd_we),
            port_to.cmd.addr.eq(cmd_addr[chunk_bits:]),
            If(port_to.cmd.ready,
                NextState("NEW")
            )
        )
        # Wide read command for a cache miss (read datapath only).
        fsm.act("RCMD",
            port_to.cmd.valid.eq(1),
            port_to.cmd.we.eq(0),
            port_to.cmd.addr.eq(line_addr),
            If(port_to.cmd.ready,
                NextState("NEW")
            )
        )
        cmd_order_cases = {}
        for i in range(ratio):
            cmd_order_cases[i] = NextValue(
                cmd_order[i*chunk_bits:(i + 1)*chunk_bits],
                port_from.cmd.addr[:chunk_bits])

        fsm.act("FILL",
            If(next_cmd,
                NextState("COMMIT")
            ).Else(  # Acknowledge incoming commands, while filling the request order.
                port_from.cmd.ready.eq(port_from.cmd.valid),
                If(port_from.cmd.valid,
                    NextValue(cmd_last, port_from.cmd.last),
                    NextValue(cmd_count, cmd_count + 1),
                    Case(cmd_count, cmd_order_cases),
                    NextValue(cmd_chunks, cmd_chunks | cmd_sel)
                )
            )
        )
        fsm.act("COMMIT",
            cmd_buffer.sink.we.eq(cmd_we),
            cmd_buffer.sink.count.eq(cmd_count),
            cmd_buffer.sink.order.eq(cmd_order),
            cmd_buffer.sink.cached.eq(cmd_cached),
            cmd_buffer.sink.line.eq(line_addr),
            If(cmd_we,
                # Write: commit when nothing else is outstanding (head of the buffer), go to
                # CMD when its data has been assembled.
                cmd_buffer.sink.valid.eq(cmd_buffer.level == 0),
                If(wdata_finished,
                    NextState("CMD")
                )
            ).Else(
                cmd_buffer.sink.valid.eq(1),
                If(cmd_buffer.sink.ready,
                    # A line already held (cached) or being fetched (in-flight) needs no new
                    # controller read. Only a real miss issues the wide read.
                    If(cmd_cached | inflight_hit,
                        NextState("NEW")
                    ).Else(
                        NextState("RCMD")
                    )
                )
            )
        )

        self.comb += [
            cmd_sel.eq(1 << port_from.cmd.addr[:log2_int(ratio)]),
            cmd_selected.eq((cmd_chunks & cmd_sel) != 0),
            cmd_buffer.source.ready.eq(wdata_finished | rdata_finished),
            addr_changed.eq(cmd_addr[chunk_bits:] != port_from.cmd.addr[chunk_bits:]),
            # A read group needs no controller read when the word is cached or already being
            # fetched (in-flight miss): it will be served from the cache once the word returns.
            cmd_cached.eq(cache_hit | inflight_hit),
            # Go to the next command if one of the following happens:
            #  - a valid command has a different port_to address.
            #  - a valid command has a different type.
            #  - a valid command requests a chunk that has already been selected.
            #  - we received all the `ratio` commands.
            #  - this is the last command in a sequence.
            #  - master requests a flush (even after the command has been sent).
            # The address/type/chunk comparisons are only made on valid commands: a master that
            # deasserts valid between the beats of a sequence (with don't-care addr/we) must not
            # make us flush a partial word.
            next_cmd.eq((port_from.cmd.valid & (addr_changed | (cmd_we != port_from.cmd.we) | cmd_selected))
                        | (cmd_count == ratio) | cmd_last | port_from.flush),
        ]

        # Read Datapath ----------------------------------------------------------------------------

        if mode in ["read", "both"]:
            # Controller words coming back from misses. Cached groups never enter here: the FIFO
            # only holds the wide words of misses, one per issued controller read. Queue them so
            # data coming back faster than it is consumed is not lost (read_depth buffered + 1
            # issued and waiting to be buffered). The line of each miss is taken from the head
            # command-buffer group, which always corresponds to the oldest outstanding miss.
            rdata_fifo = stream.SyncFIFO(port_to.rdata.description, max(ratio - 1, read_depth + 1))
            self.submodules += rdata_fifo

            rdata_count = Signal(max=ratio)
            rdata_chunk = Signal(chunk_bits)
            rdata_valid = Signal()
            head_cached = Signal()
            head_line   = cmd_buffer.source.line
            head_slot   = Signal(slot_bits)

            # Fully associative lookup of the head group's line (cached data mux + refill reuse).
            head_hit    = Signal()
            head_chain  = []
            for i in range(read_cache_depth):
                head_chain = If(cache_valid[i] & (cache_tag[i] == head_line),
                    head_hit.eq(1),
                    head_slot.eq(i),
                ).Else(*([head_chain] if head_chain else []))
            self.comb += [
                head_cached.eq(cmd_buffer.source.valid & ~cmd_buffer.source.we
                               & cmd_buffer.source.cached),
                head_hit.eq(0),
                head_slot.eq(0),
            ]
            self.comb += head_chain

            rdata_order_cases = {}
            rdata_cache_cases = {}
            rdata_fifo_cases  = {}
            for i in range(ratio):
                n = ratio - 1 - i if reverse else i
                rdata_order_cases[i] = rdata_chunk.eq(
                    cmd_buffer.source.order[i*chunk_bits:(i + 1)*chunk_bits])
                rdata_fifo_cases[i] = port_from.rdata.data.eq(
                    rdata_fifo.source.data[n*port_from.data_width:(n + 1)*port_from.data_width])
                rdata_cache_cases[i] = port_from.rdata.data.eq(
                    cache_data[head_slot][n*port_from.data_width:(n + 1)*port_from.data_width])

            # Slot used to install a returning miss: reuse the line if it is still cached,
            # otherwise allocate a free slot (falls back to the round-robin slot).
            refill_slot = Signal(slot_bits)
            self.comb += refill_slot.eq(Mux(head_hit, head_slot, cache_free_slot))

            # A committed wide write invalidates only the matching cache line (its own line).
            write_commit = Signal()
            write_hit    = Signal()
            write_slot   = Signal(slot_bits)
            write_chain  = []
            for i in range(read_cache_depth):
                write_chain = If(cache_valid[i] & (cache_tag[i] == port_to.cmd.addr),
                    write_hit.eq(1),
                    write_slot.eq(i),
                ).Else(*([write_chain] if write_chain else []))
            self.comb += [
                write_commit.eq(port_to.cmd.valid & port_to.cmd.ready & port_to.cmd.we),
                write_hit.eq(0),
                write_slot.eq(0),
            ]
            self.comb += write_chain

            # A miss word returns into the rdata FIFO (one pulse per controller read).
            miss_return = Signal()
            # A miss read is accepted by the controller (one pulse per physical read).
            miss_issue  = Signal()
            self.comb += [
                # port_to.rdata -> rdata_fifo (misses only).
                port_to.rdata.connect(rdata_fifo.sink),
                miss_return.eq(port_to.rdata.valid & rdata_fifo.sink.ready),
                miss_issue.eq(port_to.cmd.valid & port_to.cmd.ready & ~port_to.cmd.we),

                Case(rdata_count, rdata_order_cases),
                If(head_cached,
                    Case(rdata_chunk, rdata_cache_cases),
                ).Else(
                    Case(rdata_chunk, rdata_fifo_cases),
                ),
                rdata_valid.eq(cmd_buffer.source.valid & ~cmd_buffer.source.we
                               & (head_cached | rdata_fifo.source.valid)),
                port_from.rdata.valid.eq(rdata_valid),
                # Pop a miss word only when its (non-cached) head group is fully returned.
                rdata_fifo.source.ready.eq(rdata_finished & ~head_cached),
                rdata_finished.eq(rdata_valid & port_from.rdata.ready
                                  & (rdata_count == (cmd_buffer.source.count - 1))),
            ]

            self.sync += [
                If(rdata_finished,
                    rdata_count.eq(0)
                ).Elif(rdata_valid & port_from.rdata.ready,
                    rdata_count.eq(rdata_count + 1)
                ),
                # In-flight miss FIFO: push on issue (tail), pop the oldest on return (head).
                # In-order issue/return makes a simple circular buffer sufficient.
                If(miss_issue,
                    inflight_valid[inflight_tail].eq(1),
                    inflight_tag[inflight_tail].eq(line_addr),
                    inflight_tail.eq(inflight_tail + 1),
                ),
                If(miss_return,
                    inflight_valid[inflight_head].eq(0),
                    inflight_head.eq(inflight_head + 1),
                ),
                # Refill the cache with each returning miss word.
                If(miss_return,
                    cache_valid[refill_slot].eq(1),
                    cache_tag[refill_slot].eq(head_line),
                    cache_data[refill_slot].eq(port_to.rdata.data),
                    cache_rr.eq(refill_slot + 1),
                ),
                # A committed wide write invalidates only its own cache line.
                If(write_commit & write_hit,
                    cache_valid[write_slot].eq(0),
                ),
            ]

        # Write Datapath ---------------------------------------------------------------------------

        if mode in ["write", "both"]:
            # Queue write data not to miss it when the lower chunks haven't been requested.
            wdata_fifo    = stream.SyncFIFO(port_from.wdata.description, ratio - 1)
            wdata_buffer  = stream.SyncFIFO(port_to.wdata.description, 1)
            self.submodules += wdata_fifo, wdata_buffer

            wdata_count   = Signal(max=ratio)
            wdata_chunk   = Signal(chunk_bits)
            wdata_data    = Signal.like(port_to.wdata.data)
            wdata_we      = Signal(len(port_to.wdata.we)) # Not Signal.like: the payload is reset-less.
            wdata_pending = Signal()
            wdata_accept  = Signal()
            wdata_last    = Signal()

            wdata_order_cases = {}
            wdata_store_cases = {}
            for i in range(ratio):
                n = ratio - 1 - i if reverse else i
                wdata_order_cases[i] = wdata_chunk.eq(
                    cmd_buffer.source.order[i*chunk_bits:(i + 1)*chunk_bits])
                wdata_store_cases[i] = [
                    wdata_data[
                        n*port_from.data_width:(n + 1)*port_from.data_width
                    ].eq(wdata_fifo.source.data),
                    wdata_we[
                        n*port_from.wdata.we.nbits:(n + 1)*port_from.wdata.we.nbits
                    ].eq(wdata_fifo.source.we),
                ]

            self.comb += [
                # port_from -> wdata_fifo -> ordered wide buffer -> port_to
                port_from.wdata.connect(wdata_fifo.sink),
                wdata_buffer.source.connect(port_to.wdata),
                wdata_buffer.sink.valid.eq(wdata_pending),
                wdata_buffer.sink.data.eq(wdata_data),
                wdata_buffer.sink.we.eq(wdata_we),
                Case(wdata_count, wdata_order_cases),
                wdata_fifo.source.ready.eq(cmd_buffer.source.valid & cmd_buffer.source.we
                                           & ~wdata_pending),
                wdata_accept.eq(wdata_fifo.source.valid & wdata_fifo.source.ready),
                wdata_last.eq(wdata_count == (cmd_buffer.source.count - 1)),
                wdata_finished.eq(wdata_buffer.sink.valid & wdata_buffer.sink.ready),
            ]

            self.sync += [
                If(wdata_finished,
                    wdata_count.eq(0),
                    wdata_data.eq(0),
                    wdata_we.eq(0),
                    wdata_pending.eq(0),
                ).Elif(wdata_accept,
                    Case(wdata_chunk, wdata_store_cases),
                    If(wdata_last,
                        wdata_pending.eq(1)
                    ).Else(
                        wdata_count.eq(wdata_count + 1)
                    )
                )
            ]

# LiteDRAMNativePortConverter ----------------------------------------------------------------------

class LiteDRAMNativePortConverter(Module):
    def __init__(self, port_from, port_to, reverse=False):
        assert port_from.clock_domain == port_to.clock_domain
        assert port_from.mode         == port_to.mode

        # # #

        ratio = port_from.data_width/port_to.data_width

        if ratio > 1:
            # DownConverter
            self.submodules.converter = LiteDRAMNativePortDownConverter(port_from, port_to, reverse)
        elif ratio < 1:
            # UpConverter
            self.submodules.converter = LiteDRAMNativePortUpConverter(port_from, port_to, reverse)
        else:
            # Identity
            self.comb += port_from.connect(port_to)
