#
# This file is part of LiteDRAM.
#
# Copyright (c) 2016-2021 Florent Kermarrec <florent@enjoy-digital.fr>
# Copyright (c) 2015 Sebastien Bourdeauducq <sb@m-labs.hk>
# Copyright (c) 2018 John Sully <john@csquare.ca>
# Copyright (c) 2016 Tim 'mithro' Ansell <mithro@mithis.com>
# SPDX-License-Identifier: BSD-2-Clause

"""Direct Memory Access (DMA) reader and writer modules."""

from math import log2

from migen import *

from litex.soc.interconnect.csr import *
from litex.soc.interconnect import stream

from litedram.common import LiteDRAMNativePort
from litedram.frontend.axi import LiteDRAMAXIPort

# Strided image reader ----------------------------------------------------------------------------

IMAGE_STATUS_OK          = 0
IMAGE_STATUS_SHORT_ROW   = 1
IMAGE_STATUS_LIMIT       = 2
IMAGE_STATUS_EMPTY_ROW   = 3
IMAGE_STATUS_LIMIT_EMPTY = 4


def _image_metadata_layout(data_bytes):
    return [
        ("row",          32),
        ("beat",         32),
        ("byte_offset",  32),
        ("row_words",    32),
        ("row_last",     1),
        ("frame_last",   1),
        ("empty",        1),
        ("status",       3),
        ("valid_bytes",  log2_int(data_bytes) + 1),
    ]


def _image_source_layout(data_width):
    return [("data", data_width)] + _image_metadata_layout(data_width//8)


class _StridedImageFramePlanner(Module):
    """Expand one two-dimensional image frame into ordered read items.

    Frame fields use controller-word units on a native port and word-index units on an AXI
    port; the reader applies the AXI byte shift. `last_width` is the number of valid words in
    the final row and may be zero for an empty final row.
    """

    def __init__(self, address_width, data_bytes):
        self.frame = frame = stream.Endpoint([
            ("base",         address_width),
            ("row_count",    32),
            ("row_width",    32),
            ("row_stride",   address_width),
            ("last_width",   32),
            ("limit",        address_width),
            ("limit_enable", 1),
            ("tail_bytes",   log2_int(data_bytes) + 1),
        ])
        self.request = request = stream.Endpoint(
            [("word_address", address_width)] + _image_metadata_layout(data_bytes)
        )
        self.done = Signal()

        base         = Signal(address_width)
        row_count    = Signal(32)
        row_width    = Signal(32)
        row_stride   = Signal(address_width)
        last_width   = Signal(32)
        limit        = Signal(address_width)
        limit_enable = Signal()
        tail_bytes   = Signal(log2_int(data_bytes) + 1)
        row_index    = Signal(32)
        beat_index   = Signal(32)
        row_start    = Signal(address_width)
        self.row_index = row_index

        def latch_frame():
            return [
                NextValue(base, frame.base),
                NextValue(row_count, frame.row_count),
                NextValue(row_width, frame.row_width),
                NextValue(row_stride, frame.row_stride),
                NextValue(last_width, frame.last_width),
                NextValue(limit, frame.limit),
                NextValue(limit_enable, frame.limit_enable),
                NextValue(tail_bytes, frame.tail_bytes),
                NextValue(row_index, 0),
                NextValue(beat_index, 0),
                NextValue(row_start, frame.base),
            ]

        def advance_row():
            return [
                NextValue(row_index, row_index + 1),
                NextValue(beat_index, 0),
                NextValue(row_start, row_start + row_stride),
                If(row_index + 1 == row_count, NextState("DONE")),
            ]

        fsm = FSM(reset_state="IDLE")
        self.submodules.fsm = fsm

        fsm.act("IDLE",
            frame.ready.eq(1),
            If(frame.valid,
                *latch_frame(),
                If(frame.row_count != 0, NextState("ROW")).Else(NextState("DONE")),
            ),
        )
        fsm.act("DONE",
            frame.ready.eq(1),
            If(frame.valid,
                *latch_frame(),
                If(frame.row_count != 0, NextState("ROW")).Else(NextState("DONE")),
            ),
        )
        is_last_row      = row_index == row_count - 1
        configured_count = Mux(is_last_row, last_width, row_width)
        limit_remaining  = Mux(row_start < limit, limit - row_start, 0)
        allowed_count    = Mux(
            limit_enable,
            Mux(configured_count < limit_remaining, configured_count, limit_remaining),
            configured_count,
        )
        limit_clamped      = limit_enable & (allowed_count < configured_count)
        limit_all_blocked  = limit_enable & (configured_count != 0) & (allowed_count == 0)
        short_final_row    = is_last_row & (last_width < row_width)
        end_beat           = beat_index + 1 == allowed_count
        row_end            = Mux(allowed_count == 0, 1, end_beat)
        frame_end          = is_last_row & row_end
        item_status        = Mux(
            limit_clamped, IMAGE_STATUS_LIMIT,
            Mux(short_final_row, IMAGE_STATUS_SHORT_ROW, IMAGE_STATUS_OK),
        )

        fsm.act("ROW",
            request.valid.eq(1),
            request.word_address.eq(row_start + beat_index),
            request.row.eq(row_index),
            request.beat.eq(beat_index),
            request.byte_offset.eq(beat_index * data_bytes),
            request.row_words.eq(allowed_count),
            request.row_last.eq(row_end),
            request.frame_last.eq(frame_end),
            request.status.eq(Mux(
                allowed_count == 0,
                Mux(limit_all_blocked, IMAGE_STATUS_LIMIT_EMPTY, IMAGE_STATUS_EMPTY_ROW),
                item_status,
            )),
            request.valid_bytes.eq(Mux(
                allowed_count == 0, 0,
                Mux(frame_end & (tail_bytes != 0), tail_bytes, data_bytes),
            )),

            If(allowed_count == 0,
                request.empty.eq(1),
                If(request.ready, *advance_row()),
            ).Else(
                request.empty.eq(0),
                If(request.ready,
                    If(beat_index + 1 < allowed_count,
                        NextValue(beat_index, beat_index + 1),
                    ).Else(
                        *advance_row(),
                    ),
                ),
            ),
        )
        self.comb += self.done.eq(fsm.ongoing("DONE"))


# LiteDRAMDMAReader --------------------------------------------------------------------------------

class LiteDRAMDMAReader(Module, AutoCSR):
    """Read data from DRAM memory.

    For every address written to the sink, one DRAM word will be produced on
    the source.

    Parameters
    ----------
    port : port
        Port on the DRAM memory controller to read from (Native or AXI).

    fifo_depth : int
        How many request results the output FIFO can contain (and thus how many
        read requests can be outstanding at once).

    fifo_buffered : bool
        Implement FIFO in Block Ram.

    image : bool
        Enable the pipelined strided image-frame descriptor and metadata source. When false,
        the original one-address-per-beat sink and data-only source are used.

    Attributes
    ----------
    sink : Record("address")
        Address sink in linear mode, or one image-frame descriptor in image mode.

    source : Record("data")
        Data source in linear mode, or data plus row, position and status metadata in image mode.
    """

    def __init__(self, port, fifo_depth=16, fifo_buffered=False, with_csr=False, image=False):
        assert isinstance(port, (LiteDRAMNativePort, LiteDRAMAXIPort))
        self.port   = port
        self.image  = image
        self.enable = enable = Signal(reset=1)

        # # #

        # Native / AXI selection -------------------------------------------------------------------
        is_native = isinstance(port, LiteDRAMNativePort)
        is_axi    = isinstance(port, LiteDRAMAXIPort)
        if is_native:
            (cmd, rdata) = port.cmd, port.rdata
        elif is_axi:
            (cmd, rdata) = port.ar, port.r
        else:
            raise NotImplementedError

        if image:
            self._init_image_reader(
                port, cmd, rdata, is_native, is_axi,
                fifo_depth, fifo_buffered, enable,
            )
        else:
            self._init_linear_reader(
                port, cmd, rdata, is_native, is_axi,
                fifo_depth, fifo_buffered, enable,
            )

        if with_csr:
            self.add_csr()

    def _init_linear_reader(self, port, cmd, rdata, is_native, is_axi,
                           fifo_depth, fifo_buffered, enable):
        self.sink   = sink   = stream.Endpoint([("address", port.address_width)])
        self.source = source = stream.Endpoint([("data", port.data_width)])

        # Reservation FIFO ---------------------------------------------------------------------

        res_fifo = stream.SyncFIFO([("dummy", 1)], fifo_depth)
        self.submodules += res_fifo

        # Request issuance ---------------------------------------------------------------------

        if is_native:
            self.comb += cmd.we.eq(0)
        if is_axi:
            self.comb += cmd.size.eq(int(log2(port.data_width//8)))
        self.comb += [
            cmd.addr.eq(sink.address),
            cmd.last.eq(sink.last),
            cmd.valid.eq(enable & sink.valid & res_fifo.sink.ready),
            sink.ready.eq(enable & cmd.ready & res_fifo.sink.ready),
        ]
        self.comb += [
            res_fifo.sink.valid.eq(cmd.valid & cmd.ready),
            res_fifo.sink.last.eq(cmd.last),
        ]

        # FIFO ---------------------------------------------------------------------------------
        fifo = stream.SyncFIFO([("data", port.data_width)], fifo_depth, fifo_buffered)
        self.submodules += fifo

        self.comb += [
            rdata.connect(fifo.sink, omit={"id", "resp", "dest", "user"}),
            fifo.source.connect(source, omit={"valid", "ready", "last"}),
            If(res_fifo.source.valid,
                source.valid.eq(fifo.source.valid),
                source.last.eq(res_fifo.source.last),
            ),
            fifo.source.ready.eq(source.ready | ~enable), # Flush FIFO/Reservation counter when disabled.
        ]
        self.comb += res_fifo.source.ready.eq(fifo.source.valid & fifo.source.ready)

    def _init_image_reader(self, port, cmd, rdata, is_native, is_axi,
                           fifo_depth, fifo_buffered, enable):
        data_bytes = port.data_width//8
        planner = _StridedImageFramePlanner(port.address_width, data_bytes)
        self.planner = planner
        self.submodules += planner

        self.sink   = sink   = planner.frame
        self.source = source = stream.Endpoint(_image_source_layout(port.data_width))

        metadata_layout = _image_metadata_layout(data_bytes)
        meta_fifo = stream.SyncFIFO(metadata_layout, fifo_depth)
        data_fifo = stream.SyncFIFO([("data", port.data_width)], fifo_depth, fifo_buffered)
        self.meta_fifo = meta_fifo
        self.data_fifo = data_fifo
        self.submodules += meta_fifo
        self.submodules += data_fifo

        plan = planner.request
        shift = log2_int(data_bytes)
        if is_native:
            self.comb += cmd.we.eq(0)
            command_address = plan.word_address
        else:
            self.comb += cmd.size.eq(shift)
            command_address = plan.word_address << shift

        command_fire = cmd.valid & cmd.ready
        self.comb += [
            cmd.addr.eq(command_address),
            cmd.last.eq(plan.frame_last & ~plan.empty),
            cmd.valid.eq(enable & plan.valid & ~plan.empty & meta_fifo.sink.ready),
            plan.ready.eq(enable & Mux(plan.empty, meta_fifo.sink.ready, command_fire)),
            meta_fifo.sink.valid.eq(
                enable & plan.valid & Mux(plan.empty, 1, command_fire)
            ),
        ]
        for field_name, _ in metadata_layout:
            self.comb += getattr(meta_fifo.sink, field_name).eq(getattr(plan, field_name))

        self.comb += rdata.connect(data_fifo.sink, omit={"id", "resp", "dest", "user"})

        meta_source = meta_fifo.source
        data_source = data_fifo.source
        output_fire = source.valid & source.ready
        self.comb += [
            source.data.eq(data_source.data),
            source.row.eq(meta_source.row),
            source.beat.eq(meta_source.beat),
            source.byte_offset.eq(meta_source.byte_offset),
            source.row_words.eq(meta_source.row_words),
            source.row_last.eq(meta_source.row_last),
            source.frame_last.eq(meta_source.frame_last),
            source.empty.eq(meta_source.empty),
            source.status.eq(meta_source.status),
            source.valid_bytes.eq(meta_source.valid_bytes),
            source.last.eq(meta_source.frame_last),
            source.valid.eq(meta_source.valid & (meta_source.empty | data_source.valid)),
            data_source.ready.eq(output_fire & ~meta_source.empty),
            meta_source.ready.eq(output_fire),
        ]

    def add_csr(self, default_base=0, default_length=0, default_enable=0, default_loop=0):
        if self.image:
            self._add_image_csr(default_base=default_base, default_enable=default_enable)
            return

        self._base   = CSRStorage(32, reset=default_base)
        self._length = CSRStorage(32, reset=default_length)
        self._enable = CSRStorage(reset=default_enable)
        self._done   = CSRStatus()
        self._loop   = CSRStorage(reset=default_loop)
        self._offset = CSRStatus(32)

        # # #

        shift   = log2_int(self.port.data_width//8)
        base    = Signal(self.port.address_width)
        offset  = Signal(self.port.address_width)
        length  = Signal(self.port.address_width)
        address = Signal(self.port.address_width)
        self.comb += self.enable.eq(self._enable.storage)
        self.comb += base.eq(self._base.storage[shift:])
        self.comb += length.eq(self._length.storage[shift:])

        self.comb += self._offset.status.eq(offset)

        # Native ports are word-addressed, AXI ports are byte-addressed.
        if isinstance(self.port, LiteDRAMAXIPort):
            self.comb += address.eq((base + offset) << shift)
        else:
            self.comb += address.eq(base + offset)

        fsm = FSM(reset_state="IDLE")
        fsm = ResetInserter()(fsm)
        self.submodules.fsm = fsm
        self.comb += fsm.reset.eq(~self._enable.storage)
        fsm.act("IDLE",
            NextValue(offset, 0),
            NextState("RUN"),
        )
        fsm.act("RUN",
            self.sink.valid.eq(1),
            self.sink.last.eq(offset == (length - 1)),
            self.sink.address.eq(address),
            If(self.sink.ready,
                NextValue(offset, offset + 1),
                If(self.sink.last,
                    If(self._loop.storage,
                        NextValue(offset, 0)
                    ).Else(
                        NextState("DONE")
                    )
                )
            )
        )
        fsm.act("DONE", self._done.status.eq(1))

    def _add_image_csr(self, default_base=0, default_enable=0):
        self._base         = CSRStorage(32, reset=default_base)
        self._enable       = CSRStorage(reset=default_enable)
        self._done         = CSRStatus()
        self._offset       = CSRStatus(32)
        self._row_width    = CSRStorage(32)
        self._row_stride   = CSRStorage(32)
        self._row_count    = CSRStorage(32)
        self._last_width   = CSRStorage(32)
        self._limit        = CSRStorage(32)
        self._limit_enable = CSRStorage(1)

        data_bytes = self.port.data_width//8
        shift = log2_int(data_bytes)
        lane_bytes = 1 << shift
        base_word = Signal(self.port.address_width)
        row_stride_word = Signal(self.port.address_width)
        limit_word = Signal(self.port.address_width)
        tail_bytes = Signal(log2_int(data_bytes) + 1)
        row_width_words = (self._row_width.storage + lane_bytes - 1) >> shift
        last_bytes = self._last_width.storage
        last_width_words = Mux(
            last_bytes != 0,
            (last_bytes + lane_bytes - 1) >> shift,
            row_width_words,
        )
        tail_value = Mux(
            (last_bytes & (lane_bytes - 1)) == 0,
            lane_bytes,
            last_bytes & (lane_bytes - 1),
        )

        self.comb += [
            self.enable.eq(self._enable.storage),
            self._offset.status.eq(self.planner.row_index),
            base_word.eq(self._base.storage[shift:]),
            row_stride_word.eq(self._row_stride.storage >> shift),
            limit_word.eq(self._limit.storage >> shift),
            tail_bytes.eq(Mux(last_bytes != 0, tail_value, 0)),
        ]

        fsm = FSM(reset_state="IDLE")
        fsm = ResetInserter()(fsm)
        self.submodules.image_csr_fsm = fsm
        self.comb += fsm.reset.eq(~self._enable.storage)
        fsm.act("IDLE",
            NextState("RUN"),
        )
        fsm.act("RUN",
            self.sink.valid.eq(1),
            self.sink.first.eq(1),
            self.sink.last.eq(1),
            self.sink.base.eq(base_word),
            self.sink.row_count.eq(self._row_count.storage),
            self.sink.row_width.eq(row_width_words),
            self.sink.row_stride.eq(row_stride_word),
            self.sink.last_width.eq(last_width_words),
            self.sink.limit.eq(limit_word),
            self.sink.limit_enable.eq(self._limit_enable.storage),
            self.sink.tail_bytes.eq(tail_bytes),
            If(self.sink.ready, NextState("WAIT")),
        )
        fsm.act("WAIT",
            If(self.planner.done, NextState("DONE")),
        )
        fsm.act("DONE",
            self._done.status.eq(1),
        )


class LiteDRAMImageDMAReader(LiteDRAMDMAReader):
    """LiteDRAMDMAReader configured for one pipelined two-dimensional image frame."""

    def __init__(self, port, fifo_depth=16, fifo_buffered=False, with_csr=False):
        super().__init__(
            port,
            fifo_depth=fifo_depth,
            fifo_buffered=fifo_buffered,
            with_csr=with_csr,
            image=True,
        )


# LiteDRAMDMAWriter --------------------------------------------------------------------------------

class LiteDRAMDMAWriter(Module, AutoCSR):
    """Write data to DRAM memory.

    Parameters
    ----------
    port : port
        Port on the DRAM memory controller to write to (Native or AXI).

    fifo_depth : int
        How many requests the input FIFO can contain (and thus how many write
        requests can be outstanding at once).

    fifo_buffered : bool
        Implement FIFO in Block Ram.

    with_be : bool
        Expose one byte-enable bit per data byte on the sink. Masks, including sparse and zero
        masks, travel through the write FIFO with data and drive native write enables or AXI
        strobes. A zero mask still consumes a command/data beat. The CSR controller continues
        to address complete words; base and length must remain word aligned.

    Attributes
    ----------
    sink : Record("address", "data")
        Sink for DRAM addresses and DRAM data word to be written too.
    """
    def __init__(self, port, fifo_depth=16, fifo_buffered=False, with_csr=False, with_be=False):
        assert isinstance(port, (LiteDRAMNativePort, LiteDRAMAXIPort))
        self.port    = port
        self.with_be = with_be
        payload_layout = [("address", port.address_width), ("data", port.data_width)]
        if with_be:
            payload_layout += [("be", port.data_width//8)]
        self.sink = sink = stream.Endpoint(payload_layout)

        # # #

        # Native / AXI selection -------------------------------------------------------------------
        is_native = isinstance(port, LiteDRAMNativePort)
        is_axi    = isinstance(port, LiteDRAMAXIPort)
        if is_native:
            (cmd, wdata) = port.cmd, port.wdata
        elif is_axi:
            (cmd, wdata) = port.aw, port.w
            self.comb += port.b.ready.eq(1) # Always ack write responses.
        else:
            raise NotImplementedError

        # FIFO -------------------------------------------------------------------------------------
        fifo_layout = [("data", port.data_width)]
        if with_be:
            fifo_layout += [("be", port.data_width//8)]
        self.submodules.fifo = fifo = stream.SyncFIFO(fifo_layout, fifo_depth, fifo_buffered)

        if is_native:
            self.comb += cmd.we.eq(1)
        if is_axi:
            self.comb += cmd.size.eq(int(log2(port.data_width//8)))
        self.comb += [
            cmd.addr.eq(sink.address),
            cmd.last.eq(sink.last),
            cmd.valid.eq(fifo.sink.ready & sink.valid),
            sink.ready.eq(fifo.sink.ready & cmd.ready),
            fifo.sink.valid.eq(sink.valid & cmd.ready),
            fifo.sink.data.eq(sink.data)
        ]

        # Keep each mask with its data while command and write-data channels stall independently.
        if with_be:
            self.comb += fifo.sink.be.eq(sink.be)
        be = fifo.source.be if with_be else (1 << (port.data_width//8)) - 1
        if is_native:
            self.comb += wdata.we.eq(be)
        if is_axi:
            self.comb += wdata.strb.eq(be)
            self.comb += wdata.last.eq(1) # Single beat bursts.
        self.comb += [
            wdata.valid.eq(fifo.source.valid),
            fifo.source.ready.eq(wdata.ready),
            wdata.data.eq(fifo.source.data)
        ]

        if with_csr:
            self.add_csr()

    def add_csr(self, default_base=0, default_length=0, default_enable=0, default_loop=0):
        self._sink = self.sink
        payload_layout = [("data", self.port.data_width)]
        if self.with_be:
            payload_layout += [("be", self.port.data_width//8)]
        self.sink = stream.Endpoint(payload_layout)

        self._base   = CSRStorage(32, reset=default_base)
        self._length = CSRStorage(32, reset=default_length)
        self._enable = CSRStorage(reset=default_enable)
        self._done   = CSRStatus()
        self._loop   = CSRStorage(reset=default_loop)
        self._offset = CSRStatus(32)

        # # #

        shift   = log2_int(self.port.data_width//8)
        base    = Signal(self.port.address_width)
        offset  = Signal(self.port.address_width)
        length  = Signal(self.port.address_width)
        address = Signal(self.port.address_width)
        self.comb += base.eq(self._base.storage[shift:])
        self.comb += length.eq(self._length.storage[shift:])

        self.comb += self._offset.status.eq(offset)

        # Native ports are word-addressed, AXI ports are byte-addressed.
        if isinstance(self.port, LiteDRAMAXIPort):
            self.comb += address.eq((base + offset) << shift)
        else:
            self.comb += address.eq(base + offset)

        if self.with_be:
            self.comb += self._sink.be.eq(self.sink.be)

        fsm = FSM(reset_state="IDLE")
        fsm = ResetInserter()(fsm)
        self.submodules.fsm = fsm
        self.comb += fsm.reset.eq(~self._enable.storage)
        fsm.act("IDLE",
            NextValue(offset, 0),
            NextState("RUN"),
        )
        fsm.act("RUN",
            self._sink.valid.eq(self.sink.valid),
            self._sink.last.eq(offset == (length - 1)),
            self._sink.address.eq(address),
            self._sink.data.eq(self.sink.data),
            self.sink.ready.eq(self._sink.ready),
            If(self.sink.valid & self.sink.ready,
                NextValue(offset, offset + 1),
                If(self._sink.last,
                    If(self._loop.storage,
                        NextValue(offset, 0)
                    ).Else(
                        NextState("DONE")
                    )
                )
            )
        )
        fsm.act("DONE", self._done.status.eq(1))
