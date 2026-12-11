from enum import Enum, auto

from amaranth import Array, Module, Mux, Signal, unsigned
from amaranth.lib import wiring
from amaranth.lib.wiring import In, Out

from .interfaces import MemoryBusSignature, MemoryRequestLayout
from .utils import one_hot_encode


def _incr(signal, modulo):
    if modulo == 2 ** len(signal):
        return signal + 1
    else:
        return Mux(signal == modulo - 1, 0, signal + 1)


class _PartialReadState(Enum):
    # No read of a partially buffered word is in progress. This must be the first member so that its value is 0 and
    # it matches the reset value of the state signal.
    IDLE = 0
    # The read hit a buffered entry with a partial write strobe. Wait until that entry has been drained into the
    # backend so that the unmodified bytes can actually be read back from the backend instead of returning stale data.
    WAIT_DRAIN = auto()
    # The backend read request for the partially buffered word is being issued
    ISSUE_READ = auto()
    # Waiting for the backend to return the data of the partially buffered word
    WAIT_BE_READ = auto()


class WriteBuffer(wiring.Component):
    def __init__(self, *, signature: MemoryBusSignature, depth: int, frontend_data_width: int | None = None):
        """A write buffer with configurable depth.

        Writes to the same address will be merged. Reads that can be fulfilled
        by the data in the buffer will be answered in 1 cycle. Reads with
        addresses for which there are no writes in the buffer will have priority
        over writes from the buffer.

        A read that hits a buffered entry whose write strobe covers the whole word is answered from the buffer in one
        cycle. A read that hits an entry with a partial write strobe is handled per byte: the bytes already accepted
        into the buffer are kept track of individually, while the unmodified bytes are read from the backend. Because
        those unmodified bytes only become readable from the backend once the buffered write has actually been written
        back, such a read first lets the matching entry drain into the backend and then issues the backend read.

        When the buffer's bus is exactly as wide as a frontend word (``frontend_data_width == signature.data_width``),
        the response is assembled by merging the identity snapshot of the buffered request (its accepted bytes) with
        the bytes read from the backend, so every byte can be attributed to either the buffered write or the backend
        read and bytes without a source are taken from the backend. A late backend read response is merged with the
        snapshot and can therefore never change the identity of a newer write to the same address. When the backend bus
        is wider than a frontend word, a single bus word packs several frontend words whose byte lanes are selected by
        the address; after the matching entry has drained, every byte lane is already correct in the backend, so the
        backend word is returned directly without a cross-lane merge. In both cases the time the FE has to wait is
        bounded by the backend write and read latencies.

        Args:
            signature (MemoryBusSignature): The signature of the memory bus.
            depth (int): The number of write requests that can be buffered.
            frontend_data_width (int, optional): Data width in bits of one frontend word that flows through this
                buffer. Used to decide whether a per-byte merge is safe. Defaults to the bus data width, which keeps
                the buffer usable on its own without supplying any extra range information.
        """
        self.mem_signature = signature
        self.depth = depth
        self.request_layout = MemoryRequestLayout(signature)
        self.width = self.request_layout.size
        self.byte_size = signature.data_width // signature.bytes_per_word
        if frontend_data_width is None:
            frontend_data_width = signature.data_width
        # The per-byte identity merge is only valid when a frontend word fills the whole bus word. With a wider
        # backend, byte lanes of different frontend words share one bus word and must not be merged across lanes.
        self.per_byte_merge = frontend_data_width == signature.data_width
        super().__init__({"fe": In(signature), "be": Out(signature)})

    def elaborate(self, platform):
        m = Module()

        level = Signal(range(self.depth + 1))
        write_ptr = Signal(range(self.depth))
        read_ptr = Signal(range(self.depth))

        storage = Array([Signal(self.request_layout, name=f"storage[{i}]") for i in range(self.depth)])

        addr_match_vec = Signal(unsigned(self.depth))
        for idx, el in enumerate(storage):
            # Find out whether the requested address is in the FIFO or not
            # only look at valid entries of the FIFO!!!
            m.d.comb += addr_match_vec[idx].eq(
                (el.address == self.fe.address)
                & (
                    (level == self.depth)
                    | Mux(
                        read_ptr <= write_ptr,
                        (idx >= read_ptr) & (idx < write_ptr),
                        (idx >= read_ptr) | (idx < write_ptr),
                    )
                )
            )
        addr_match_idx = Signal(range(self.depth))
        m.d.comb += addr_match_idx.eq(one_hot_encode(m, addr_match_vec))

        # Whether a FIFO entry is currently valid, independent of the (not necessarily stable during a partial read)
        # FE address. Used to track the draining of the entry that a partial read is waiting for.
        entry_valid_vec = Signal(unsigned(self.depth))
        for idx in range(self.depth):
            m.d.comb += entry_valid_vec[idx].eq(
                (level == self.depth)
                | Mux(
                    read_ptr <= write_ptr,
                    (idx >= read_ptr) & (idx < write_ptr),
                    (idx >= read_ptr) | (idx < write_ptr),
                )
            )

        # Buffers for data read from FIFO
        read_data_buffer = Signal(unsigned(self.mem_signature.data_width))
        read_data_valid_buffer = Signal()
        # Whether we're awaitng the response to a read request from the BE
        outstanding_be_read_response = Signal()
        # Only capture the BE read data for the direct read path (outstanding_be_read_response). The partial read FSM
        # owns the BE response itself and merges it with the buffered bytes, so capturing it here unconditionally would
        # overwrite the merged response with the unmodified backend data and return the wrong word to the FE.
        with m.If(self.be.read_data_valid & outstanding_be_read_response):
            m.d.sync += [
                # clear outstanding response signal
                outstanding_be_read_response.eq(0),
                # put the BE read data into our buffer
                read_data_buffer.eq(self.be.read_data),
                read_data_valid_buffer.eq(1),
            ]
        # Output the BE read data if we're awaiting a response from the BE, else output the buffered data
        with m.If(outstanding_be_read_response):
            m.d.comb += [
                self.fe.read_data.eq(self.be.read_data),
                self.fe.read_data_valid.eq(self.be.read_data_valid),
            ]
        with m.Else():
            m.d.comb += [
                self.fe.read_data.eq(read_data_buffer),
                self.fe.read_data_valid.eq(read_data_valid_buffer),
            ]

        fe_read = self.fe.request_valid & ~self.fe.write_strobe.any()
        fe_write = self.fe.request_valid & self.fe.write_strobe.any()
        fifo_read = Signal()
        fifo_write = Signal()

        # Whether the buffered entry that matches the FE address covers the whole word
        full_word_match = Signal()
        m.d.comb += full_word_match.eq(addr_match_vec.any() & storage[addr_match_idx].write_strobe.all())
        # Whether the buffered entry that matches the FE address only covers part of the word
        partial_word_match = Signal()
        m.d.comb += partial_word_match.eq(addr_match_vec.any() & ~storage[addr_match_idx].write_strobe.all())

        # FSM that handles reads of words for which only some bytes have been written into the buffer. The matching
        # entry is first drained into the backend, after which the missing (unmodified) bytes are read from the
        # backend and merged with the accepted bytes of the buffered request.
        partial_read_state = Signal(_PartialReadState)
        # Identity snapshot of the buffered request taken when the partial read is accepted. The merge is always done
        # with this snapshot and never with the (possibly updated) FIFO entry, so a late backend read response can
        # never be merged with a newer write to the same address and change the identity of the originally buffered
        # request. The snapshot stays owned by this read even while the FE is stalled and the entry is draining.
        partial_read_data = Signal(unsigned(self.mem_signature.data_width))
        partial_read_strobe = Signal(unsigned(self.mem_signature.bytes_per_word))
        partial_read_address = Signal(self.fe.address.shape())
        # Whether the entry that the in-progress partial read is waiting for is still buffered. Unlike addr_match_vec
        # this compares against the latched snapshot address, so it keeps working once the FE changes its address while
        # the FSM is draining the FIFO.
        snapshot_match_vec = Signal(unsigned(self.depth))
        for idx, el in enumerate(storage):
            m.d.comb += snapshot_match_vec[idx].eq((el.address == partial_read_address) & entry_valid_vec[idx])
        snapshot_still_buffered = Signal()
        m.d.comb += snapshot_still_buffered.eq(snapshot_match_vec.any())
        # The data that will be returned to the FE after the backend read of the partially buffered word completes
        merged_read_data = Signal(unsigned(self.mem_signature.data_width))
        if self.per_byte_merge:
            # The bus word is exactly one frontend word: merge the accepted bytes from the identity snapshot with the
            # unmodified bytes read from the backend on a per-byte basis.
            for byte_idx in range(self.mem_signature.bytes_per_word):
                snapshot_byte = partial_read_data.word_select(byte_idx, self.byte_size)
                backend_byte = self.be.read_data.word_select(byte_idx, self.byte_size)
                m.d.comb += merged_read_data.word_select(byte_idx, self.byte_size).eq(
                    Mux(partial_read_strobe[byte_idx], snapshot_byte, backend_byte)
                )
        else:
            # The bus word packs several frontend words. The matching entry has already drained, so every byte lane is
            # correct in the backend and the backend word is returned as a whole instead of merging across lanes.
            m.d.comb += merged_read_data.eq(self.be.read_data)

        with m.If(~outstanding_be_read_response | self.be.read_data_valid):
            with m.If(partial_read_state == _PartialReadState.IDLE):
                # Accept new requests when neither a direct backend read nor a partial backend read is in progress
                with m.If(fe_read & ~addr_match_vec.any()):
                    # Send FE read request directly to BE, the requested address is not in the FIFO
                    m.d.comb += [
                        self.be.address.eq(self.fe.address),
                        self.be.write_strobe.eq(0),
                        self.be.request_valid.eq(1),
                        self.fe.port_ready.eq(self.be.port_ready),
                    ]
                    with m.If(self.be.port_ready):
                        m.d.sync += outstanding_be_read_response.eq(1)
                with m.Elif(fe_read & full_word_match):
                    # Read request can be answered in one cycle by the buffer because the address is in the
                    # buffer and the write strobe there is all ones
                    m.d.comb += self.fe.port_ready.eq(1)
                    m.d.sync += [
                        read_data_buffer.eq(storage[addr_match_idx].write_data),
                        read_data_valid_buffer.eq(1),
                    ]
                with m.Elif(fe_read & partial_word_match):
                    # Only some bytes of the requested word have been accepted into the buffer. Snapshot the identity
                    # of the buffered request and wait for it to be written back to the backend before reading the
                    # unmodified bytes from there. The FE is stalled (port_ready stays 0) for a bounded amount of time.
                    matched_request = storage[addr_match_idx]
                    m.d.comb += self.fe.port_ready.eq(1)
                    m.d.sync += [
                        partial_read_state.eq(_PartialReadState.WAIT_DRAIN),
                        partial_read_data.eq(matched_request.write_data),
                        partial_read_strobe.eq(matched_request.write_strobe),
                        partial_read_address.eq(self.fe.address),
                        # Clear the response buffer so the FE cannot mistake the response of a previous request for
                        # the answer to this read while the FSM is draining the entry and reading from the backend.
                        read_data_valid_buffer.eq(0),
                    ]
                with m.Else():
                    # We're receiving a write request. Clear the response buffer because it contains false/unwanted
                    # data and the FE should not think that its request got processed already.
                    with m.If(self.fe.request_valid):
                        m.d.sync += read_data_valid_buffer.eq(0)

                    with m.If(fe_write):
                        with m.If(addr_match_vec.any() & ((~fifo_read) | (read_ptr != addr_match_idx))):
                            # Write to an address thats already in the buffer and the element in
                            # the buffer is not currently being sent to the main memory
                            # Merge the two writes
                            fifo_req = storage[addr_match_idx]
                            # Merge write strobe
                            m.d.sync += fifo_req.write_strobe.eq(fifo_req.write_strobe | self.fe.write_strobe)
                            # Merge write data
                            for idx, new_strobe_bit in enumerate(self.fe.write_strobe):
                                new_byte = self.fe.write_data.word_select(idx, self.byte_size)
                                data_byte_in_fifo = fifo_req.write_data.word_select(idx, self.byte_size)
                                with m.If(new_strobe_bit):
                                    m.d.sync += data_byte_in_fifo.eq(new_byte)
                            # Accept FE request
                            m.d.comb += self.fe.port_ready.eq(1)
                        with m.Elif((level != self.depth) | fifo_read):
                            # Write to an address that is not already in the buffer and the buffer is not
                            # yet full -> Put write into buffer
                            m.d.comb += [self.fe.port_ready.eq(1), fifo_write.eq(1)]
                            m.d.sync += [
                                storage[write_ptr].address.eq(self.fe.address),
                                storage[write_ptr].write_data.eq(self.fe.write_data),
                                storage[write_ptr].write_strobe.eq(self.fe.write_strobe),
                            ]

                    with m.If(level > 0):
                        # Send buffered request to BE
                        req = storage[read_ptr]
                        m.d.comb += [
                            self.be.address.eq(req.address),
                            self.be.write_strobe.eq(req.write_strobe),
                            self.be.write_data.eq(req.write_data),
                            self.be.request_valid.eq(1),
                            fifo_read.eq(self.be.port_ready),
                        ]

            with m.Elif(partial_read_state == _PartialReadState.WAIT_DRAIN):
                # Keep draining the FIFO into the backend in FIFO order. The entry that this read is waiting for is
                # drained once no valid FIFO entry with the latched snapshot address is left anymore. The snapshot
                # address is used instead of the (potentially unstable) FE address.
                with m.If(level > 0):
                    req = storage[read_ptr]
                    m.d.comb += [
                        self.be.address.eq(req.address),
                        self.be.write_strobe.eq(req.write_strobe),
                        self.be.write_data.eq(req.write_data),
                        self.be.request_valid.eq(1),
                        fifo_read.eq(self.be.port_ready),
                    ]
                with m.If(~snapshot_still_buffered):
                    # The matching entry has left the buffer, so all unmodified bytes can now be read from the backend
                    m.d.sync += partial_read_state.eq(_PartialReadState.ISSUE_READ)

            with m.Elif(partial_read_state == _PartialReadState.ISSUE_READ):
                # Issue the backend read of the partially buffered word until the backend accepts it
                m.d.comb += [
                    self.be.address.eq(partial_read_address),
                    self.be.write_strobe.eq(0),
                    self.be.request_valid.eq(1),
                ]
                with m.If(self.be.port_ready):
                    m.d.comb += self.fe.port_ready.eq(1)
                    m.d.sync += partial_read_state.eq(_PartialReadState.WAIT_BE_READ)

            with m.Elif(partial_read_state == _PartialReadState.WAIT_BE_READ):
                # Forward the backend response to the FE, merging in the bytes that were accepted into the buffer
                m.d.comb += [
                    self.fe.read_data.eq(merged_read_data),
                    self.fe.read_data_valid.eq(self.be.read_data_valid),
                ]
                with m.If(self.be.read_data_valid):
                    m.d.sync += [
                        partial_read_state.eq(_PartialReadState.IDLE),
                        read_data_buffer.eq(merged_read_data),
                        read_data_valid_buffer.eq(1),
                    ]

            # Update pointers
            with m.If(fifo_write):
                m.d.sync += write_ptr.eq(_incr(write_ptr, self.depth))
            with m.If(fifo_read):
                m.d.sync += read_ptr.eq(_incr(read_ptr, self.depth))

            # Update level
            with m.If(fifo_write & ~fifo_read):
                m.d.sync += level.eq(level + 1)
            with m.If(~fifo_write & fifo_read):
                m.d.sync += level.eq(level - 1)

        return m
