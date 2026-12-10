from amaranth import Module, Signal, unsigned, signed, Cat, Elaboratable, Shape
from amaranth.lib import enum
from amaranth.lib.fifo import SyncFIFO


class PhaseReason(enum.Enum, shape=unsigned(3)):
    """Classification carried alongside every reported phase value.

    The three same-transaction cases get distinct, explicit codes; the two
    one-sided timeouts are kept distinct so missing feedback and a missing
    reference never collapse into one result.
    """

    #: Both edges arrived in the same cycle; phase is exactly zero.
    COINCIDENT = 0
    #: Reference arrived first and feedback completed the pair in the window.
    FORWARD = 1
    #: Feedback arrived first and reference completed the pair in the window.
    REVERSE = 2
    #: A reference edge was never answered within the valid interval.
    MISSING_FEEDBACK = 3
    #: A feedback edge was never matched by a reference within the valid interval.
    MISSING_REFERENCE = 4


class PhaseDetector(Elaboratable):
    """Observable phase detector for a reference/feedback edge pair.

    The two inputs are level signals; rising edges are detected internally.
    Every resolved event (a valid pair or a one-sided timeout) is pushed,
    together with its :class:`PhaseReason`, into a small fixed-depth FIFO.

    Parameters
    ----------
    max_phase : int
        Maximum absolute phase in clock cycles. An edge and its partner belong
        to the same transaction only while the pending edge is at most this many
        cycles old. A pending edge older than this times out instead of being
        paired with a much later edge.
    fifo_depth : int
        Number of report entries the output buffer can hold. Reports stay in the
        buffer until software reads them; reading is never required to keep the
        detector pairing new edges.

    Attributes
    ----------
    ref_in, fb_in : Signal(), in
        Reference and feedback level inputs (one bit each).
    max_phase : Signal(), in
        Runtime value of the valid interval, sampled as a configuration input.
    r_en : Signal(), in
        Report FIFO read strobe.
    r_data : Signal(report_width), out
        Packed report: ``phase`` in the low ``phase_width`` bits followed by a
        three-bit :class:`PhaseReason` in the next bits.
    r_rdy : Signal(), out
        Asserted when ``r_data`` holds an unread report.
    r_level : Signal(), out
        Number of unread reports currently buffered.
    overflow : Signal(), out
        Sticky flag set if a report could not be pushed because the buffer was
        full. Clear with ``overflow_clr``.
    overflow_clr : Signal(), in
        Clear strobe for ``overflow``.
    """

    def __init__(self, *, max_phase, fifo_depth=4):
        if not isinstance(max_phase, int) or max_phase < 1:
            raise ValueError(f"max_phase must be a positive integer, not {max_phase!r}")
        if not isinstance(fifo_depth, int) or fifo_depth < 1:
            raise ValueError(f"fifo_depth must be a positive integer, not {fifo_depth!r}")

        self._max_phase = max_phase
        self._fifo_depth = fifo_depth

        # Signed so the same field holds a forward (positive) and reverse
        # (negative) phase. The width grows with the requested interval only.
        self.phase_width = Shape.cast(range(-max_phase, max_phase + 1)).width
        self.reason_width = PhaseReason.as_shape().width
        self.report_width = self.phase_width + self.reason_width

        # Inputs stay one bit wide; the clock domain is the single sync domain.
        self.ref_in = Signal()
        self.fb_in = Signal()
        self.max_phase = Signal(unsigned(self.phase_width), init=max_phase)

        self.r_en = Signal()
        self.overflow_clr = Signal()

        self.r_data = Signal(self.report_width)
        self.r_rdy = Signal()
        self.r_level = Signal(range(fifo_depth + 1))
        self.overflow = Signal()

        # Internal observation points, handy on a waveform.
        self.ref_edge = Signal()
        self.fb_edge = Signal()
        self.phase_value = Signal(signed(self.phase_width))
        self.phase_reason = Signal(PhaseReason)
        self.push = Signal()
        self.debug_pending = Signal()
        self.debug_pending_ref = Signal()
        self.debug_pending_age = Signal(unsigned(self.phase_width))

    def elaborate(self, platform):
        m = Module()

        prev_ref = Signal()
        prev_fb = Signal()
        m.d.sync += [
            prev_ref.eq(self.ref_in),
            prev_fb.eq(self.fb_in),
        ]
        m.d.comb += [
            self.ref_edge.eq(self.ref_in & ~prev_ref),
            self.fb_edge.eq(self.fb_in & ~prev_fb),
        ]

        # At most one edge is ever held pending. There is no storage indexed by
        # possible interval: only the pending edge, its side, its age and the
        # configuration limit are retained.
        pending = Signal()
        pending_ref = Signal()
        pending_age = Signal(unsigned(self.phase_width))
        m.d.comb += [
            self.debug_pending.eq(pending),
            self.debug_pending_ref.eq(pending_ref),
            self.debug_pending_age.eq(pending_age),
        ]

        # ``pending_age`` counts sampling periods since the captured edge: it is
        # zero on the capture cycle and one on the next cycle. A pending edge
        # leaves the valid window once that count exceeds the configured limit,
        # so an edge arriving exactly at the limit is still accepted. The limit
        # is a plain comparison against this count, not a blanking timer.
        timed_out = pending & (pending_age > self.max_phase)

        valid_forward = (
            pending & pending_ref & self.fb_edge & ~timed_out
        )
        valid_reverse = (
            pending & ~pending_ref & self.ref_edge & ~timed_out
        )
        coincident = self.ref_edge & self.fb_edge & ~pending

        def capture_new_edge():
            # A freshly captured edge starts at age zero and grows on each
            # later sampling cycle it remains pending.
            with m.If(self.ref_edge):
                m.d.sync += [
                    pending.eq(1),
                    pending_ref.eq(1),
                    pending_age.eq(0),
                ]
            with m.Elif(self.fb_edge):
                m.d.sync += [
                    pending.eq(1),
                    pending_ref.eq(0),
                    pending_age.eq(0),
                ]
            with m.Else():
                m.d.sync += [
                    pending.eq(0),
                    pending_age.eq(0),
                ]

        # Single decision tree for the pending slot. Keeping every register in
        # one if/elif chain guarantees each state element is driven on a given
        # path exactly once; split blocks would otherwise let the slot update
        # overwrite the age increment.
        with m.If(valid_forward):
            m.d.comb += [
                self.push.eq(1),
                self.phase_reason.eq(PhaseReason.FORWARD),
                # The completing edge is one sampling period beyond the last
                # age update, so the observed phase is age plus one.
                self.phase_value.eq(pending_age + 1),
            ]
            capture_new_edge()
        with m.Elif(valid_reverse):
            m.d.comb += [
                self.push.eq(1),
                self.phase_reason.eq(PhaseReason.REVERSE),
                self.phase_value.eq(-(pending_age + 1)),
            ]
            capture_new_edge()
        with m.Elif(coincident):
            m.d.comb += [
                self.push.eq(1),
                self.phase_reason.eq(PhaseReason.COINCIDENT),
                self.phase_value.eq(0),
            ]
            m.d.sync += [
                pending.eq(0),
            ]
        with m.Elif(timed_out):
            # The stale edge is reported and the slot released immediately, so
            # an edge arriving this same cycle starts a fresh transaction
            # rather than being attached to the old one.
            with m.If(pending_ref):
                m.d.comb += [
                    self.push.eq(1),
                    self.phase_reason.eq(PhaseReason.MISSING_FEEDBACK),
                    self.phase_value.eq(pending_age),
                ]
            with m.Else():
                m.d.comb += [
                    self.push.eq(1),
                    self.phase_reason.eq(PhaseReason.MISSING_REFERENCE),
                    self.phase_value.eq(-pending_age),
                ]
            capture_new_edge()
        with m.Elif(pending):
            # No completing edge and no timeout: grow older by one period.
            m.d.sync += [
                pending_age.eq(pending_age + 1),
            ]
        with m.Else():
            # Slot was already empty this cycle.
            capture_new_edge()

        # Fixed small buffer built from a memory: every report is registered in
        # the FIFO storage, never held on a combinational latch.
        fifo = m.submodules.fifo = SyncFIFO(
            width=self.report_width, depth=self._fifo_depth
        )
        report = Cat(self.phase_value, self.phase_reason)

        m.d.comb += [
            fifo.w_data.eq(report),
            fifo.w_en.eq(self.push),
            fifo.r_en.eq(self.r_en),
            self.r_data.eq(fifo.r_data),
            self.r_rdy.eq(fifo.r_rdy),
            self.r_level.eq(fifo.r_level),
        ]

        with m.If(self.push & ~fifo.w_rdy):
            m.d.sync += self.overflow.eq(1)
        with m.Elif(self.overflow_clr):
            m.d.sync += self.overflow.eq(0)

        return m
