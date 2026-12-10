from dataclasses import dataclass

from amaranth import *
from amaranth.lib import wiring
from amaranth.utils import exact_log2

from .bus import Interface


__all__ = [
    "WriteRecord",
    "WishboneWriteMonitor",
    "WishboneByteMonitor",
    "WishboneWriteTracer",
    "WishboneMonitor",
]


FLAG_COMMITTED = 1 << 0
FLAG_ALL_IN_WINDOW = 1 << 1
FLAG_PARTIAL = 1 << 2
FLAG_CROSSES_WINDOW = 1 << 3


@dataclass(frozen=True)
class WriteRecord:
    """Decoded contents of one confirmed window write."""

    sequence: int
    address: int
    data: int
    select: int
    inside_mask: int
    outside_mask: int
    flags: int
    granularity: int = 8

    @property
    def lane_bytes(self):
        return self.granularity // 8

    @property
    def covered_data(self):
        value = 0
        for lane in range(self.select.bit_length()):
            if self.inside_mask & (1 << lane):
                shift = lane * self.granularity
                mask = (1 << self.granularity) - 1
                value |= self.data & (mask << shift)
        return value

    @property
    def byte_mask(self):
        mask = 0
        for lane in range(self.inside_mask.bit_length()):
            if self.inside_mask & (1 << lane):
                for offset in range(self.lane_bytes):
                    mask |= 1 << (lane * self.lane_bytes + offset)
        return mask


def window_lane_masks(*, address, select, data_width, granularity,
                      window_start, window_end):
    """Return ``(inside, outside)`` lane masks for a bus address."""
    lane_count = data_width // granularity
    word_bytes = data_width // 8
    lane_bytes = granularity // 8
    word_shift = exact_log2(word_bytes)

    inside = 0
    for lane in range(lane_count):
        lane_start = (address << word_shift) + lane * lane_bytes
        lane_end = lane_start + lane_bytes
        if lane_start < window_end and lane_end > window_start:
            inside |= 1 << lane

    selected = select & ((1 << lane_count) - 1)
    return selected & inside, selected & ~inside & ((1 << lane_count) - 1)


class WishboneWriteMonitor(Elaboratable):
    """Passively record confirmed Wishbone writes intersecting a byte window.

    The monitor only reads the bus. It never drives ``adr``, ``dat_w``,
    ``sel``, ``cyc``, ``stb``, ``we``, ``ack``, ``dat_r`` or any optional
    signal, so inserting it into a simulation or board build cannot alter the
    main path handshake or data.

    A request is latched when a write presentation starts. A diagnostic entry
    is enqueued only when the corresponding acknowledgement is observed. Holding
    the same bus values for several cycles therefore produces one record.

    The window bounds are byte addresses in the same address space as the
    Wishbone interface. For a 32-bit data bus with 8-bit granularity, bus
    ``adr`` selects a 32-bit word and ``sel`` selects its byte lanes.

    Parameters
    ----------
    bus : :class:`~amaranth_soc.wishbone.Interface`, optional
        Existing Wishbone interface to observe. If omitted, a compatible
        interface is created as :attr:`bus` (and :attr:`wb_bus`).
    addr_width, data_width, granularity :
        Bus geometry used when ``bus`` is not supplied.
    window_start, window_end : int
        Half-open byte-address window ``[window_start, window_end)``.
    window_base, window_size : int
        Alternative way to specify a half-open window.
    window : tuple(int, int)
        Another alternative for ``(window_start, window_end)``.
    depth : int
        Number of unread diagnostic records stored in the fixed-size queue.
        This storage does not depend on the size of any adjacent SRAM.
    status_width : int
        Width of sequence and counter signals.
    enable : bool
        Initial value of the runtime ``enable`` input.
    """

    def __init__(self, bus=None, wb_bus=None, *, addr_width=None, data_width=32,
                 granularity=8, window=None, window_start=None, window_end=None,
                 window_base=None, window_size=None, depth=16,
                 status_width=32, enable=True):
        observed_bus = bus if bus is not None else wb_bus
        if observed_bus is not None:
            if not isinstance(observed_bus, (Interface, wiring.FlippedInterface)):
                raise TypeError(f"bus must be a wishbone.Interface, not {observed_bus!r}")
            self.bus = observed_bus
            self.addr_width = bus.addr_width
            self.data_width = bus.data_width
            self.granularity = bus.granularity
        else:
            if addr_width is None:
                addr_width = 32
            if not isinstance(addr_width, int) or addr_width < 0:
                raise TypeError(f"addr_width must be a non-negative integer, not {addr_width!r}")
            if data_width not in (8, 16, 32, 64):
                raise ValueError(f"data_width must be 8, 16, 32 or 64, not {data_width!r}")
            if granularity not in (8, 16, 32, 64):
                raise ValueError(f"granularity must be 8, 16, 32 or 64, not {granularity!r}")
            if granularity > data_width:
                raise ValueError("granularity may not be greater than data_width")
            self.addr_width = addr_width
            self.data_width = data_width
            self.granularity = granularity
            self.bus = Interface(addr_width=addr_width, data_width=data_width,
                                 granularity=granularity)

        self.wb_bus = self.bus
        self.lane_count = self.data_width // self.granularity
        self.lane_bytes = self.granularity // 8
        self.word_bytes = self.data_width // 8
        self.word_shift = exact_log2(self.word_bytes)
        self.lane_mask = (1 << self.lane_count) - 1

        start, end = self._normalize_window(
            window=window, window_start=window_start, window_end=window_end,
            window_base=window_base, window_size=window_size)
        self.window_start = start
        self.window_end = end

        if not isinstance(depth, int) or depth < 1:
            raise TypeError(f"depth must be a positive integer, not {depth!r}")
        if not isinstance(status_width, int) or status_width < 1:
            raise TypeError(f"status_width must be a positive integer, not {status_width!r}")
        self.depth = depth
        self.status_width = status_width

        self.enable = Signal(1, init=1 if enable else 0, name="monitor_enable")
        self.clear = Signal(1, name="monitor_clear")
        self.diag_pop = Signal(1, name="diag_pop")

        self.diag_valid = Signal(name="diag_valid")
        self.record_valid = self.diag_valid
        self.diag_count = Signal(range(depth + 1), name="diag_count")
        self.diag_lost_count = Signal(status_width, name="diag_lost_count")
        self.diag_overflow = Signal(name="diag_overflow")
        self.pending = Signal(name="request_pending")

        self.request_count = Signal(status_width, name="write_request_count")
        self.commit_count = Signal(status_width, name="write_commit_count")
        self.hit_count = Signal(status_width, name="window_hit_count")
        self.aborted_count = Signal(status_width, name="aborted_request_count")

        self.record_sequence = Signal(status_width, name="record_sequence")
        self.record_address = Signal(self.addr_width, name="record_address")
        self.record_data = Signal(self.data_width, name="record_data")
        self.record_select = Signal(self.lane_count, name="record_select")
        self.record_inside_mask = Signal(self.lane_count, name="record_inside_mask")
        self.record_outside_mask = Signal(self.lane_count, name="record_outside_mask")
        self.record_flags = Signal(8, name="record_flags")
        self.record_covered_data = Signal(self.data_width, name="record_covered_data")

        self.pop = self.diag_pop
        self.read = self.diag_pop
        self.next_record = self.diag_pop
        self.valid = self.diag_valid
        self.count = self.diag_count
        self.overflow = self.diag_overflow
        self.lost_count = self.diag_lost_count

    def _normalize_window(self, *, window, window_start, window_end,
                          window_base, window_size):
        full_end = 1 << (self.addr_width + exact_log2(self.lane_count) +
                          exact_log2(self.lane_bytes))
        if window is not None:
            if (not isinstance(window, (tuple, list)) or len(window) != 2 or
                    not all(isinstance(value, int) for value in window)):
                raise TypeError("window must be a (start, end) pair of integers")
            start, end = int(window[0]), int(window[1])
        else:
            if window_start is not None:
                start = int(window_start)
            elif window_base is not None:
                start = int(window_base)
            else:
                start = 0

            if window_end is not None:
                end = int(window_end)
            elif window_size is not None:
                end = start + int(window_size)
            elif window_base is not None:
                end = start + full_end
            else:
                end = full_end

        if start < 0 or end <= start:
            raise ValueError(f"window must satisfy 0 <= start < end, got [{start:#x}, {end:#x})")
        return start, end

    def _lane_inside(self, address, lane):
        lane_start = (address << self.word_shift) + lane * self.lane_bytes
        lane_end = lane_start + self.lane_bytes
        return (lane_start < self.window_end) & (lane_end > self.window_start)

    def _masked_data(self, data, mask):
        chunks = []
        for lane in range(self.lane_count):
            chunk = data[lane * self.granularity:(lane + 1) * self.granularity]
            chunks.append(Mux(mask[lane], chunk, Const(0, self.granularity)))
        return Cat(chunks)

    def elaborate(self, platform):
        m = Module()
        bus = self.bus

        prev_request = Signal(name="prev_write_request")
        prev_ack = Signal(name="prev_ack")
        snap_address = Signal(self.addr_width, name="snap_address")
        snap_data = Signal(self.data_width, name="snap_data")
        snap_select = Signal(self.lane_count, name="snap_select")
        outstanding = Signal(name="outstanding_request")

        sequence_counter = Signal(self.status_width, name="sequence_counter")
        write_pointer = Signal(range(self.depth), name="queue_write_pointer")
        read_pointer = Signal(range(self.depth), name="queue_read_pointer")
        level = Signal(range(self.depth + 1), name="queue_level")

        sequence_storage = Array(Signal(self.status_width) for _ in range(self.depth))
        address_storage = Array(Signal(self.addr_width) for _ in range(self.depth))
        data_storage = Array(Signal(self.data_width) for _ in range(self.depth))
        select_storage = Array(Signal(self.lane_count) for _ in range(self.depth))
        inside_storage = Array(Signal(self.lane_count) for _ in range(self.depth))
        outside_storage = Array(Signal(self.lane_count) for _ in range(self.depth))
        flags_storage = Array(Signal(8) for _ in range(self.depth))

        request_now = bus.cyc & bus.stb & bus.we
        ack_now = bus.ack
        request_start = request_now & ~prev_request
        ack_rising = ack_now & ~prev_ack
        write_ack = ack_rising & (request_now | outstanding)

        commit_address = Mux(request_now, bus.adr, snap_address)
        commit_data = Mux(request_now, bus.dat_w, snap_data)
        commit_select = Mux(request_now, bus.sel, snap_select)

        inside_bits = [self._lane_inside(commit_address, lane)
                        for lane in range(self.lane_count)]
        inside_mask = Cat(inside_bits)
        selected_mask = commit_select & self.lane_mask
        inside_mask = selected_mask & inside_mask
        outside_mask = selected_mask & ~inside_mask & self.lane_mask
        has_inside = inside_mask != 0
        has_outside = outside_mask != 0

        flags = Const(FLAG_COMMITTED, 8)
        flags = flags | Mux(~has_outside, Const(FLAG_ALL_IN_WINDOW, 8), Const(0, 8))
        flags = flags | Mux(has_outside, Const(FLAG_PARTIAL | FLAG_CROSSES_WINDOW, 8),
                            Const(0, 8))

        queue_pop = self.diag_pop & (level != 0)
        has_room = level < self.depth
        push_request = self.enable & write_ack & has_inside
        accept_push = push_request & (has_room | queue_pop)
        push_lost = push_request & ~accept_push

        m.d.comb += [
            self.diag_valid.eq(level != 0),
            self.diag_count.eq(level),
            self.pending.eq(self.enable & (request_now | (outstanding != 0))),
            self.record_sequence.eq(sequence_storage[read_pointer]),
            self.record_address.eq(address_storage[read_pointer]),
            self.record_data.eq(data_storage[read_pointer]),
            self.record_select.eq(select_storage[read_pointer]),
            self.record_inside_mask.eq(inside_storage[read_pointer]),
            self.record_outside_mask.eq(outside_storage[read_pointer]),
            self.record_flags.eq(flags_storage[read_pointer]),
            self.record_covered_data.eq(
                self._masked_data(data_storage[read_pointer],
                                   inside_storage[read_pointer])),
        ]

        m.d.sync += [
            prev_request.eq(request_now),
            prev_ack.eq(ack_now),
        ]

        with m.If(self.enable):
            with m.If(request_now):
                m.d.sync += [
                    snap_address.eq(bus.adr),
                    snap_data.eq(bus.dat_w),
                    snap_select.eq(bus.sel),
                ]

            with m.If(request_start):
                m.d.sync += self.request_count.eq(self.request_count + 1)

            with m.If(write_ack):
                m.d.sync += [
                    self.commit_count.eq(self.commit_count + 1),
                    self.hit_count.eq(self.hit_count + Mux(has_inside, 1, 0)),
                ]

        with m.If(self.clear):
            m.d.sync += [
                write_pointer.eq(0),
                read_pointer.eq(0),
                level.eq(0),
                outstanding.eq(0),
                self.diag_lost_count.eq(0),
                self.diag_overflow.eq(0),
                self.request_count.eq(0),
                self.commit_count.eq(0),
                self.hit_count.eq(0),
                self.aborted_count.eq(0),
                sequence_counter.eq(0),
            ]
        with m.Else():
            with m.If(write_ack):
                m.d.sync += outstanding.eq(0)
            with m.Elif(self.enable & request_start):
                m.d.sync += outstanding.eq(1)
            with m.Elif(prev_request & ~request_now & (outstanding != 0)):
                m.d.sync += [
                    outstanding.eq(0),
                    self.aborted_count.eq(self.aborted_count + 1),
                ]

            with m.If(push_lost):
                m.d.sync += [
                    self.diag_lost_count.eq(self.diag_lost_count + 1),
                    self.diag_overflow.eq(1),
                ]

            with m.If(accept_push):
                m.d.sync += [
                    sequence_storage[write_pointer].eq(sequence_counter),
                    address_storage[write_pointer].eq(commit_address),
                    data_storage[write_pointer].eq(commit_data),
                    select_storage[write_pointer].eq(commit_select),
                    inside_storage[write_pointer].eq(inside_mask),
                    outside_storage[write_pointer].eq(outside_mask),
                    flags_storage[write_pointer].eq(flags),
                    sequence_counter.eq(sequence_counter + 1),
                    write_pointer.eq(write_pointer + 1),
                ]

            with m.If(queue_pop):
                m.d.sync += read_pointer.eq(read_pointer + 1)

            m.d.sync += level.eq(level + accept_push - queue_pop)

        return m


WishboneByteMonitor = WishboneWriteMonitor
WishboneWriteTracer = WishboneWriteMonitor
WishboneMonitor = WishboneWriteMonitor
