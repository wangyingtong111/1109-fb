#
# This file is part of LitePCIe.
#
# Copyright (c) 2015-2023 Florent Kermarrec <florent@enjoy-digital.fr>
# Copyright (c) 2020 Antmicro <www.antmicro.com>
# SPDX-License-Identifier: BSD-2-Clause

from migen import *

from litex.gen import *

from litex.soc.interconnect     import stream
from litex.soc.interconnect.csr import *

from litepcie.common     import *
from litepcie.tlp.common import *

# Constants/Layouts --------------------------------------------------------------------------------

def descriptor_layout(address_width=32, with_user_id=False):
    layout = [("address", address_width), ("length",  24), ("irq_disable", 1), ("last_disable", 1)]
    if with_user_id:
        layout += [("user_id", 8)]
    return EndpointDescription(layout)

def dma_words_for_bytes(length, data_width):
    data_width_bytes = data_width//8
    return (length + (data_width_bytes - 1)) >> log2_int(data_width_bytes)

def dma_reader_layout(data_width):
    return EndpointDescription([
        ("data", data_width),
        ("be",   data_width//8),
    ])

# LitePCIe DMA Reader Down-Converter ---------------------------------------------------------------

class LitePCIeDMAReaderDownConverter(LiteXModule):
    """LitePCIe DMA Reader Down-Converter.

    Downsize Completion data while discarding invalid trailing words.
    """
    def __init__(self, data_width_from, data_width_to):
        assert data_width_from > data_width_to
        assert (data_width_from % data_width_to) == 0

        self.sink   = sink   = stream.Endpoint(dma_reader_layout(data_width_from))
        self.source = source = stream.Endpoint(dma_layout(data_width_to))

        ratio      = data_width_from//data_width_to
        word_bytes = data_width_to//8
        mux         = Signal(max=ratio)
        word_valid  = Signal()
        words_left  = Signal()

        cases = {}
        for i in range(ratio):
            following = [sink.be[j*word_bytes:(j+1)*word_bytes] != 0
                for j in range(i + 1, ratio)]
            cases[i] = [
                source.data.eq(sink.data[i*data_width_to:(i+1)*data_width_to]),
                word_valid.eq(sink.be[i*word_bytes:(i+1)*word_bytes] != 0),
                words_left.eq(Reduce("OR", following) if following else 0),
            ]

        self.comb += [
            word_valid.eq(0),
            words_left.eq(0),
            Case(mux, cases),
            source.valid.eq(sink.valid & word_valid),
            source.first.eq(sink.first & (mux == 0)),
            source.last.eq(sink.last & ~words_left),
            If(word_valid,
                sink.ready.eq(source.ready & ~words_left),
            ).Else(
                sink.ready.eq(~words_left),
            ),
        ]

        self.sync += If(sink.valid,
            If(word_valid,
                If(source.ready,
                    If(words_left,
                        mux.eq(mux + 1),
                    ).Else(
                        mux.eq(0),
                    ),
                ),
            ).Else(
                If(words_left,
                    mux.eq(mux + 1),
                ).Else(
                    mux.eq(0),
                ),
            ),
        )


# LitePCIeDMAScatterGather --------------------------------------------------------------------------

class LitePCIeDMAScatterGather(LiteXModule):
    """LitePCIe DMA Scatter-Gather

    Software programmable table storing a list of DMA descriptors.

                               Mode
                                │
                              ┌─▼─┐  ┌───────────────────┐
       Descriptor to program  │   │  │                   │
             (Prog Mode) ─────►   │  │                   │
                              │   │  │    ScatterGather  │
                              │   ├──►     Table(FIFO)   ├──┬───► Descriptor (To DMA).
                          ┌───►   │  │                   │  │
                          │   │   │  │                   │  │
                          │   └───┘  └───────────────────┘  │
                          │                                 │
                          └─────────────────────────────────┘
                                    Refill (Loop Mode)


    A DMA descriptor is composed of:
    - a 32/64-bit address: The base address of the Host where the data stream should be written/read.
    - a 24-bit length : The length of the data stream (bytes).
    - a 8-bit control : Dynamic controls (ex: Disable IRQ generation, disable Last handling).

    The table is implemented as a FIFO initially filled by software. Once enabled, the DMA gets the
    descriptors from this table and executes them.

    This module has two modes:
    - Prog mode: Used to program the table by software and for cases where automatic refill of the
    table is not needed: A descriptor is only executed once and when all the descriptors have been
    executed (ie the table is empty), the DMA just stops until the next software refill.
    - Loop mode: Used once the table has been filled by software in PROG mode and allow continuous
    Scatter-Gather DMA: Each descriptor sent to the DMA is refilled to the table.

    In Loop mode, a loop status is maintained by the hardware for the software synchronization of the
    DMA buffers. (Even if a MSI IRQ is generated after a descriptor has been executed, since IRQ can
    potentially be lost, it's safer for the software to just use the hardware loop status than to
    maintain a software loop status based MSI IRQ reception).
    """
    def __init__(self, depth, address_width=32, with_external_retire=False, buffered=False):
        assert address_width in [32, 64]
        # Stream Endpoint.
        self.source = source = stream.Endpoint(descriptor_layout(address_width=address_width))

        # Control/Status.
        self.value = CSRStorage(64, reset_less=True, fields=[
            CSRField("address_lsb",  size=32, description="32-bit LSB Address of the descriptor (bytes-aligned)."),
            CSRField("length",       size=24, description="24-bit Length  of the descriptor (in bytes)."),
            CSRField("irq_disable",  size=1,  description="IRQ Disable Control of the descriptor."),
            CSRField("last_disable", size=1,  description="Last Disable Control of the descriptor.")
            ], description="64-bit DMA descriptor to be written to the table.")
        self.we = CSRStorage(32, description="Write and 32-bit MSB Address of the descriptor (bytes-aligned)", fields=[
            CSRField("address_msb", size=32, description="32-bit MSB Address of the descriptor (bytes-aligned), in 64-bit mode."),
        ])
        self.loop_prog_n = CSRStorage(description="""Mode Selection.\n
            ``0``: **Prog** mode / ``1``: **Loop** mode.\n
            **Prog** mode should be used to program the table by software and for cases where automatic
            refill of the table is not needed: A descriptor is only executed once and when all the
            descriptors have been executed (ie the table is empty), the DMA just stops until the next
            software refill.\n
            **Loop** mode should be used once the table has been filled by software in **Prog** mode
            and allow continuous Scatter-Gather DMA: Each descriptor sent to the DMA is refilled to the table.
            """)
        self.loop_status = CSRStatus(fields=[
            CSRField("index", size=16, description= "Index of the last descriptor executed in the DMA descriptor table."),
            CSRField("count", size=16, description= "Loops of the DMA descriptor table since started."),
            ], description="Loop monitoring for software synchronization.")
        self.level = CSRStatus(bits_for(depth), description="Number descriptors in the table.")
        self.reset = CSRStorage(description="A write to this register resets the table.")

        # # #

        # Table (FIFO) -----------------------------------------------------------------------------
        # Buffered: synchronous read with an output register (Block RAM) instead of distributed RAM.
        table = stream.SyncFIFO(descriptor_layout(address_width=address_width), depth, buffered=buffered)
        table = ResetInserter()(table)
        self.submodules += table
        self.comb += table.reset.eq(self.reset.storage & self.reset.wr_stb)
        self.comb += self.level.status.eq(table.level)

        # Table Write logic ------------------------------------------------------------------------
        def table_sink_address_map():
            address_map = []
            address_map.append(table.sink.address[0:32].eq(self.value.fields.address_lsb))
            if address_width == 64:
                address_map.append(table.sink.address[32:64].eq(self.we.fields.address_msb))
            return address_map

        prog_mode = (self.loop_prog_n.storage == 0)
        loop_mode = (self.loop_prog_n.storage == 1)
        self.sync += [
            # In Prog mode, the Table is filled through the CSRs.
            If(prog_mode,
                *table_sink_address_map(),
                table.sink.length.eq(self.value.fields.length),
                table.sink.irq_disable.eq(self.value.fields.irq_disable),
                table.sink.last_disable.eq(self.value.fields.last_disable),
                table.sink.first.eq(table.level == 0),
                table.sink.valid.eq(self.we.wr_stb),
            # In Loop mode, the Table is automatically refilled.
            ).Else(
                table.source.connect(table.sink, omit={"valid", "ready"}),
                table.sink.valid.eq(table.source.valid & table.source.ready),
            )
        ]

        # Table Read logic -------------------------------------------------------------------------
        self.comb += table.source.connect(source)

        # Descriptor Retirement --------------------------------------------------------------------
        # By default a descriptor retires when consumed from the table. The DMA Reader overrides
        # this with its ordered completion path and the mode/loop marker captured at issue time, so
        # software-visible status only advances once the corresponding Host read has completed.
        if with_external_retire:
            self.retire       = retire       = Signal()
            self.retire_first = retire_first = Signal()
            self.retire_loop  = retire_loop  = Signal()
        else:
            retire       = table.source.valid & table.source.ready
            retire_first = table.source.first
            retire_loop  = loop_mode

        # Loop Status (For Software Sychronization in Loop mode) -----------------------------------
        loop_first = Signal()
        loop_index = self.loop_status.fields.index
        loop_count = self.loop_status.fields.count
        self.sync += [
            # Reset Loop Index/Count on Table reset.
            If(table.reset,
                loop_first.eq(1),
                loop_index.eq(0),
                loop_count.eq(0),
            # When a Descriptor is retired...
            ).Elif(retire,
                # Update Loop Status with current Loop Index/Count.
                # Loop Mode.
                If(retire_loop & retire_first,
                    # Reset Index.
                    loop_index.eq(0),
                    # Increment Count (except on first since we want (index, count) == (0,0)).
                    loop_first.eq(0),
                    loop_count.eq(loop_count + Cat(~loop_first)),
                # Prog Mode.
                ).Else(
                    # Increment Index.
                    loop_index.eq(loop_index + 1),
                    # Increment Count.
                    If(loop_index == (2**16-1),
                        loop_count.eq(loop_count + 1)
                    )
                )
            )
        ]

# LitePCIeDMADescriptorSplitter --------------------------------------------------------------------

class LitePCIeDMADescriptorSplitter(LiteXModule):
    """LitePCIe DMA Descriptor Splitter

    Splits descriptors from LitePCIeDMAScatterGather in shorter descriptors of:
    - Maximum Payload Size for Writes.
    - Maximum Request Size for Reads.

    Descriptors from LitePCIeDMAScatterGather have a maximum length of 16Mb (24-bits). It is not
    possible to do such long Writes/Reads on the PCIe bus. At the PCIe enumeration, Maximum Payload
    and Request Sizes are negotiated between the Host and the Device. Writes are limited to Maximum
    Payload Size, Reads are limited to Maximum Request Size. Each descriptor is then split in
    several shorter descriptors.
    """
    def __init__(self, max_size, address_width):
        # Stream Endpoints.
        self.sink   =   sink = stream.Endpoint(descriptor_layout(address_width=address_width))
        self.source = source = stream.Endpoint(descriptor_layout(address_width=address_width, with_user_id=True))

        self.terminate = Signal() # Early Termination.

        # # #

        # Signals.
        # --------
        length      = Signal(24)
        length_next = Signal(24)

        # FSM.
        # ----
        self.fsm = fsm = FSM(reset_state="IDLE")
        fsm.act("IDLE",
            # Set/Clear signals.
            NextValue(source.first, 1),
            NextValue(source.last,  0),
            NextValue(source.address, sink.address),
            NextValue(length, sink.length),
            If(sink.length > max_size,
                NextValue(source.length, max_size)
            ).Else(
                NextValue(source.last, 1),
                NextValue(source.length, sink.length)
            ),
            # Wait for a descriptor and go to RUN.
            If(sink.valid,
                NextState("RUN")
            )
        )
        self.comb += [
            source.irq_disable.eq(sink.irq_disable),
            source.last_disable.eq(sink.last_disable),
        ]
        fsm.act("RUN",
            source.valid.eq(1),
            # When descriptor is accepted...
            If(source.ready,
                # Clear first.
                NextValue(source.first, 0),
                # Update address.
                NextValue(source.address, source.address + max_size),
                # Update length/last.
                NextValue(length, length_next),
                If(length_next > max_size,
                    NextValue(source.length, max_size)
                ).Else(
                    NextValue(source.last, 1),
                    NextValue(source.length, length_next),
                ),
                # On last or terminate...
                If(source.last | self.terminate,
                    # Accept Descriptor.
                    sink.ready.eq(1),
                    # Increment User-ID.
                    NextValue(source.user_id, source.user_id + 1),
                    # Return to IDLE..
                    NextState("IDLE")
                )
            )
        )
        self.comb += length_next.eq(length - max_size) # Outside of FSM for timings.

# LitePCIeDMAReader --------------------------------------------------------------------------------

class LitePCIeDMAReader(LiteXModule):
    """LitePCIe DMA Reader

    Generates a data stream from Host's memory.

    This module allows Scatter-Gather DMAs from Host's memory to data stream in the FPGA. The DMA
    descriptors, stored in a software programmable table, are split and executed as Read Requests
    on the PCIe bus.

    A Read Request is only sent to the Host when enough space is available in the Data FIFO to store
    the requested data.

    A MSI IRQ can be generated when a descriptor has been executed.
    """
    def __init__(self, endpoint, port, with_table=True, table_depth=256, address_width=32, data_width=None,
        table_buffered=False):
        self.port       = port
        self.data_width = data_width or endpoint.phy.data_width
        # Stream Endpoint.
        self.source = stream.Endpoint(dma_layout(self.data_width))
        self.progress_bytes = Signal(64)

        # Control.
        self._enable = CSRStorage(size=2, description="DMA Reader Control. Write ``1`` to enable DMA Reader.", reset=0 if with_table else 1)

        # IRQ.
        self.irq = Signal()

        # # #

        # CSR/Parameters ---------------------------------------------------------------------------
        self.enable = enable = self._enable.storage[0]

        max_words_per_request = max_request_size//(endpoint.phy.data_width//8)
        max_pending_words     = endpoint.max_pending_requests*max_words_per_request
        request_words         = Signal(24)

        # Run / Drain ------------------------------------------------------------------------------
        # The requests sent before a disable still get their Completions: they are drained (and
        # dropped) before the Reader runs again, a re-enable in between has to wait for them.
        run      = Signal()
        draining = Signal()
        drained  = Signal()
        self.comb += run.eq(enable & ~draining)

        # Table ------------------------------------------------------------------------------------
        if with_table:
            self.table = LitePCIeDMAScatterGather(table_depth,
                address_width        = address_width,
                with_external_retire = True,
                buffered             = table_buffered,
            )
        else:
            self.desc_sink = stream.Endpoint(descriptor_layout(address_width=address_width)) # Expose a Descriptor sink.

        # Splitter ---------------------------------------------------------------------------------
        # DMA descriptors need to be splitted in descriptors of max_request_size (negotiated at link-up)
        splitter = LitePCIeDMADescriptorSplitter(
            max_size      = endpoint.phy.max_request_size,
            address_width = address_width
        )
        splitter = ResetInserter()(splitter)
        self.splitter = splitter
        if with_table:
            self.comb += self.table.source.connect(splitter.sink)
        else:
            self.comb += self.desc_sink.connect(splitter.sink)

        # Request Metadata -------------------------------------------------------------------------
        # Completion TLPs are retired in request order, but last only delimits an individual
        # Completion packet. Keep one entry per split request to delimit and retire the original
        # DMA descriptor on the final request's last Completion.
        self.request_metadata = request_metadata = ResetInserter()(SyncFIFO(
            layout   = [
                ("descriptor_last", 1),
                ("loop_first",      1),
                ("loop_mode",       1),
                ("irq_disable",     1),
                ("last_disable",    1),
                ("words",           bits_for(max_words_per_request)),
            ],
            depth    = endpoint.max_pending_requests,
            buffered = True,
        ))

        # User ID ----------------------------------------------------------------------------------
        last_user_id = Signal(8, reset=255)
        self.sync += If(port.sink.valid & port.sink.first & port.sink.ready,
            last_user_id.eq(port.sink.user_id)
        )

        # Data Converter ---------------------------------------------------------------------------

        # Reset with the DMA: a partial beat held across a disable would shift the next run's
        # stream by a sub-beat word offset (visible as misaligned DMA headers on restart).
        if endpoint.phy.data_width > self.data_width:
            data_conv = LitePCIeDMAReaderDownConverter(endpoint.phy.data_width, self.data_width)
        else:
            data_conv = stream.Converter(endpoint.phy.data_width, self.data_width)
        self.data_conv = data_conv = ResetInserter()(data_conv)
        self.comb += data_conv.reset.eq(~run)
        self.comb += data_conv.source.connect(self.source)

        # Data FIFO --------------------------------------------------------------------------------
        data_fifo_depth = 4*max_pending_words
        self.data_fifo = data_fifo = ResetInserter()(SyncFIFO(
            layout   = dma_reader_layout(endpoint.phy.data_width),
            depth    = data_fifo_depth,
            buffered = True,
        ))
        if endpoint.phy.data_width > self.data_width:
            self.comb += data_fifo.source.connect(data_conv.sink)
        else:
            self.comb += data_fifo.source.connect(data_conv.sink, omit={"be"})
        request_done = Signal()
        self.comb += [
            request_done.eq(port.sink.last & (port.sink.end | port.sink.err)),
            # When running, connect Sink to Data FIFO.
            If(run,
                port.sink.connect(data_fifo.sink, keep={"valid", "ready"}),
                data_fifo.sink.data.eq(port.sink.dat),
                data_fifo.sink.be.eq(port.sink.be),
                data_fifo.sink.first.eq(port.sink.first & (port.sink.user_id != last_user_id)),
                data_fifo.sink.last.eq(
                    request_done & request_metadata.source.valid &
                    request_metadata.source.descriptor_last &
                    ~request_metadata.source.last_disable
                ),
            # Else accept incoming Port Data.
            ).Else(
                port.sink.ready.eq(1)
            ),
            # A request is done on its last Completion, also when draining.
            request_metadata.source.ready.eq(
                port.sink.valid & port.sink.ready & request_done
            ),
        ]

        # Pending words ----------------------------------------------------------------------------
        # Words reserved in the Data FIFO by the requests sent and not done yet (released per
        # request, when it is done: a request terminated with an error, or one whose Completions
        # are not packed as its words were counted, leaves nothing behind), plus the words in the
        # Data FIFO. The request being received is counted in both, hence the margin of one more
        # request (and one for the registered comparison).
        reserved_words = Signal(max=max_pending_words + max_words_per_request + 1)
        request_ok     = Signal()
        request_sent   = Signal()
        request_ended  = Signal()
        self.comb += [
            request_words.eq(dma_words_for_bytes(splitter.source.length, endpoint.phy.data_width)),
            request_sent.eq(splitter.source.valid & splitter.source.ready),
            request_ended.eq(request_metadata.source.valid & request_metadata.source.ready),
        ]
        self.sync += [
            reserved_words.eq(reserved_words
                + Mux(request_sent,  request_words,                 0)
                - Mux(request_ended, request_metadata.source.words, 0)
            ),
            request_ok.eq((reserved_words + data_fifo.level) < (data_fifo_depth - 3*max_words_per_request)),
        ]

        # FSM --------------------------------------------------------------------------------------
        self.fsm = fsm = FSM(reset_state="IDLE")
        self.comb += [
            request_metadata.sink.valid.eq(
                fsm.ongoing("MEM-RD-REQ") & port.source.valid & port.source.ready
            ),
            request_metadata.sink.descriptor_last.eq(splitter.source.last),
            request_metadata.sink.loop_first.eq(splitter.sink.first),
            request_metadata.sink.irq_disable.eq(splitter.source.irq_disable),
            request_metadata.sink.last_disable.eq(splitter.source.last_disable),
            request_metadata.sink.words.eq(request_words),
        ]
        self.comb += request_metadata.sink.loop_mode.eq(
            self.table.loop_prog_n.storage if with_table else 0
        )
        fsm.act("IDLE",
            # Reset Splitter/FIFO when disabled (or draining).
            If(~run,
                splitter.reset.eq(1),
                data_fifo.reset.eq(1),
            # Else wait for a Descriptor and to have enough Space to generate the Request.
            ).Elif(splitter.source.valid & request_ok,
                NextState("MEM-RD-REQ"),
            )
        )
        self.comb += drained.eq(fsm.ongoing("IDLE") & ~request_metadata.source.valid)
        self.sync += [
            If(drained,
                draining.eq(0)
            ).Elif(~enable,
                draining.eq(1)
            )
        ]
        # Report Idle Status.
        self.sync += self._enable.storage[1].eq(fsm.ongoing("IDLE") & ~draining)
        # Request Data-Path.
        self.comb += [
            port.source.channel.eq(port.channel),
            port.source.user_id.eq(splitter.source.user_id),
            port.source.first.eq(1),
            port.source.last.eq(1),
            port.source.we.eq(0),
            port.source.adr.eq(splitter.source.address),
            port.source.len.eq(splitter.source.length[2:]),
            port.source.req_id.eq(endpoint.phy.id),
            port.source.dat.eq(0),
        ]
        fsm.act("MEM-RD-REQ",
            # Request Control-Path.
            port.source.valid.eq(request_metadata.sink.ready),
            # When Request is accepted...
            If(port.source.valid & port.source.ready,
                # Accept Descriptor.
                splitter.source.ready.eq(1),
                # Return to Idle.
                NextState("IDLE"),
            )
        )

        # Descriptor Retirement / IRQ ---------------------------------------------------------------
        # Completions are delivered by the controller in request order. Retire the original DMA
        # descriptor with its final split request, once the final Completion has been accepted into
        # the Reader. At this point the Host buffer is safe for software to recycle, independently
        # of any downstream backpressure on the Reader's output.
        descriptor_retire = Signal()
        self.comb += descriptor_retire.eq(
            run & request_metadata.source.valid & request_metadata.source.ready &
            request_metadata.source.descriptor_last
        )
        if with_table:
            self.comb += [
                self.table.retire.eq(descriptor_retire),
                self.table.retire_first.eq(request_metadata.source.loop_first),
                self.table.retire_loop.eq(request_metadata.source.loop_mode),
            ]
        self.comb += If(descriptor_retire,
            self.irq.eq(~request_metadata.source.irq_disable)
        )

        # Progress ---------------------------------------------------------------------------------
        # Track progress within the current DMA descriptor. Count bytes once a split read request
        # has been issued on PCIe, which provides a safe frontier for software updates of host TX
        # buffers while resetting progress at each descriptor boundary.
        self.sync += [
            If(~enable,
                self.progress_bytes.eq(0)
            ).Elif(splitter.source.valid & splitter.source.ready,
                If(splitter.source.first,
                    self.progress_bytes.eq(splitter.source.length)
                ).Else(
                    self.progress_bytes.eq(self.progress_bytes + splitter.source.length)
                )
            )
        ]

# LitePCIeDMAWriter --------------------------------------------------------------------------------

class LitePCIeDMAWriter(LiteXModule):
    """LitePCIe DMA Writer

    Stores a data stream to Host's memory.

    This module allows Scatter-Gather DMAs from a data stream in the FPGA to Host's memory. The DMA
    descriptors, stored in a software programmable table, are split and executed as Write Requests
    on the PCIe bus.

    A Write Request is sent when the current split chunk has enough data, or when a stream
    ``last`` ends the descriptor early. An early request is sized to the bytes actually accepted
    and carries the final beat's byte enables, so trailing bytes of a descriptor slot are neither
    repeated nor overwritten. Every descriptor completion is recorded with its end type, slot
    identity, exact length and tail position/mask.

    A MSI IRQ can be generated when a descriptor has been executed.
    """
    def __init__(self, endpoint, port, with_table=True, table_depth=256, address_width=32, data_width=None,
        table_buffered=False, completion_depth=None):
        self.port       = port
        self.data_width = data_width or endpoint.phy.data_width
        self.phy_data_width = endpoint.phy.data_width
        self.phy_bytes  = self.phy_data_width // 8
        # Stream Endpoint.
        self.sink = stream.Endpoint(dma_layout(self.data_width))
        self.progress_bytes = Signal(64)

        # Completion end types (also exposed in the completion status register).
        self.COMPLETION_FULL   = 0
        self.COMPLETION_EARLY  = 1
        self.COMPLETION_CANCEL = 2

        # Control.
        self._enable = CSRStorage(size=2, description="DMA Writer Control. Write ``1`` to enable DMA Writer.", reset=0 if with_table else 1)

        # IRQ.
        self.irq = Signal()

        # External cancellation event (one-cycle pulse). When asserted, the active descriptor is
        # closed with a CANCEL record without attributing a later response to its range.
        self.cancel = Signal()
        self.completion_pop_request = Signal()

        # # #

        # CSR/Parameters ---------------------------------------------------------------------------
        self.enable = enable = self._enable.storage[0]

        max_words_per_request = max_payload_size//(endpoint.phy.data_width//8)

        # Table ------------------------------------------------------------------------------------
        if with_table:
            self.table = LitePCIeDMAScatterGather(table_depth, address_width, buffered=table_buffered)
        else:
            self.desc_sink = stream.Endpoint(descriptor_layout(address_width=address_width)) # Expose a Descriptor sink.

        # Splitter ---------------------------------------------------------------------------------
        # DMA descriptors need to be splitted in descriptors of max_request_size (negotiated at link-up)
        splitter = LitePCIeDMADescriptorSplitter(
            max_size      = endpoint.phy.max_payload_size,
            address_width = address_width
        )
        splitter = ResetInserter()(splitter)
        self.splitter = splitter
        if with_table:
            self.comb += self.table.source.connect(splitter.sink)
        else:
            self.comb += self.desc_sink.connect(splitter.sink)

        # Data Converter ---------------------------------------------------------------------------

        # Reset with the DMA: a partial beat held across a disable would shift the next run's
        # stream by a sub-beat word offset (visible as misaligned DMA headers on restart).
        if self.data_width < endpoint.phy.data_width:
            self.data_conv = ResetInserter()(stream.Converter(
                self.data_width, endpoint.phy.data_width, report_valid_token_count=True))
        else:
            self.data_conv = ResetInserter()(stream.Converter(self.data_width, endpoint.phy.data_width))
        self.comb += self.sink.connect(self.data_conv.sink)

        # Data FIFO --------------------------------------------------------------------------------
        data_fifo_depth = 4*max_words_per_request
        data_fifo = stream.SyncFIFO(
            layout   = [
                ("data", endpoint.phy.data_width),
                ("be",   endpoint.phy.data_width//8),
            ],
            depth    = data_fifo_depth,
            buffered = True,
        )
        self.data_fifo = data_fifo = ResetInserter()(data_fifo)
        # The plain DMA stream has no qualifier and therefore supplies whole input words. When the
        # PHY is wider, the up-converter reports how many input words are valid in its final beat;
        # retain that as a byte mask so a short packet's last physical word is not over-written.
        if self.data_width < endpoint.phy.data_width:
            valid_bytes = Signal(bits_for(self.phy_bytes + 1))
            self.comb += valid_bytes.eq(
                self.data_conv.source.valid_token_count * (self.data_width//8))
            self.comb += data_fifo.sink.be.eq(
                Cat(*[valid_bytes > i for i in range(self.phy_bytes)]))
        else:
            self.comb += data_fifo.sink.be.eq(2**self.phy_bytes - 1)
        # When Enabled, connect Data Converter to Data FIFO. When disabled, the converter keeps
        # accepting/dropping the user stream while the FIFO and splitter are held in reset.
        self.comb += If(enable,
            self.data_conv.source.connect(data_fifo.sink, omit={"be", "valid_token_count"}),
        ).Else(
            self.data_conv.source.ready.eq(1),
        )

        # Word accounting --------------------------------------------------------------------------
        # Monotonic 32-bit counters are enough to measure the small distance from the FIFO head to
        # the earliest queued stream tail; wrapping is harmless because the distance is bounded by
        # the FIFO depth.
        words_written = Signal(32)
        words_read    = Signal(32)
        self.sync += [
            If(data_fifo.sink.valid & data_fifo.sink.ready,
                words_written.eq(words_written + 1),
            ),
            If(data_fifo.source.valid & data_fifo.source.ready,
                words_read.eq(words_read + 1),
            ),
        ]

        # Tail metadata queue ----------------------------------------------------------------------
        # One entry per stream ``last`` accepted into the data FIFO, in FIFO order. It records the
        # absolute end-word and the final beat's byte mask, allowing the scheduler to size an early
        # request before its TLP header is launched and to keep consecutive packets isolated.
        tail_queue = stream.SyncFIFO(
            layout = [
                ("end_word",   32),
                ("tail_be",    self.phy_bytes),
                ("tail_bytes", 8),
            ],
            depth    = data_fifo_depth,
            buffered = False,
        )
        self.tail_queue = tail_queue = ResetInserter()(tail_queue)
        tail_write = data_fifo.sink.valid & data_fifo.sink.ready & data_fifo.sink.last
        tail_read  = data_fifo.source.valid & data_fifo.source.ready & data_fifo.source.last
        self.comb += [
            tail_queue.sink.valid.eq(tail_write),
            tail_queue.sink.end_word.eq(words_written + 1),
            tail_queue.sink.tail_be.eq(data_fifo.sink.be),
            tail_queue.sink.tail_bytes.eq(
                sum(data_fifo.sink.be[i] for i in range(self.phy_bytes))),
            tail_queue.source.ready.eq(tail_read),
        ]

        # Completion record history ----------------------------------------------------------------
        # One ordered record per original descriptor completion (full, early or cancelled). The
        # depth follows the descriptor table so every occupied slot can retain its own tail record
        # until software reads/pops it.
        if completion_depth is None:
            completion_depth = table_depth if with_table else 16
        record_layout = [
            ("kind",          2),
            ("index",         16),
            ("loop_count",    16),
            ("address",       address_width),
            ("length",        24),
            ("tail_position", 24),
            ("tail_be",       self.phy_bytes),
            ("sequence",      32),
        ]
        completion_history = stream.SyncFIFO(
            layout   = record_layout,
            depth    = completion_depth,
            buffered = True,
        )
        self.completion_history = completion_history
        self.completion_level = CSRStatus(bits_for(completion_depth + 1),
            description="Number of Writer completion records waiting to be read.")
        self.comb += self.completion_level.status.eq(completion_history.level)

        self.completion_pop = CSRStorage(1,
            description="Write 1 to pop the oldest Writer completion record.")
        self.comb += completion_history.source.ready.eq(
            self.completion_pop.wr_stb | self.completion_pop_request
        )

        # Latest completion snapshot (readable in simulation/CSR within two cycles of the event).
        latest_valid        = Signal(reset=0)
        latest_kind         = Signal(2, reset=0)
        latest_index        = Signal(16, reset=0)
        latest_loop_count   = Signal(16, reset=0)
        latest_address      = Signal(address_width, reset=0)
        latest_length       = Signal(24, reset=0)
        latest_tail_pos     = Signal(24, reset=0)
        latest_tail_be      = Signal(self.phy_bytes, reset=0)
        latest_sequence     = Signal(32, reset=0)
        self.latest_completion = Record(record_layout)
        self.comb += [
            self.latest_completion.kind.eq(latest_kind),
            self.latest_completion.index.eq(latest_index),
            self.latest_completion.loop_count.eq(latest_loop_count),
            self.latest_completion.address.eq(latest_address),
            self.latest_completion.length.eq(latest_length),
            self.latest_completion.tail_position.eq(latest_tail_pos),
            self.latest_completion.tail_be.eq(latest_tail_be),
            self.latest_completion.sequence.eq(latest_sequence),
        ]
        self.completion_status = CSRStatus(fields=[
            CSRField("valid",    size=1,  description="A completion record is available in the latest snapshot."),
            CSRField("kind",     size=2, values=[
                ("``0b00``", "Full descriptor written."),
                ("``0b01``", "Stream last ended the descriptor early."),
                ("``0b10``", "Descriptor cancelled."),
            ], description="End type of the latest Writer completion."),
            CSRField("index",    size=16, description="Descriptor/table index of the latest completion."),
            CSRField("sequence", size=32, description="Monotonic completion sequence."),
        ], description="Latest Writer completion end/identity snapshot.")
        self.completion_range = CSRStatus(fields=[
            CSRField("length",      size=24, description="Actually accepted/written prefix length in bytes."),
            CSRField("tail_bytes",  size=8,  description="Valid bytes in the final physical beat."),
        ], description="Latest Writer completion valid range.")
        self.completion_tail = CSRStatus(fields=[
            CSRField("position", size=24, description="Byte offset of the final physical beat in the descriptor."),
            CSRField("mask",     size=self.phy_bytes, description="Byte enables of the final physical beat."),
        ], description="Latest Writer completion tail position and byte-enable mask.")
        self.comb += [
            self.completion_status.fields.valid.eq(latest_valid),
            self.completion_status.fields.kind.eq(latest_kind),
            self.completion_status.fields.index.eq(latest_index),
            self.completion_status.fields.sequence.eq(latest_sequence),
            self.completion_range.fields.length.eq(latest_length),
            self.completion_range.fields.tail_bytes.eq(
                sum(latest_tail_be[i] for i in range(self.phy_bytes))
            ),
            self.completion_tail.fields.position.eq(latest_tail_pos),
            self.completion_tail.fields.mask.eq(latest_tail_be),
        ]

        # Software-readable head of the ordered completion history. The latest snapshot above is
        # a low-latency mirror of the most recent event; these registers expose the FIFO head so
        # coalesced IRQs cannot hide earlier completions. A write to ``completion_pop`` advances.
        self.completion_head_status = CSRStatus(fields=[
            CSRField("valid",      size=1,  description="Completion history head is valid."),
            CSRField("kind",       size=2,  description="End type of the head completion."),
            CSRField("index",      size=16, description="Table/descriptor index of the head completion."),
            CSRField("loop_count", size=16, description="Loop count coordinate of the head completion."),
            CSRField("sequence",   size=32, description="Monotonic sequence of the head completion."),
        ], description="Head of the Writer completion history (identity/end type).")
        self.completion_head_address = CSRStatus(address_width,
            description="Host address of the head completion's descriptor.")
        self.completion_head_range = CSRStatus(fields=[
            CSRField("length",      size=24, description="Actually accepted/written prefix length in bytes."),
            CSRField("tail_bytes",  size=8,  description="Valid bytes in the final physical beat."),
        ], description="Head completion valid range.")
        self.completion_head_tail = CSRStatus(fields=[
            CSRField("position", size=24, description="Byte offset of the final physical beat in the descriptor."),
            CSRField("mask",     size=self.phy_bytes, description="Byte enables of the final physical beat."),
        ], description="Head completion tail position and byte-enable mask.")
        self.comb += [
            self.completion_head_status.fields.valid.eq(completion_history.source.valid),
            self.completion_head_status.fields.kind.eq(completion_history.source.kind),
            self.completion_head_status.fields.index.eq(completion_history.source.index),
            self.completion_head_status.fields.loop_count.eq(completion_history.source.loop_count),
            self.completion_head_status.fields.sequence.eq(completion_history.source.sequence),
            self.completion_head_address.status.eq(completion_history.source.address),
            self.completion_head_range.fields.length.eq(completion_history.source.length),
            self.completion_head_range.fields.tail_bytes.eq(
                sum(completion_history.source.tail_be[i] for i in range(self.phy_bytes))
            ),
            self.completion_head_tail.fields.position.eq(completion_history.source.tail_position),
            self.completion_head_tail.fields.mask.eq(completion_history.source.tail_be),
        ]

        # Descriptor/request accounting ----------------------------------------------------------
        descriptor_index     = Signal(16, reset=0)
        completion_sequence  = Signal(32, reset=0)
        descriptor_address   = Signal(address_width, reset=0)
        descriptor_bytes     = Signal(24, reset=0)
        descriptor_active    = Signal(reset=0)
        current_req_bytes    = Signal(24, reset=0)
        last_accepted_pos    = Signal(24, reset=0)
        last_accepted_be     = Signal(self.phy_bytes, reset=0)

        enable_d       = Signal(reset=0)
        disable_event  = Signal()
        self.sync += enable_d.eq(enable)
        self.comb += disable_event.eq(enable_d & ~enable)
        cancel_event   = disable_event | self.cancel

        # Request planning -------------------------------------------------------------------------
        chunk_words = Signal(24)
        self.comb += chunk_words.eq(dma_words_for_bytes(splitter.source.length, self.phy_data_width))

        plan_words      = Signal(max=max_words_per_request + 1)
        plan_bytes      = Signal(24)
        plan_early      = Signal()
        plan_tail_be    = Signal(self.phy_bytes)
        beat_count      = Signal.like(plan_words)
        self.beat_count  = beat_count
        self.plan_words  = plan_words
        self.plan_bytes  = plan_bytes
        self.plan_early  = plan_early

        # Physical word widths are powers of two, so the low byte-offset bits are the remainder.
        chunk_remainder = splitter.source.length[:log2_int(self.phy_bytes)]
        planned_tail_mask = Mux(chunk_remainder == 0,
            2**self.phy_bytes - 1,
            Cat(*[chunk_remainder > i for i in range(self.phy_bytes)]),
        )

        # The earliest queued tail is the end of the oldest stream packet. Its distance from the
        # FIFO head is exactly the number of physical beats that must be emitted to reach it.
        tail_distance      = tail_queue.source.end_word - words_read
        tail_in_chunk      = (
            tail_queue.source.valid &
            ~splitter.source.last_disable &
            (tail_distance <= chunk_words)
        )
        tail_shorter_chunk = tail_in_chunk & (tail_distance < chunk_words)
        tail_at_chunk_end  = tail_in_chunk & (tail_distance == chunk_words)
        full_chunk_ready   = data_fifo.level >= chunk_words
        request_start      = splitter.source.valid & (tail_in_chunk | full_chunk_ready)

        # FSM --------------------------------------------------------------------------------------
        self.fsm = fsm = ResetInserter()(FSM(reset_state="IDLE"))
        self.comb += fsm.reset.eq(cancel_event)
        fsm.act("IDLE",
            NextValue(beat_count, 0),
            If(request_start,
                # A stream tail before the planned chunk end: size the request to the accepted
                # tail instead of padding it to the descriptor length.
                If(tail_shorter_chunk,
                    NextValue(plan_words, tail_distance),
                    NextValue(plan_bytes,
                        (tail_distance - 1)*self.phy_bytes + tail_queue.source.tail_bytes),
                    NextValue(plan_early, 1),
                    NextValue(plan_tail_be, tail_queue.source.tail_be),
                    NextValue(current_req_bytes, 0),
                    NextValue(last_accepted_pos, descriptor_bytes),
                    NextValue(last_accepted_be, 0),
                    NextValue(descriptor_active, 1),
                    If(splitter.source.first,
                        NextValue(descriptor_address, splitter.source.address),
                    ),
                    NextState("MEM-WR"),
                # A tail exactly at the planned chunk end uses the descriptor/chunk length and
                # its PCIe byte enables.
                ).Elif(tail_at_chunk_end,
                    NextValue(plan_words, chunk_words),
                    NextValue(plan_bytes, splitter.source.length),
                    NextValue(plan_early, 1),
                    NextValue(plan_tail_be, planned_tail_mask),
                    NextValue(current_req_bytes, 0),
                    NextValue(last_accepted_pos, descriptor_bytes),
                    NextValue(last_accepted_be, 0),
                    NextValue(descriptor_active, 1),
                    If(splitter.source.first,
                        NextValue(descriptor_address, splitter.source.address),
                    ),
                    NextState("MEM-WR"),
                # No early tail: wait for the whole planned chunk (original line-rate path).
                ).Elif(full_chunk_ready,
                    NextValue(plan_words, chunk_words),
                    NextValue(plan_bytes, splitter.source.length),
                    NextValue(plan_early, 0),
                    NextValue(plan_tail_be, planned_tail_mask),
                    NextValue(current_req_bytes, 0),
                    NextValue(last_accepted_pos, descriptor_bytes),
                    NextValue(last_accepted_be, 0),
                    NextValue(descriptor_active, 1),
                    If(splitter.source.first,
                        NextValue(descriptor_address, splitter.source.address),
                    ),
                    NextState("MEM-WR"),
                )
            )
        )
        # Report Idle Status.
        self.sync += self._enable.storage[1].eq(fsm.ongoing("IDLE"))

        request_last = beat_count == (plan_words - 1)
        # Request Data-Path. Metadata is taken from the frozen plan; the address/user ID remain
        # those of the current splitter chunk.
        self.comb += [
            port.source.channel.eq(port.channel),
            port.source.user_id.eq(splitter.source.user_id),
            port.source.first.eq(beat_count == 0),
            port.source.last.eq(request_last),
            port.source.we.eq(1),
            port.source.adr.eq(splitter.source.address),
            port.source.req_id.eq(endpoint.phy.id),
            port.source.tag.eq(0),
            port.source.len.eq((plan_bytes + 3) >> 2),
            port.source.dat.eq(data_fifo.source.data),
        ]
        # Terminate the splitter/descriptor when the planned request is an early stream end.
        self.comb += splitter.terminate.eq(fsm.ongoing("MEM-WR") & plan_early)

        fsm.act("MEM-WR",
            # Do not present a beat when the data FIFO is empty; backpressure on the request port
            # holds both the FIFO read and the beat counter stable.
            port.source.valid.eq(data_fifo.source.valid),
            data_fifo.source.ready.eq(port.source.ready & data_fifo.source.valid),
            If(port.source.valid & port.source.ready,
                NextValue(beat_count, Mux(request_last, 0, beat_count + 1)),
                If(request_last,
                    # Accept the Splitter chunk and return to Idle.
                    splitter.source.ready.eq(1),
                    NextState("IDLE"),
                )
            )
        )

        data_accept = port.source.valid & port.source.ready
        chunk_done  = data_accept & request_last
        descriptor_complete = (
            splitter.source.valid & splitter.source.ready &
            (splitter.source.last | splitter.terminate)
        )
        completed_total = descriptor_bytes + plan_bytes
        completed_kind  = Mux(
            completed_total == splitter.sink.length,
            self.COMPLETION_FULL,
            self.COMPLETION_EARLY,
        )

        # Account for bytes actually popped from the data FIFO. The final beat's mask is used, so
        # a stalled downstream path leaves the accepted frontier and the unaccepted input distinct.
        accepted_beat_bytes = sum(data_fifo.source.be[i] for i in range(self.phy_bytes))
        self.sync += [
            If(~enable,
                self.progress_bytes.eq(0),
                descriptor_bytes.eq(0),
                current_req_bytes.eq(0),
                descriptor_active.eq(0),
            ).Elif(data_accept,
                current_req_bytes.eq(current_req_bytes + accepted_beat_bytes),
                last_accepted_pos.eq(descriptor_bytes + beat_count*self.phy_bytes),
                last_accepted_be.eq(data_fifo.source.be),
            ),
            If(chunk_done,
                If(splitter.source.first,
                    descriptor_bytes.eq(plan_bytes),
                    self.progress_bytes.eq(plan_bytes),
                ).Else(
                    descriptor_bytes.eq(descriptor_bytes + plan_bytes),
                    self.progress_bytes.eq(self.progress_bytes + plan_bytes),
                ),
            ),
            If(descriptor_complete,
                descriptor_index.eq(descriptor_index + 1),
                descriptor_bytes.eq(0),
                current_req_bytes.eq(0),
                descriptor_active.eq(0),
            ),
            If(cancel_event,
                descriptor_active.eq(0),
                descriptor_bytes.eq(0),
                current_req_bytes.eq(0),
            ),
        ]
        # Cancellation/disable also holds the local data/tail queues and the FSM in reset.
        self.comb += [
            self.data_conv.reset.eq(~enable | cancel_event),
            data_fifo.reset.eq(~enable | cancel_event),
            tail_queue.reset.eq(~enable | cancel_event),
            splitter.reset.eq(~enable | cancel_event),
        ]

        # Completion record mux ---------------------------------------------------------------------
        record_push = Signal()
        record_kind = Signal(2)
        record_index = Signal(16)
        record_loop_count = Signal(16)
        record_address = Signal(address_width)
        record_length = Signal(24)
        record_tail_position = Signal(24)
        record_tail_be = Signal(self.phy_bytes)
        record_sequence = Signal(32)
        record_emit = descriptor_complete | (cancel_event & descriptor_active)
        cancel_length = descriptor_bytes + Mux(fsm.ongoing("MEM-WR"), current_req_bytes, 0)
        completion_tail_position = descriptor_bytes + (plan_words - 1)*self.phy_bytes
        self.comb += [
            record_push.eq(record_emit),
            record_kind.eq(Mux(descriptor_complete, completed_kind, self.COMPLETION_CANCEL)),
            # In table mode use the table's own ring coordinate sampled before its retirement
            # update; in descriptor-sink mode use the local completion ordinal.
            record_index.eq(self.table.loop_status.fields.index if with_table else descriptor_index),
            record_loop_count.eq(self.table.loop_status.fields.count if with_table else 0),
            record_address.eq(descriptor_address),
            record_length.eq(Mux(descriptor_complete, completed_total, cancel_length)),
            record_tail_position.eq(
                Mux(descriptor_complete, completion_tail_position, last_accepted_pos)),
            record_tail_be.eq(Mux(descriptor_complete, plan_tail_be, last_accepted_be)),
            record_sequence.eq(completion_sequence + 1),
            completion_history.sink.valid.eq(record_push),
            completion_history.sink.kind.eq(record_kind),
            completion_history.sink.index.eq(record_index),
            completion_history.sink.loop_count.eq(record_loop_count),
            completion_history.sink.address.eq(record_address),
            completion_history.sink.length.eq(record_length),
            completion_history.sink.tail_position.eq(record_tail_position),
            completion_history.sink.tail_be.eq(record_tail_be),
            completion_history.sink.sequence.eq(record_sequence),
        ]
        record_accepted = record_push & completion_history.sink.ready
        self.sync += If(record_accepted, *[
            completion_sequence.eq(completion_sequence + 1),
            latest_valid.eq(1),
            latest_kind.eq(record_kind),
            latest_index.eq(record_index),
            latest_loop_count.eq(record_loop_count),
            latest_address.eq(record_address),
            latest_length.eq(record_length),
            latest_tail_pos.eq(record_tail_position),
            latest_tail_be.eq(record_tail_be),
            latest_sequence.eq(completion_sequence + 1),
        ])

        # IRQ --------------------------------------------------------------------------------------
        # Raised when a descriptor has been executed: on its last split or on early termination.
        self.comb += If(descriptor_complete,
            self.irq.eq(~splitter.source.irq_disable)
        )

# LitePCIeDMALoopback ------------------------------------------------------------------------------

class LitePCIeDMALoopback(LiteXModule):
    """LitePCIe DMA Loopback

    Optional DMA Reader to DMA Writer loopback.

    For software development or system bring-up/check, being able to do a DMA loopback in the FPGA
    is very useful. This module allows doing a DMA Reader to DMA Writer loopback that can be enabled
    by a CSR. When enabled, user data stream from the DMA Reader is no longer generated, the same
    goes for user data stream to the DMA Writer that is no longer consumed.
    """
    def __init__(self, data_width):
        self.enable      = CSRStorage(description="""DMA Loopback Enable Control.\n
         Write ``1`` to enable DMA internal loopback (DMA Reader to DMA Writer).""")

        self.sink        = stream.Endpoint(dma_layout(data_width))
        self.source      = stream.Endpoint(dma_layout(data_width))

        self.next_source = stream.Endpoint(dma_layout(data_width))
        self.next_sink   = stream.Endpoint(dma_layout(data_width))

        # # #

        self.comb += [
            If(self.enable.storage,
                self.sink.connect(self.source)
            ).Else(
                self.sink.connect(self.next_source),
                self.next_sink.connect(self.source)
            )
        ]

# LitePCIeDMASynchronizer --------------------------------------------------------------------------

class LitePCIeDMASynchronizer(LiteXModule):
    """LitePCIe DMA Synchronizer

    Optional DMA synchronization.

    For some applications (Software Defined Radio, Video, ...), DMA start needs to be precisely
    synchronized to an internal signal of the FPGA (PPS for example for an SDR applications). This
    module allows releasing precisely one or both of the DMA Writer/Reader data streams.
    """
    def __init__(self, data_width):
        self.bypass      = CSRStorage()
        self.enable      = CSRStorage(fields=[
            CSRField("mode", size=2, values=[
                ("``0b00``", "Synchronization disabled."),
                ("``0b01``", "Reader and Writer to PPS Synchronization enabled."),
                ("``0b10``", "PPS Synchronization enabled."),
                ("``0b11``", "Reserved."),
            ]
        )])
        self.ready       = Signal(reset=1)
        self.pps         = Signal()

        self.sink        = stream.Endpoint(dma_layout(data_width))
        self.source      = stream.Endpoint(dma_layout(data_width))

        self.next_source = stream.Endpoint(dma_layout(data_width))
        self.next_sink   = stream.Endpoint(dma_layout(data_width))

        # # #

        self.synced = synced = Signal()

        self.sync += [
            # Bypass.
            If(self.bypass.storage,
                synced.eq(1)
            # Synchro Disabled.
            ).Elif(self.enable.fields.mode == 0b00,
                synced.eq(0)
            # Synchro Enabled.
            ).Else(
                # On PPS and with external ready signal:
                If(self.ready & self.pps,
                    # TX/RX Synchronization, make sure TX has data.
                    If((self.enable.fields.mode == 0b01) & self.sink.valid,
                        synced.eq(1)
                    ),
                    # Synchronization only on PPS. Reader and Writer are independent
                    If(self.enable.fields.mode == 0b10,
                        synced.eq(1)
                    )
                )
            )
        ]
        self.comb += [
            If(synced,
                self.sink.connect(self.next_source),
                self.next_sink.connect(self.source),
            ).Else(
                # Block sink
                self.next_source.valid.eq(0),
                self.sink.ready.eq(0),

                # Ack next_sink
                self.source.valid.eq(0),
                self.next_sink.ready.eq(1),
            )
        ]

# LitePCIeDMABuffering -----------------------------------------------------------------------------

class LitePCIeDMABuffering(LiteXModule):
    """LitePCIe DMA Buffering

    Optional DMA buffering with dynamically configurable depth.

    For some applications (Software Defined Radio, Video, ...), the user module consuming the data
    from the DMA Reader works at fixed rate and does not handle backpressure. (The same also applies
    to the user module generating the data to the DMA Writer). Since the PCIe bus is shared, gaps
    appears in the streams and our Writes/Reads can't be absorbed/produced at a fixed rate. A minimum
    of buffering is needed to make sure the gaps are smoothed and not propagated to user modules.
    """
    def __init__(self, data_width, with_writer, with_reader, writer_depth, reader_depth, dynamic_depth=True):
        self.sink        = stream.Endpoint(dma_layout(data_width))
        self.source      = stream.Endpoint(dma_layout(data_width))

        self.next_source = stream.Endpoint(dma_layout(data_width))
        self.next_sink   = stream.Endpoint(dma_layout(data_width))

        self.writer_enable = Signal()
        self.reader_enable = Signal()

        # Reader FIFO Control/Status.
        if with_reader:
            assert bits_for(reader_depth) < 24
            self.reader_fifo_control = CSRStorage(fields=[
                CSRField("depth", offset=0, size=24, reset=reader_depth,
                    description="DMA Reader FIFO depth (in {}-bit words).".format(data_width)),
                CSRField("scratch",    offset=24, size=4, description="Software Scratchpad."),
                CSRField("level_mode", offset=31, values=[
                    ("``0b0``", "Report Instantaneous level."),
                    ("``0b1``", "Report `Minimal` level since last clear.")
                ])
            ])
            self.reader_fifo_status = CSRStatus(fields=[
                CSRField("level", offset=0, size=24,
                    description="DMA Reader FIFO level (in {}-bit words).".format(data_width))
                ])

        # Writer FIFO Control/Status.
        if with_writer:
            assert bits_for(writer_depth) < 24
            self.writer_fifo_control = CSRStorage(fields=[
                CSRField("depth", offset=0, size=24, reset=writer_depth,
                    description="DMA Writer FIFO depth (in {}-bit words).".format(data_width)),
                CSRField("scratch",    offset=24, size=4, description="Software Scratchpad."),
                CSRField("level_mode", offset=31, values=[
                    ("``0b0``", "Report Instantaneous level."),
                    ("``0b1``", "Report `Maximal` level since last clear.")
                ])
            ])
            self.writer_fifo_status = CSRStatus(fields=[
                CSRField("level", offset=0, size=24,
                    description="DMA Writer FIFO level (in {}-bit words).".format(data_width))
                ])

        # # #

        depth_shift = log2_int(data_width//8)

        # Reader FIFO.
        if with_reader:
            reader_fifo = ResetInserter()(SyncFIFO(dma_layout(data_width), reader_depth//(data_width//8), buffered=True))
            self.submodules += reader_fifo
            self.comb += [
                reader_fifo.reset.eq(~self.reader_enable),
                # Connect Reader Sink to Reader FIFO when Level < Configured Depth.
                self.sink.connect(reader_fifo.sink, omit={"valid", "ready"}),
                If((reader_fifo.level < self.reader_fifo_control.fields.depth[depth_shift:]) | (not dynamic_depth),
                    self.sink.connect(reader_fifo.sink, keep={"valid", "ready"})
                ),
                # Connect Reader FIFO to Reader Source.
                reader_fifo.source.connect(self.next_source),
            ]

            # Store Min.
            reader_fifo_level_min = Signal.like(reader_fifo.level)
            self.sync += If(reader_fifo.level < reader_fifo_level_min, reader_fifo_level_min.eq(reader_fifo.level))
            # Clear on Status write or when in Instantaneous mode.
            reader_fifo_level_clr = (self.reader_fifo_status.wr_stb | (self.reader_fifo_control.fields.level_mode == 0))
            self.sync += If(reader_fifo_level_clr, reader_fifo_level_min.eq(2**len(reader_fifo_level_min)-1))
            # Return Reader FIFO level.
            self.comb += [
                # Instantaneous.
                If(self.reader_fifo_control.fields.level_mode == 0,
                    self.reader_fifo_status.fields.level[depth_shift:].eq(reader_fifo.level)
                # Min.
                ).Else(
                    self.reader_fifo_status.fields.level[depth_shift:].eq(reader_fifo_level_min)
                )
            ]

        # Writer FIFO.
        if with_writer:
            writer_fifo = ResetInserter()(SyncFIFO(dma_layout(data_width), writer_depth//(data_width//8), buffered=True))
            self.submodules += writer_fifo
            self.comb += [
                writer_fifo.reset.eq(~self.writer_enable),
                # Connect Writer Sink to Writer FIFO when Level < Configured Depth.
                self.next_sink.connect(writer_fifo.sink, omit={"valid", "ready"}),
                If((writer_fifo.level < self.writer_fifo_control.fields.depth[depth_shift:]) | (not dynamic_depth),
                    self.next_sink.connect(writer_fifo.sink, keep={"valid", "ready"})
                ),
                # Connect Writer FIFO to Writer Source.
                writer_fifo.source.connect(self.source),
            ]

            # Store Max.
            writer_fifo_level_max = Signal.like(writer_fifo.level)
            self.sync += If(writer_fifo.level > writer_fifo_level_max, writer_fifo_level_max.eq(writer_fifo.level))
            # Clear on Status write or when in Instantaneous mode.
            writer_fifo_level_clr = (self.writer_fifo_status.wr_stb | (self.writer_fifo_control.fields.level_mode == 0))
            self.sync += If(writer_fifo_level_clr, writer_fifo_level_max.eq(0))
            # Return Writer FIFO level.
            self.comb += [
                # Instantaneous.
                If(self.writer_fifo_control.fields.level_mode == 0,
                    self.writer_fifo_status.fields.level[depth_shift:].eq(writer_fifo.level)
                # Min.
                ).Else(
                    self.writer_fifo_status.fields.level[depth_shift:].eq(writer_fifo_level_max)
                )
            ]

# LitePCIeDMAStatus --------------------------------------------------------------------------------

class LitePCIeDMAStatus(LiteXModule):
    """LitePCIe DMA Status

    Optional DMA Status writer to Host Memory.

    LitePCIeDMAStatus writes 16 x 32-bit words to the Host memory. The first 8 words are reserved for
    the internal DMA status and the last 8 words for optional external status. The mapping as follows:

    0:    Sync Word (0x5aa55aa5).
    1:    DMA Writer Loop Status 32-bit LSB.
    2:    DMA Reader Loop Status 32-bit LSB.
    3:    DMA Writer Loop Status 32-bit MSB (Optional).
    4:    DMA Reader Loop Status 32-bit MSB (Optional).
    3-7:  Reserved
    8-15: External (Optional, from user logic/design).

    The Update to the Host Memory can be triggered from the following events:
    - External (From user logic/design).
    - DMA Writer IRQ.
    - DMA Reader IRQ.
    Allowing a Synchronous or Asynchrounous update with the DMAs.
    """
    def __init__(self, endpoint, writer, reader, address_width=32, status_width=32):
        assert status_width in [32, 64]
        self.control = CSRStorage(fields=[
            CSRField("enable", offset=0, size=1, description="Status Enable"),
            CSRField("update", offset=4, size=2, description="Status Update Event", values=[
                ("``0b00``", "External."),
                ("``0b01``", "DMA Writer IRQ."),
                ("``0b10``", "DMA Reader IRQ."),
                ("``0b11``", "Software."),
            ]),
        ])
        self.address_lsb = CSRStorage(32, description="Status Base Address (LSB) on Host.")
        self.address_msb = CSRStorage(32, description="Status Base Address (MSB) on Host.")

        self.external_update = Signal()
        self.external_status = Array([Signal(32) for _ in range(8)])

        # # #


        # Create Status Array.
        # --------------------
        status = Array([Signal(32) for _ in range(16)])
        # 0-7:  Internal.
        sync_word = 0x5aa55aa5
        self.comb += [
            status[0].eq(0x5aa55aa5),
            status[1].eq(writer.table.loop_status.status),
            status[2].eq(reader.table.loop_status.status),
        ]
        if status_width == 64:
            class DMAStatusMSB(LiteXModule):
                def __init__(self, enable, lsb):
                    self.value = value = Signal(32)

                    # # #

                    lsb_new  = lsb[-16:]
                    lsb_last = Signal(16)

                    self.sync += [
                        lsb_last.eq(lsb_new),
                        If((lsb_new == 0x0000) & (lsb_last == 0xffff),
                            value.eq(value + 1)
                        ),
                        If(enable == 0,
                            value.eq(0)
                        ),
                    ]

            self.writer_status_msb = DMAStatusMSB(
                enable = writer.enable,
                lsb    = writer.table.loop_status.status,
            )
            self.reader_status_msb = DMAStatusMSB(
                enable = reader.enable,
                lsb    = reader.table.loop_status.status,
            )
            self.comb += [
                status[3].eq(self.writer_status_msb.value),
                status[4].eq(self.reader_status_msb.value),
            ]

        # 7-15: External.
        for i in range(8):
            self.comb += status[8 + i].eq(self.external_status[i])

        # Update Event.
        # -------------
        update = Signal()
        update_cases = {
            0b00: update.eq(self.external_update),
            0b01: update.eq(writer.irq),
            0b10: update.eq(reader.irq),
            0b11: update.eq(self.control.wr_stb),
        }
        self.comb += Case(self.control.fields.update, update_cases)

        # Update Logic.
        # -------------
        port            = endpoint.crossbar.get_master_port(write_only=True)
        dwords          = len(port.source.dat)//32
        offset          = Signal(4)
        address         = Signal(address_width) # Registered address to improve timing.
        status_snapshot = Array([Signal(32) for _ in range(len(status))])
        assert len(status)%dwords == 0

        base_address = {
            32: self.address_lsb.storage,
            64: (self.address_msb.storage << 32) | self.address_lsb.storage,
        }[address_width]

        self.fsm = fsm = FSM(reset_state="IDLE")
        fsm.act("IDLE",
            If(self.control.fields.enable,
                If(update,
                    *[NextValue(status_snapshot[i], status[i]) for i in range(len(status))],
                    NextValue(offset, 0),
                    NextValue(address, base_address),
                    NextState("WORDS-DELAY")
                )
            )
        )
        fsm.act("WORDS-UPDATE",
            NextValue(offset, offset + dwords),
            NextValue(address, address + dwords * 4),
            If(offset == (len(status) - dwords),
                NextState("IDLE")
            ).Else(
                NextState("WORDS-DELAY")
            )
        )
        fsm.act("WORDS-DELAY",
            NextState("WORDS-WRITE")
        )
        self.comb += [
            port.source.channel.eq(port.channel),
            port.source.first.eq(1),
            port.source.last.eq(1),
            port.source.req_id.eq(endpoint.phy.id),
            port.source.tag.eq(0),
            port.source.len.eq(dwords),
            port.source.adr.eq(address),
        ]
        for n in range(dwords):
            self.comb += port.source.dat[32*n:32*(n+1)].eq(status_snapshot[offset + n])

        fsm.act("WORDS-WRITE",
            port.source.valid.eq(1),
            port.source.we.eq(1),
            If(port.source.ready,
                NextState("WORDS-UPDATE")
            )
        )

# LitePCIeDMA --------------------------------------------------------------------------------------

class LitePCIeDMA(LiteXModule):
    """LitePCIe DMA

    Scatter-Gather bi-directional DMA:
    - Generates a data stream from Host's memory.
    - Stores a data stream to Host's memory.

    Optional buffering, loopback, synchronization and monitoring.
    """
    def __init__(self, phy, endpoint, with_table=True, table_depth=256, address_width=32, data_width=None,
        table_buffered    = False,
        with_writer       = True,
        with_reader       = True,
        # Loopback.
        with_loopback     = False,
        # Synchronizer.
        with_synchronizer = False,
        # Buffering.
        with_buffering    = False, buffering_depth=256*8, writer_buffering_depth=None, reader_buffering_depth=None,
        # Monitor.
        with_monitor      = False,
        # Status.
        with_status       = False, status_width=32,
    ):
        # Parameters -------------------------------------------------------------------------------
        self.data_width = data_width or phy.data_width

        # Endoints ---------------------------------------------------------------------------------
        self.sink   = stream.Endpoint(dma_layout(self.data_width))
        self.source = stream.Endpoint(dma_layout(self.data_width))

        # Writer/Reader ----------------------------------------------------------------------------
        if with_writer:
            self.writer = LitePCIeDMAWriter(
                endpoint             = endpoint,
                port                 = endpoint.crossbar.get_master_port(write_only=True),
                with_table           = with_table,
                table_depth          = table_depth,
                table_buffered       = table_buffered,
                address_width        = address_width,
                data_width           = self.data_width,
            )
            self.comb += self.sink.connect(self.writer.sink)

        if with_reader:
            self.reader = LitePCIeDMAReader(
                endpoint             = endpoint,
                port                 = endpoint.crossbar.get_master_port(read_only=True),
                with_table           = with_table,
                table_depth          = table_depth,
                table_buffered       = table_buffered,
                address_width        = address_width,
                data_width           = self.data_width,
            )
            self.comb += self.reader.source.connect(self.source)

        # Loopback ---------------------------------------------------------------------------------
        if with_loopback:
            if not (with_writer and with_reader):
                raise ValueError("Loopback capability requires DMAWriter and DMAReader to be enabled.")
            self.loopback = LitePCIeDMALoopback(self.data_width)
            self.add_plugin_module(self.loopback)

        # Synchronizer -----------------------------------------------------------------------------
        if with_synchronizer:
            if not (with_writer and with_reader):
                raise ValueError("Synchronizer capability requires DMAWriter and DMAReader to be enabled.")
            self.synchronizer = LitePCIeDMASynchronizer(self.data_width)
            self.add_plugin_module(self.synchronizer)

        # Buffering --------------------------------------------------------------------------------
        if with_buffering:
            writer_depth = writer_buffering_depth if writer_buffering_depth is not None else buffering_depth
            reader_depth = reader_buffering_depth if reader_buffering_depth is not None else buffering_depth
            self.buffering = LitePCIeDMABuffering(
                data_width   = self.data_width,
                with_reader  = with_reader,
                with_writer  = with_writer,
                reader_depth = reader_depth,
                writer_depth = writer_depth,
            )
            if with_writer:
                self.comb += self.buffering.writer_enable.eq(self.writer.enable)
            if with_reader:
                self.comb += self.buffering.reader_enable.eq(self.reader.enable)

            self.add_plugin_module(self.buffering)

        # Monitor ----------------------------------------------------------------------------------
        if with_monitor:
            if with_writer:
                self.writer_monitor = stream.Monitor(self.sink,   count_width=16, with_overflows=True)
            if with_reader:
                self.reader_monitor = stream.Monitor(self.source, count_width=16, with_underflows=True)

        # Status -----------------------------------------------------------------------------------
        if with_status:
            if not (with_writer and with_reader):
                raise ValueError("Status capability requires DMAWriter and DMAReader to be enabled.")
            self.status = LitePCIeDMAStatus(
                endpoint      = endpoint,
                writer        = self.writer,
                reader        = self.reader,
                address_width = address_width,
                status_width  = status_width,

            )

    def add_plugin_module(self, m):
        self.comb += [
            self.source.connect(m.sink),
            m.source.connect(self.sink)
        ]
        self.sink, self.source = m.next_sink, m.next_source
