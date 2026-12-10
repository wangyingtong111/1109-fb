from amaranth import *
from amaranth.lib import enum
from amaranth.lib.fifo import SyncFIFO

from .bus import Feature, Interface


__all__ = [
    "WriteOutcome",
    "RetryWriteController",
    "RetryController",
    "RetryWriteTracker",
    "RetryTracker",
    "WriteRetryController",
    "WriteRetryTracker",
    "RetryManager",
    "WriteRetryManager",
    "RetryHandler",
]


class WriteOutcome(enum.Enum):
    """Settlement outcome of one write request."""

    PENDING = 0
    SUCCESS = 1
    RETRY = 2
    ERROR = 3


class RetryWriteController(Elaboratable):
    """Retry-aware Wishbone write controller with an independent success log.

    The controller accepts a stream of write requests and drives a classic
    Wishbone initiator interface with ``ACK``, ``ERR`` and ``RTY`` responses.
    A retry response does not allocate another queue entry or success record:
    the same request is reissued after a fixed, parameter-independent gap.
    Only a mutually exclusive ``ACK`` or ``ERR`` boundary removes the request
    from the fixed-depth queue.

    Successful writes produce a registered one-cycle ``success_strobe`` and
    stable ``record_*`` fields containing the cycle timestamp and write
    content. Retry and error events have their own strobes and latched status.
    When an active request has no valid termination response, ``no_status``
    is asserted; an optional fixed watchdog can additionally latch
    ``missing_status``.

    Parameters
    ----------
    bus : :class:`..wishbone.Interface`, optional
        Existing Wishbone initiator interface to drive. If omitted, a new
        32-bit interface with ``ERR``, ``RTY`` and ``STALL`` is created.
    addr_width : int
        Wishbone address width.
    data_width : int
        Wishbone data width (8, 16, 32 or 64).
    granularity : int, optional
        Wishbone granularity. Defaults to ``data_width``.
    capacity : int
        Fixed number of queued/original write transactions. Retries reuse the
        same entry and therefore do not increase this capacity.
    time_width : int
        Width of the free-running cycle counter and success timestamp.
    sequence_width : int
        Width of the per-original-request sequence number stored in records.
    tag_width : int
        Optional width of an externally supplied request tag.
    retry_gap : int
        Number of system cycles for which ``CYC``/``STB`` are deasserted after
        an ``RTY`` boundary before the same write is reissued.
    timeout_cycles : int
        Fixed watchdog threshold for a responseless active request. Zero
        disables the latched timeout; the combinational ``no_status`` hint
        remains available.
    """

    def __init__(
        self,
        bus=None,
        *,
        addr_width=32,
        data_width=32,
        width=None,
        granularity=None,
        capacity=4,
        depth=None,
        queue_depth=None,
        fifo_depth=None,
        time_width=32,
        timestamp_width=None,
        sequence_width=16,
        id_width=None,
        tag_width=0,
        retry_gap=1,
        retry_delay=None,
        timeout_cycles=0,
        timeout=None,
        name=None,
    ):
        if width is not None:
            data_width = width
        if depth is not None:
            capacity = depth
        elif queue_depth is not None:
            capacity = queue_depth
        elif fifo_depth is not None:
            capacity = fifo_depth
        if timestamp_width is not None:
            time_width = timestamp_width
        if id_width is not None:
            sequence_width = id_width
        if retry_delay is not None:
            retry_gap = retry_delay
        if timeout is not None:
            timeout_cycles = timeout

        if not isinstance(addr_width, int) or addr_width <= 0:
            raise ValueError("addr_width must be a positive integer")
        if data_width not in (8, 16, 32, 64):
            raise ValueError("data_width must be one of 8, 16, 32 or 64")
        if granularity is None:
            granularity = data_width
        if granularity not in (8, 16, 32, 64) or granularity > data_width:
            raise ValueError("granularity must be one of 8, 16, 32 or 64")
        if not isinstance(capacity, int) or capacity < 1:
            raise ValueError("capacity must be a positive integer")
        if not isinstance(time_width, int) or time_width <= 0:
            raise ValueError("time_width must be a positive integer")
        if not isinstance(sequence_width, int) or sequence_width <= 0:
            raise ValueError("sequence_width must be a positive integer")
        if not isinstance(tag_width, int) or tag_width < 0:
            raise ValueError("tag_width must be a non-negative integer")
        if not isinstance(retry_gap, int) or retry_gap < 1:
            raise ValueError("retry_gap must be a positive integer")
        if not isinstance(timeout_cycles, int) or timeout_cycles < 0:
            raise ValueError("timeout_cycles must be a non-negative integer")

        self.name = name
        self.addr_width = addr_width
        self.data_width = data_width
        self.granularity = granularity
        self.sel_width = data_width // granularity
        self.capacity = capacity
        self.time_width = time_width
        self.sequence_width = sequence_width
        self.tag_width = tag_width
        self.retry_gap = retry_gap
        self.timeout_cycles = timeout_cycles

        if bus is None:
            self.wb = Interface(
                addr_width=addr_width,
                data_width=data_width,
                granularity=granularity,
                features={Feature.ERR, Feature.RTY, Feature.STALL},
            )
        else:
            if not isinstance(bus, Interface):
                raise TypeError("bus must be a wishbone.Interface instance")
            self.wb = bus
            addr_width = bus.addr_width
            data_width = bus.data_width
            granularity = bus.granularity
            self.addr_width = addr_width
            self.data_width = data_width
            self.granularity = granularity
            self.sel_width = data_width // granularity
        self.bus = self.wb

        # Upstream write command stream.
        self.cmd_valid = Signal(name="cmd_valid")
        self.cmd_ready = Signal(name="cmd_ready")
        self.cmd_addr = Signal(addr_width, name="cmd_addr")
        self.cmd_data = Signal(data_width, name="cmd_data")
        self.cmd_sel = Signal(self.sel_width, init=(1 << self.sel_width) - 1,
                              name="cmd_sel")
        self.cmd_tag = Signal(tag_width, name="cmd_tag") if tag_width else None
        self.busy = Signal(name="busy")
        self.queue_level = Signal(range(capacity + 1), name="queue_level")
        self.state = Signal(1, init=0, name="retry_state")
        self.wait_count = Signal(
            range(timeout_cycles + 1) if timeout_cycles else 1,
            name="response_wait_count",
        )
        self.timeout_event = Signal(name="response_timeout_event")

        # Run-time bookkeeping and independent success record.
        self.cycle_count = Signal(time_width, name="cycle_count")
        self.request_sequence = Signal(sequence_width, name="request_sequence")
        self.success_count = Signal(time_width, name="success_count")
        self.result = Signal(WriteOutcome, init=WriteOutcome.PENDING, name="result")
        self.result_sequence = Signal(sequence_width, name="result_sequence")

        self.success_strobe = Signal(name="success_strobe")
        self.retry_strobe = Signal(name="retry_strobe")
        self.error_strobe = Signal(name="error_strobe")
        self.missing_strobe = Signal(name="missing_strobe")
        self.protocol_error_strobe = Signal(name="protocol_error_strobe")

        self.retry_status = Signal(name="retry_status")
        self.missing_status = Signal(name="missing_status")
        self.protocol_error = Signal(name="protocol_error")
        self.no_status = Signal(name="no_status")
        self.status_valid = Signal(name="status_valid")
        self.clear_status = Signal(name="clear_status")

        self.record_time = Signal(time_width, name="record_time")
        self.record_addr = Signal(addr_width, name="record_addr")
        self.record_data = Signal(data_width, name="record_data")
        self.record_sel = Signal(self.sel_width, name="record_sel")
        self.record_tag = Signal(tag_width, name="record_tag") if tag_width else None
        self.record_sequence = Signal(sequence_width, name="record_sequence")

        # Convenient aliases for common testbench/API naming conventions.
        self.write_valid = self.cmd_valid
        self.write_ready = self.cmd_ready
        self.write_addr = self.cmd_addr
        self.write_data = self.cmd_data
        self.write_sel = self.cmd_sel
        self.write_tag = self.cmd_tag
        self.valid = self.cmd_valid
        self.ready = self.cmd_ready
        self.retry_valid = self.retry_strobe
        self.error_valid = self.error_strobe
        self.success_valid = self.success_strobe
        self.record_valid = self.success_strobe
        self.status_code = self.result
        self.timeout_status = self.missing_status
        self.status_missing = self.no_status

    def _payload_layout(self):
        layout = [
            ("addr", self.addr_width),
            ("data", self.data_width),
            ("sel", self.sel_width),
        ]
        if self.tag_width:
            layout.append(("tag", self.tag_width))
        layout.append(("sequence", self.sequence_width))
        return layout

    @property
    def payload_width(self):
        return sum(width for _, width in self._payload_layout())

    def elaborate(self, platform):
        m = Module()

        queue = SyncFIFO(width=self.payload_width, depth=self.capacity)
        m.submodules.queue = queue
        self.queue = queue

        m.d.comb += [
            self.busy.eq(queue.r_rdy),
            self.queue_level.eq(queue.level),
        ]

        m.d.sync += self.cycle_count.eq(self.cycle_count + 1)

        packed_request = Cat(
            self.cmd_addr,
            self.cmd_data,
            self.cmd_sel,
            *([self.cmd_tag] if self.cmd_tag is not None else []),
            self.request_sequence,
        )
        request_accept = self.cmd_valid & queue.w_rdy
        m.d.comb += [
            queue.w_en.eq(request_accept),
            queue.w_data.eq(packed_request),
            self.cmd_ready.eq(queue.w_rdy),
        ]
        with m.If(request_accept):
            m.d.sync += self.request_sequence.eq(self.request_sequence + 1)

        offset = 0
        head_addr = queue.r_data[offset:offset + self.addr_width]
        offset += self.addr_width
        head_data = queue.r_data[offset:offset + self.data_width]
        offset += self.data_width
        head_sel = queue.r_data[offset:offset + self.sel_width]
        offset += self.sel_width
        if self.tag_width:
            head_tag = queue.r_data[offset:offset + self.tag_width]
            offset += self.tag_width
        else:
            head_tag = None
        head_sequence = queue.r_data[offset:offset + self.sequence_width]

        state_run = 0
        state_retry_gap = 1
        state = self.state
        gap_count = Signal(range(self.retry_gap + 1), name="retry_gap_count")
        wait_count = self.wait_count
        timeout_event = self.timeout_event

        wb_ack = self.wb.ack
        wb_err = getattr(self.wb, "err", Const(0))
        wb_rty = getattr(self.wb, "rty", Const(0))
        wb_stall = getattr(self.wb, "stall", Const(0))

        bus_active = self.wb.cyc & self.wb.stb
        with m.If(state == state_run):
            m.d.comb += [
                self.wb.cyc.eq(queue.r_rdy),
                self.wb.stb.eq(queue.r_rdy),
                self.wb.we.eq(1),
                self.wb.adr.eq(head_addr),
                self.wb.dat_w.eq(head_data),
                self.wb.sel.eq(head_sel),
            ]
        with m.Else():
            m.d.comb += [
                self.wb.cyc.eq(0),
                self.wb.stb.eq(0),
            ]

        response_boundary = bus_active & ~wb_stall
        response_success = (
            response_boundary
            & wb_ack
            & ~wb_err
            & ~wb_rty
        )
        response_retry = (
            response_boundary
            & wb_rty
            & ~wb_ack
            & ~wb_err
        )
        response_error = (
            response_boundary
            & wb_err
            & ~wb_ack
            & ~wb_rty
        )
        response_multiple = (
            response_boundary
            & ((wb_ack + wb_err + wb_rty) > 1)
        )
        response_none = (
            bus_active
            & ~wb_ack
            & ~wb_err
            & ~wb_rty
        )

        m.d.comb += self.no_status.eq(response_none & (state == state_run))
        m.d.comb += self.status_valid.eq(
            self.success_strobe | self.retry_strobe | self.error_strobe
        )
        m.d.comb += queue.r_en.eq(response_success | response_error)

        if self.timeout_cycles:
            timeout_condition = (
                (state == state_run)
                & response_none
                & (wait_count == self.timeout_cycles - 1)
            )
            m.d.comb += timeout_event.eq(timeout_condition)
        else:
            m.d.comb += timeout_event.eq(0)

        m.d.sync += [
            self.success_strobe.eq(0),
            self.retry_strobe.eq(0),
            self.error_strobe.eq(0),
            self.missing_strobe.eq(0),
            self.protocol_error_strobe.eq(0),
        ]

        with m.If(self.clear_status):
            m.d.sync += [
                self.retry_status.eq(0),
                self.missing_status.eq(0),
                self.protocol_error.eq(0),
            ]

        with m.If(state == state_run):
            with m.If(response_success):
                m.d.sync += [
                    self.success_strobe.eq(1),
                    self.result.eq(WriteOutcome.SUCCESS),
                    self.result_sequence.eq(head_sequence),
                    self.record_time.eq(self.cycle_count),
                    self.record_addr.eq(head_addr),
                    self.record_data.eq(head_data),
                    self.record_sel.eq(head_sel),
                    self.record_sequence.eq(head_sequence),
                    self.success_count.eq(self.success_count + 1),
                    self.retry_status.eq(0),
                    self.missing_status.eq(0),
                    self.protocol_error.eq(0),
                    wait_count.eq(0),
                ]
                if self.cmd_tag is not None:
                    m.d.sync += self.record_tag.eq(head_tag)

            with m.Elif(response_retry):
                m.d.sync += [
                    self.retry_strobe.eq(1),
                    self.retry_status.eq(1),
                    self.result.eq(WriteOutcome.RETRY),
                    self.result_sequence.eq(head_sequence),
                    wait_count.eq(0),
                    gap_count.eq(0),
                    self.missing_status.eq(0),
                    self.protocol_error.eq(0),
                    state.eq(state_retry_gap),
                ]

            with m.Elif(response_error):
                m.d.sync += [
                    self.error_strobe.eq(1),
                    self.result.eq(WriteOutcome.ERROR),
                    self.result_sequence.eq(head_sequence),
                    self.retry_status.eq(0),
                    self.missing_status.eq(0),
                    self.protocol_error.eq(0),
                    wait_count.eq(0),
                ]

            with m.Elif(response_multiple):
                m.d.sync += [
                    self.protocol_error_strobe.eq(1),
                    self.protocol_error.eq(1),
                ]

            with m.Elif(timeout_event):
                m.d.sync += [
                    self.missing_strobe.eq(1),
                    self.missing_status.eq(1),
                    wait_count.eq(self.timeout_cycles),
                ]

            with m.Elif(response_none):
                if self.timeout_cycles:
                    with m.If(wait_count < self.timeout_cycles):
                        m.d.sync += wait_count.eq(wait_count + 1)

        with m.Else():
            m.d.sync += gap_count.eq(gap_count + 1)
            with m.If(gap_count >= self.retry_gap - 1):
                m.d.sync += [
                    gap_count.eq(0),
                    state.eq(state_run),
                ]

        return m


RetryWriteTracker = RetryWriteController
WriteRetryController = RetryWriteController
RetryController = RetryWriteController
RetryTracker = RetryWriteController
WriteRetryTracker = RetryWriteController
RetryManager = RetryWriteController
WriteRetryManager = RetryWriteController
RetryHandler = RetryWriteController
