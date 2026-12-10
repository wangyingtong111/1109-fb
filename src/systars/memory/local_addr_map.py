"""
A block-aware local address map.

A compute block has a shape and a base: coordinate ``(row, col)`` of a ``rows x
cols`` block has linear address ``base + row * cols + col``.  Its last row
therefore reaches farther in a wide block than in a narrow one, even when both
use the same base.

The map stores the block's words in a small, fixed-capacity table of physical
slots.  Each slot carries the epoch, row and column that allocated it:

* only a written position of the active block is ``VALID``;
* a position outside the block's last row is a ``HOLE``;
* a position inside the block that has not been written yet is ``PENDING``.

The epoch is what separates a real zero from a stale zero.  A new block gets a
new epoch, so an old block's tail can never be reported as one of the new
block's undefined positions, whatever its data happens to be.  A complete block
keeps the map's full word width; the shape changes the number and addresses of
the words, not their data bandwidth.

Reads snapshot their block epoch, coordinate and status when accepted.  A later
block change neither redirects the request nor changes its valid range.  The
answer is available two clocks later (``read_latency``, default 2).  A hole is an
answer too (``state = HOLE`` with no valid word), so it does not stall a valid
request on the other port.  Reads never allocate a slot: polling the same
coordinate repeatedly does not create new entries.

Writes allocate the first free slot, reuse a matching slot, or reclaim an
unreferenced slot from an older epoch.  A slot referenced by an accepted,
still-pending read is never overwritten.  ``occupancy`` counts the union of
active-epoch slots and referenced slots, so it follows the valid positions of
the active block and already accepted requests rather than the total number of
blocks ever seen.

The storage is intended for small, synthesizable configurations.  Every output
has a default and every state is synchronous, so the generated RTL is latch-free.
"""

from __future__ import annotations

from amaranth import Array, Const, Module, Mux, Signal, unsigned
from amaranth.lib.wiring import Component, In, Out


HOLE = 0
PENDING = 1
VALID = 2

STATE_HOLE = HOLE
STATE_PENDING = PENDING
STATE_VALID = VALID

STATE_NAMES = {
    HOLE: "hole",
    PENDING: "pending",
    VALID: "valid",
}


def _bits(value: int) -> int:
    """Bits needed to represent integers below ``value`` (at least one)."""
    return max(1, (value - 1).bit_length())


class LocalAddrMap(Component):
    """
    A shape-aware local address map with two independent read ports.

    Ports:
        block_valid, block_ready, block_rows, block_cols, block_base:
            Start a new active block.  It takes effect on the next clock and gets
            a fresh epoch.
        block_epoch: The active block's epoch.
        write_valid, write_ready, write_row, write_col, write_data:
            Write one logical word.  ``slot`` is the allocated physical slot and
            ``phys`` is ``base + slot``.  ``linear`` is the block's linear local
            address, ``base + row * cols + col``.
        read_a_*, read_b_*:
            Two independent read ports.  ``req`` is accepted when ``ready`` is
            high (it always is, because each port has its own response pipeline).
            ``valid`` is the response strobe; ``state`` is the exact
            ``HOLE``/``PENDING``/``VALID`` result.  ``hit`` is high only for
            ``VALID``.  ``slot``/``phys`` name the physical word; ``linear`` is
            the logical block address.
        occupancy: Active-epoch slots plus referenced slots, as a union.
        in_flight: Accepted reads whose responses have not returned.
        busy: At least one read response is in flight.
    """

    def __init__(
        self,
        config=None,
        *,
        capacity: int | None = None,
        word_bits: int | None = None,
        addr_bits: int = 32,
        row_bits: int = 16,
        col_bits: int = 16,
        epoch_bits: int = 16,
        read_latency: int = 2,
        width: int | None = None,
        latency: int | None = None,
        data_bits: int | None = None,
    ):
        if isinstance(config, int):
            capacity = config if capacity is None else capacity
            config = None
        if width is not None:
            word_bits = width
        if data_bits is not None:
            word_bits = data_bits
        if latency is not None:
            read_latency = latency
        if capacity is None:
            capacity = 16
        if word_bits is None:
            word_bits = getattr(config, "sp_width", 32)
        if capacity < 1:
            raise ValueError("capacity must be at least 1")
        if word_bits < 1:
            raise ValueError("word_bits must be at least 1")
        if read_latency < 2:
            raise ValueError("read_latency must be at least 2")
        self.config = config
        self.capacity = capacity
        self.word_bits = word_bits
        self.addr_bits = addr_bits
        self.row_bits = row_bits
        self.col_bits = col_bits
        self.epoch_bits = epoch_bits
        self.read_latency = read_latency
        self.slot_bits = _bits(capacity)
        self.status_bits = 2

        ports = {
            "block_valid": In(1),
            "block_ready": Out(1),
            "block_rows": In(unsigned(row_bits)),
            "block_cols": In(unsigned(col_bits)),
            "block_base": In(unsigned(addr_bits)),
            "block_epoch": Out(unsigned(epoch_bits)),
            "write_valid": In(1),
            "write_ready": Out(1),
            "write_row": In(unsigned(row_bits)),
            "write_col": In(unsigned(col_bits)),
            "write_data": In(unsigned(word_bits)),
            "write_slot": Out(unsigned(self.slot_bits)),
            "write_phys": Out(unsigned(addr_bits)),
            "write_linear": Out(unsigned(addr_bits)),
            "occupancy": Out(range(capacity + 1)),
            "in_flight": Out(range(2 * read_latency + 1)),
            "busy": Out(1),
        }
        for tag in ("a", "b"):
            ports.update(
                {
                    f"read_{tag}_req": In(1),
                    f"read_{tag}_ready": Out(1),
                    f"read_{tag}_row": In(unsigned(row_bits)),
                    f"read_{tag}_col": In(unsigned(col_bits)),
                    f"read_{tag}_data": Out(unsigned(word_bits)),
                    f"read_{tag}_slot": Out(unsigned(self.slot_bits)),
                    f"read_{tag}_phys": Out(unsigned(addr_bits)),
                    f"read_{tag}_linear": Out(unsigned(addr_bits)),
                    f"read_{tag}_state": Out(self.status_bits),
                    f"read_{tag}_hit": Out(1),
                    f"read_{tag}_ok": Out(1),
                    f"read_{tag}_hole": Out(1),
                    f"read_{tag}_pending": Out(1),
                    f"read_{tag}_valid": Out(1),
                    f"read_{tag}_resp_valid": Out(1),
                }
            )
        super().__init__(ports)

    def elaborate(self, _platform):
        m = Module()
        capacity = self.capacity
        latency = self.read_latency
        offset_bits = self.row_bits + self.col_bits

        active_rows = Signal(unsigned(self.row_bits))
        active_cols = Signal(unsigned(self.col_bits))
        active_base = Signal(unsigned(self.addr_bits))
        active_epoch = Signal(unsigned(self.epoch_bits), init=1)

        entry_epoch = [
            Signal(unsigned(self.epoch_bits), name=f"entry_epoch_{i}") for i in range(capacity)
        ]
        entry_row = [
            Signal(unsigned(self.row_bits), name=f"entry_row_{i}") for i in range(capacity)
        ]
        entry_col = [
            Signal(unsigned(self.col_bits), name=f"entry_col_{i}") for i in range(capacity)
        ]
        entry_data = [
            Signal(unsigned(self.word_bits), name=f"entry_data_{i}") for i in range(capacity)
        ]
        entry_valid = [Signal(name=f"entry_valid_{i}") for i in range(capacity)]
        refs = [
            Signal(range(2 * latency + 1), name=f"entry_refs_{i}") for i in range(capacity)
        ]

        m.d.comb += [self.block_ready.eq(1), self.block_epoch.eq(active_epoch)]
        with m.If(self.block_valid):
            m.d.sync += [
                active_rows.eq(self.block_rows),
                active_cols.eq(self.block_cols),
                active_base.eq(self.block_base),
                active_epoch.eq(active_epoch + 1),
            ]

        def linear(row, col):
            value = Signal(offset_bits, name=None)
            m.d.comb += value.eq(row * active_cols + col)
            return value

        def entry_matches(epoch, row, col, prefix):
            found = Signal(name=f"{prefix}_found")
            slot = Signal(self.slot_bits, name=f"{prefix}_slot")
            m.d.comb += found.eq(0)
            for i in range(capacity):
                with m.If(
                    entry_valid[i]
                    & (entry_epoch[i] == epoch)
                    & (entry_row[i] == row)
                    & (entry_col[i] == col)
                ):
                    m.d.comb += [found.eq(1), slot.eq(i)]
            return found, slot

        # --- Write: match an existing active word, or take a free slot ---
        w_linear = linear(self.write_row, self.write_col)
        w_in_shape = Signal()
        m.d.comb += w_in_shape.eq(
            (self.write_row < active_rows) & (self.write_col < active_cols)
        )
        w_match, w_match_slot = entry_matches(
            active_epoch, self.write_row, self.write_col, "wr"
        )
        w_match_ref = Signal()
        m.d.comb += w_match_ref.eq(0)
        for i in range(capacity):
            with m.If(w_match & (w_match_slot == i)):
                m.d.comb += w_match_ref.eq(refs[i] != 0)

        w_free = Signal()
        w_free_slot = Signal(self.slot_bits)
        free_first = []
        not_any_earlier = Const(1)
        for i in range(capacity):
            reclaimable = ~entry_valid[i] | (
                (entry_epoch[i] != active_epoch) & (refs[i] == 0)
            )
            is_first = Signal(name=f"wr_free_{i}")
            m.d.comb += is_first.eq(reclaimable & not_any_earlier)
            free_first.append(is_first)
            with m.If(is_first):
                m.d.comb += w_free_slot.eq(i)
            not_any_earlier = not_any_earlier & ~reclaimable
        m.d.comb += w_free.eq(sum(free_first) != 0)

        w_take = Signal()
        w_slot = Signal(self.slot_bits)
        m.d.comb += [
            w_take.eq(w_in_shape & Mux(w_match, ~w_match_ref, w_free)),
            w_slot.eq(Mux(w_match, w_match_slot, w_free_slot)),
            self.write_ready.eq(w_take),
            self.write_slot.eq(w_slot),
            self.write_phys.eq(Mux(w_take, active_base + w_slot, 0)),
            self.write_linear.eq(active_base + w_linear),
        ]
        with m.If(self.write_valid & self.write_ready):
            for i in range(capacity):
                with m.If(w_slot == i):
                    m.d.sync += [
                        entry_epoch[i].eq(active_epoch),
                        entry_row[i].eq(self.write_row),
                        entry_col[i].eq(self.write_col),
                        entry_data[i].eq(self.write_data),
                        entry_valid[i].eq(1),
                    ]

        # --- Reads: snapshot at acceptance, then a fixed two-stage response ---
        ref_add = [Signal(range(3), name=f"ref_add_{i}") for i in range(capacity)]
        ref_drop = [Signal(range(3), name=f"ref_drop_{i}") for i in range(capacity)]
        add_terms = [[] for _ in range(capacity)]
        drop_terms = [[] for _ in range(capacity)]
        busy_terms = []

        for tag in ("a", "b"):
            req = getattr(self, f"read_{tag}_req")
            row = getattr(self, f"read_{tag}_row")
            col = getattr(self, f"read_{tag}_col")
            data = getattr(self, f"read_{tag}_data")
            slot_out = getattr(self, f"read_{tag}_slot")
            phys = getattr(self, f"read_{tag}_phys")
            lin = getattr(self, f"read_{tag}_linear")
            state = getattr(self, f"read_{tag}_state")
            hit = getattr(self, f"read_{tag}_hit")
            ok = getattr(self, f"read_{tag}_ok")
            hole = getattr(self, f"read_{tag}_hole")
            pending = getattr(self, f"read_{tag}_pending")
            resp = getattr(self, f"read_{tag}_valid")
            resp_alias = getattr(self, f"read_{tag}_resp_valid")

            read_linear = linear(row, col)
            in_shape = Signal(name=f"rd_{tag}_in_shape")
            m.d.comb += in_shape.eq((row < active_rows) & (col < active_cols))
            match, match_slot = entry_matches(active_epoch, row, col, f"rd_{tag}")
            take_hit = Signal(name=f"rd_{tag}_take_hit")
            m.d.comb += [
                take_hit.eq(req & in_shape & match),
                getattr(self, f"read_{tag}_ready").eq(1),
            ]

            vpipe = [Signal(name=f"rd_{tag}_v_{i}") for i in range(latency)]
            state_pipe = [
                Signal(self.status_bits, name=f"rd_{tag}_state_{i}") for i in range(latency)
            ]
            slot_pipe = [
                Signal(self.slot_bits, name=f"rd_{tag}_slot_{i}") for i in range(latency)
            ]
            data_pipe = [
                Signal(unsigned(self.word_bits), name=f"rd_{tag}_data_{i}")
                for i in range(latency)
            ]
            linear_pipe = [
                Signal(unsigned(self.addr_bits), name=f"rd_{tag}_linear_{i}")
                for i in range(latency)
            ]

            m.d.sync += [
                vpipe[0].eq(req),
                state_pipe[0].eq(Mux(take_hit, VALID, Mux(in_shape, PENDING, HOLE))),
                slot_pipe[0].eq(Mux(take_hit, match_slot, 0)),
                data_pipe[0].eq(Mux(take_hit, Array(entry_data)[match_slot], 0)),
                linear_pipe[0].eq(active_base + read_linear),
            ]
            for i in range(1, latency):
                m.d.sync += [
                    vpipe[i].eq(vpipe[i - 1]),
                    state_pipe[i].eq(state_pipe[i - 1]),
                    slot_pipe[i].eq(slot_pipe[i - 1]),
                    data_pipe[i].eq(data_pipe[i - 1]),
                    linear_pipe[i].eq(linear_pipe[i - 1]),
                ]
            busy_terms.extend(vpipe)

            for i in range(capacity):
                add_terms[i].append(take_hit & (match_slot == i))
                drop_terms[i].append(
                    vpipe[-1] & (state_pipe[-1] == VALID) & (slot_pipe[-1] == i)
                )

            visible_hit = vpipe[-1] & (state_pipe[-1] == VALID)
            m.d.comb += [
                resp.eq(vpipe[-1]),
                resp_alias.eq(vpipe[-1]),
                state.eq(state_pipe[-1]),
                data.eq(Mux(visible_hit, data_pipe[-1], 0)),
                slot_out.eq(Mux(visible_hit, slot_pipe[-1], 0)),
                phys.eq(Mux(visible_hit, active_base + slot_pipe[-1], 0)),
                lin.eq(linear_pipe[-1]),
                hit.eq(visible_hit),
                ok.eq(visible_hit),
                hole.eq(vpipe[-1] & (state_pipe[-1] == HOLE)),
                pending.eq(vpipe[-1] & (state_pipe[-1] == PENDING)),
            ]

        for i in range(capacity):
            m.d.comb += [
                ref_add[i].eq(sum(add_terms[i])),
                ref_drop[i].eq(sum(drop_terms[i])),
            ]
            m.d.sync += refs[i].eq(refs[i] + ref_add[i] - ref_drop[i])

        occupied = [Signal(name=f"entry_occupied_{i}") for i in range(capacity)]
        for i in range(capacity):
            m.d.comb += occupied[i].eq(
                (entry_valid[i] & (entry_epoch[i] == active_epoch)) | (refs[i] != 0)
            )
        in_flight = Signal(range(2 * latency + 1))
        m.d.comb += [
            in_flight.eq(sum(busy_terms)),
            self.in_flight.eq(in_flight),
            self.occupancy.eq(sum(occupied)),
            self.busy.eq(Mux(in_flight != 0, 1, 0)),
        ]
        return m


# Names callers use for the same block-shaped address map.
LocalAddressMap = LocalAddrMap
BlockAddressMap = LocalAddrMap
TileAddressMap = LocalAddrMap
BlockAddrMap = LocalAddrMap
TileAddrMap = LocalAddrMap
LocalMap = LocalAddrMap
TileMap = LocalAddrMap
AddressMap = LocalAddrMap


class LocalAddrMapModel:
    """The software model of :class:`LocalAddrMap`.

    It follows the RTL's epoch tags, three response states, two independent ports
    and slot reuse.  ``tick`` advances the response pipeline.
    """

    def __init__(self, capacity: int = 16, word_bits: int = 32, read_latency: int = 2):
        self.capacity = capacity
        self.word_bits = word_bits
        self.read_latency = max(2, read_latency)
        self.epoch = 1
        self.rows = 0
        self.cols = 0
        self.base = 0
        self._entries: list[tuple[int, int, int, int] | None] = [None] * capacity
        self._refs = [0] * capacity
        self._pending: list[list[tuple[int, int, int, int, int, int]]] = [[], []]
        self._clock = 0

    def begin_block(self, rows: int, cols: int, base: int = 0) -> int:
        """Start a block and return its fresh epoch."""
        if rows < 0 or cols < 0:
            raise ValueError("block shape must be non-negative")
        self.rows, self.cols, self.base = rows, cols, base
        self.epoch += 1
        return self.epoch

    start_block = begin_block
    new_block = begin_block
    set_block = begin_block

    def _in_shape(self, row: int, col: int) -> bool:
        return 0 <= row < self.rows and 0 <= col < self.cols

    def linear(self, row: int, col: int) -> int:
        return self.base + row * self.cols + col

    def _find(self, epoch: int, row: int, col: int) -> int | None:
        for i, entry in enumerate(self._entries):
            if entry is not None and entry[:3] == (epoch, row, col):
                return i
        return None

    def write(self, row: int, col: int, data: int) -> bool:
        """Write a logical word; returns whether it was accepted."""
        if not self._in_shape(row, col):
            return False
        slot = self._find(self.epoch, row, col)
        if slot is None:
            for i, entry in enumerate(self._entries):
                if entry is None or (entry[0] != self.epoch and self._refs[i] == 0):
                    slot = i
                    break
        if slot is None or self._refs[slot]:
            return False
        self._entries[slot] = (self.epoch, row, col, data)
        return True

    def write_slot(self, row: int, col: int, data: int) -> int | None:
        """The physical slot a successful :meth:`write` would use."""
        slot = self._find(self.epoch, row, col)
        if slot is not None:
            return slot if not self._refs[slot] else None
        for i, entry in enumerate(self._entries):
            if entry is None or (entry[0] != self.epoch and self._refs[i] == 0):
                return i
        return None

    def status(self, row: int, col: int) -> tuple[int, int, int]:
        """``(state, physical, data)`` for a read of this coordinate now."""
        if not self._in_shape(row, col):
            return HOLE, 0, 0
        slot = self._find(self.epoch, row, col)
        if slot is None:
            return PENDING, 0, 0
        return VALID, self.base + slot, self._entries[slot][3]

    def physical(self, row: int, col: int) -> int:
        """``base + physical slot`` if valid, else 0."""
        return self.status(row, col)[1]

    def slot(self, row: int, col: int) -> int | None:
        """The physical slot of a valid coordinate, if any."""
        return self._find(self.epoch, row, col)

    def issue_read(self, port: int, row: int, col: int) -> None:
        """Accept one read and queue its fixed-latency response."""
        if port not in (0, 1):
            raise ValueError("port must be 0 or 1")
        state_now, phys, data = self.status(row, col)
        slot = self._find(self.epoch, row, col) if state_now == VALID else 0
        if state_now == VALID:
            self._refs[slot] += 1
        self._pending[port].append(
            (self._clock + self.read_latency, state_now, slot, data, phys, self.linear(row, col))
        )

    def response(self, port: int):
        """Return ``(state, slot, physical, linear, data)`` when due, else ``None``."""
        pending = self._pending[port]
        if not pending or pending[0][0] > self._clock:
            return None
        _, state, slot, data, phys, linear = pending.pop(0)
        if state == VALID:
            self._refs[slot] -= 1
        return state, slot, phys, linear, data

    def read(self, port: int, row: int, col: int):
        """Issue a read, advance its latency and return its response."""
        self.issue_read(port, row, col)
        self.tick(self.read_latency)
        return self.response(port)

    @property
    def occupancy(self) -> int:
        return sum(
            1
            for i, entry in enumerate(self._entries)
            if (entry is not None and entry[0] == self.epoch) or self._refs[i]
        )

    def tick(self, clocks: int = 1) -> None:
        """Advance the response pipeline."""
        self._clock += clocks
