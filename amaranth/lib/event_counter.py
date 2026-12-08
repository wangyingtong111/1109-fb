"""Wide event counter with a coherent narrow snapshot read port."""

from amaranth.hdl import Cat, ClockDomain, Const, Elaboratable, Module, Mux, Signal


__all__ = ["SnapshotEventCounter", "EventCounter", "SnapshotCounter"]


class SnapshotEventCounter(Elaboratable):
    """Count events and read a wider counter through stable narrow segments.

    The live counter accepts at most one event per clock cycle.  An event is
    counted on the active edge whenever ``event`` is asserted; snapshot reads
    never stall or alter the counting path.

    A rising edge on ``snapshot_req`` captures the count and clear round in one
    clock edge.  The captured registers remain unchanged until the next
    snapshot request or reset.  The narrow read port selects a segment with
    ``read_addr``; every segment is read from the same captured word, so reading
    the high segment before the low segment, or the reverse, reconstructs one
    confirmed instant.  Repeated reads of an address return the same value.

    ``clear`` replaces the live count with the start of a new clear round and
    increments ``round``.  If ``event`` is asserted in the same cycle, that
    event belongs to the new round: the next count is one.  ``clear_event``
    exposes this overlap combinationally.  Synchronous ``rst`` has priority and
    returns the counter, round, snapshot and handshake state to their reset
    values.

    Parameters
    ----------
    width:
        Width of the event counter and captured snapshot.
    read_width:
        Width of one narrow read segment.  It defaults to half of ``width``.
        The snapshot is divided into ``ceil(width / read_width)`` segments;
        address zero selects the least-significant segment.
    init:
        Reset value of the live counter.  An explicit clear always sets the
        cleared round count to zero, or one when the clear-cycle event is
        present.
    round_width:
        Width of the clear-round tag captured with each snapshot.
    """

    def __init__(self, width, *, read_width=None, init=0, round_width=4):
        if not isinstance(width, int) or width < 1:
            raise TypeError("width must be a positive integer, not {!r}".format(width))
        if read_width is None:
            read_width = (width + 1) // 2
        if not isinstance(read_width, int) or read_width < 1:
            raise TypeError("read_width must be a positive integer, not {!r}".format(read_width))
        if read_width > width:
            raise ValueError("read_width must not be wider than width")
        if not isinstance(init, int) or not 0 <= init < (1 << width):
            raise ValueError("init must fit in {} bits".format(width))
        if not isinstance(round_width, int) or round_width < 1:
            raise TypeError("round_width must be a positive integer, not {!r}".format(round_width))

        self.width = width
        self.read_width = read_width
        self.init = init
        self.round_width = round_width
        self.segments = (width + read_width - 1) // read_width

        self.clock_domain = ClockDomain("sync")
        self.clk = self.clock_domain.clk
        self.rst = self.clock_domain.rst

        self.event = Signal(name="event_i")
        self.clear = Signal(name="clear")
        self.clear_event = Signal(name="clear_event")
        self.count = Signal(width, init=init, name="count")
        self.round = Signal(round_width, name="round")

        self.snapshot_req = Signal(name="snapshot_req")
        self.snapshot = self.snapshot_req
        self.snapshot_request = self.snapshot_req
        self.snapshot_prev = Signal(name="snapshot_prev")
        self.snapshot_ack = Signal(name="snapshot_ack")
        self.snapshot_valid = Signal(name="snapshot_valid")
        self.snapshot_ready = self.snapshot_valid
        self.snapshot_count = Signal(width, name="snapshot_count")
        self.snapshot_round = Signal(round_width, name="snapshot_round")
        self.snapshot_epoch = self.snapshot_round
        self.epoch = self.round

        self.read_addr = Signal(range(self.segments), name="read_addr")
        self.addr = self.read_addr
        self.read_en = Signal(name="read_en")
        self.read_data = Signal(read_width, name="read_data")
        self.rdata = self.read_data
        self.read_valid = Signal(name="read_valid")
        self.read_ready = self.read_valid
        self.rvalid = self.read_valid
        self.rready = self.read_valid
        self.read_ack = Signal(name="read_ack")
        self.rack = self.read_ack

    def port_list(self):
        return [
            self.clk,
            self.rst,
            self.event,
            self.clear,
            self.clear_event,
            self.count,
            self.round,
            self.snapshot_req,
            self.snapshot_ack,
            self.snapshot_valid,
            self.snapshot_count,
            self.snapshot_round,
            self.read_addr,
            self.read_en,
            self.read_data,
            self.read_valid,
            self.read_ack,
        ]

    def elaborate(self, platform):
        m = Module()
        m.domains += self.clock_domain

        count_next = Mux(
            self.clear,
            Mux(self.event, Const(1, self.width), Const(0, self.width)),
            Mux(self.event, self.count + 1, self.count),
        )
        round_next = Mux(self.clear, self.round + 1, self.round)

        m.d.comb += self.clear_event.eq(self.clear & self.event)
        m.d.sync += [
            self.count.eq(count_next),
            self.round.eq(round_next),
        ]

        take_snapshot = self.snapshot_req & ~self.snapshot_prev
        m.d.sync += self.snapshot_prev.eq(self.snapshot_req)
        m.d.sync += self.snapshot_ack.eq(take_snapshot)
        with m.If(take_snapshot):
            m.d.sync += [
                self.snapshot_count.eq(count_next),
                self.snapshot_round.eq(round_next),
                self.snapshot_valid.eq(1),
            ]

        with m.Switch(self.read_addr):
            for segment_index in range(self.segments):
                start = segment_index * self.read_width
                end = min(self.width, start + self.read_width)
                segment = self.snapshot_count[start:end]
                padding = self.read_width - (end - start)
                if padding:
                    segment = Cat(segment, Const(0, padding))
                with m.Case(segment_index):
                    m.d.comb += self.read_data.eq(segment)
            with m.Default():
                m.d.comb += self.read_data.eq(Const(0, self.read_width))

        m.d.comb += [
            self.read_valid.eq(self.snapshot_valid),
            self.read_ack.eq(self.read_en & self.snapshot_valid),
        ]

        return m


EventCounter = SnapshotEventCounter
SnapshotCounter = SnapshotEventCounter
