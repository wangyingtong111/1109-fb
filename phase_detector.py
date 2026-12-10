"""Configurable phase detector for reference and feedback edges.

The module samples two one-bit lines in one synchronous clock domain.  A rising
edge on either line is an event.  Events are paired by their sample-cycle
difference using a binary counter and comparator; no delay line or state per
possible interval is instantiated.

Completed conclusions are packed as one record and stored in a small fixed
depth synchronous FIFO.  The FIFO is the only output retention element, so
stopping the consumer preserves each ``(phase, reason, gap, sequence)``
record as an indivisible entry.
"""

from enum import IntEnum

from amaranth import Cat, Elaboratable, Mux, Module, Signal, unsigned
from amaranth.lib.fifo import SyncFIFO
from amaranth.utils import ceil_log2


__all__ = [
    "Phase",
    "Reason",
    "PhaseDetector",
    "decode_phase_record",
]


class Phase(IntEnum):
    COINCIDENT = 0
    REFERENCE_FIRST = 1
    FEEDBACK_FIRST = 2
    REFERENCE_MISSING = 3
    FEEDBACK_MISSING = 4


class Reason(IntEnum):
    SAME_SAMPLE = 0
    WITHIN_WINDOW = 1
    AT_WINDOW_LIMIT = 2
    REFERENCE_TIMEOUT = 3
    FEEDBACK_TIMEOUT = 4


ACTION_NONE = 0
ACTION_COINCIDENT = 1
ACTION_REFERENCE_FIRST = 2
ACTION_FEEDBACK_FIRST = 3
ACTION_REFERENCE_TIMEOUT = 4
ACTION_FEEDBACK_TIMEOUT = 5


def decode_phase_record(word, *, gap_width, sequence_width=8, phase_width=3,
                        reason_width=3):
    """Decode a packed FIFO word into a plain Python dictionary."""
    position = 0
    phase_value = (word >> position) & ((1 << phase_width) - 1)
    position += phase_width
    reason_value = (word >> position) & ((1 << reason_width) - 1)
    position += reason_width
    gap_value = (word >> position) & ((1 << gap_width) - 1)
    position += gap_width
    sequence_value = (word >> position) & ((1 << sequence_width) - 1)
    return {
        "phase": Phase(phase_value),
        "reason": Reason(reason_value),
        "gap": gap_value,
        "sequence": sequence_value,
    }


class PhaseDetector(Elaboratable):
    """Measure and report ordering between two edge-bearing lines.

    Parameters
    ----------
    valid_interval:
        Maximum inclusive sample-cycle distance accepted as one transaction.
        A pair whose difference equals this value is accepted at the limit;
        an unmatched pending edge is reported at that same deadline.
    output_depth:
        Fixed depth of the notification FIFO.
    sequence_width:
        Width of the per-report sequence tag.  The tag is separate from the
        measured gap and keeps equal-interval transactions distinguishable.
    """

    def __init__(self, *, valid_interval=8, output_depth=8,
                 sequence_width=8):
        if not isinstance(valid_interval, int) or valid_interval < 0:
            raise ValueError("valid_interval must be a non-negative integer")
        if not isinstance(output_depth, int) or output_depth < 1:
            raise ValueError("output_depth must be a positive integer")
        if not isinstance(sequence_width, int) or sequence_width < 1:
            raise ValueError("sequence_width must be a positive integer")

        self.valid_interval = valid_interval
        self.output_depth = output_depth
        self.sequence_width = sequence_width
        self.phase_width = 3
        self.reason_width = 3
        self.gap_width = max(1, ceil_log2(valid_interval + 1))
        self.record_width = (
            self.phase_width + self.reason_width
            + self.gap_width + self.sequence_width
        )

        self.ref = Signal(name="ref")
        self.feedback = Signal(name="feedback")

        self.out_ready = Signal(name="out_ready")
        self.out_valid = Signal(name="out_valid")
        self.out_record = Signal(self.record_width, name="out_record")
        self.out_phase = Signal(unsigned(self.phase_width), name="out_phase")
        self.out_reason = Signal(unsigned(self.reason_width),
                                 name="out_reason")
        self.out_gap = Signal(unsigned(self.gap_width), name="out_gap")
        self.out_sequence = Signal(unsigned(self.sequence_width),
                                  name="out_sequence")
        self.out_level = Signal(range(output_depth + 1), name="out_level")
        self.output_full = Signal(name="output_full")
        self.overflow = Signal(name="overflow")

        self.output_fifo = SyncFIFO(width=self.record_width,
                                    depth=output_depth)

    def elaborate(self, platform):
        m = Module()
        fifo = m.submodules.output_fifo = self.output_fifo
        window = self.valid_interval
        gap_shape = unsigned(self.gap_width)

        ref_previous = Signal(name="ref_previous")
        feedback_previous = Signal(name="feedback_previous")

        ref_pending = Signal(name="ref_pending")
        feedback_pending = Signal(name="feedback_pending")
        ref_age = Signal(gap_shape, name="ref_age")
        feedback_age = Signal(gap_shape, name="feedback_age")
        sequence = Signal(unsigned(self.sequence_width), name="sequence")
        overflow_sticky = Signal(name="overflow_sticky")

        ref_event = self.ref & ~ref_previous
        feedback_event = self.feedback & ~feedback_previous

        same_sample = ref_event & feedback_event
        reference_first = (
            feedback_event & ref_pending & (ref_age <= window)
            & ~same_sample
        )
        feedback_first = (
            ref_event & feedback_pending & (feedback_age <= window)
            & ~same_sample
        )
        has_pair = same_sample | reference_first | feedback_first

        reference_timeout = (
            ref_pending & (ref_age >= window) & ~has_pair
        )
        feedback_timeout = (
            feedback_pending & (feedback_age >= window)
            & ~has_pair & ~reference_timeout
        )
        report_request = (
            has_pair | reference_timeout | feedback_timeout
        )
        push = report_request & fifo.w_rdy

        report_phase = Signal(unsigned(self.phase_width), name="report_phase")
        report_reason = Signal(unsigned(self.reason_width),
                               name="report_reason")
        report_gap = Signal(gap_shape, name="report_gap")
        report_kind = Signal(3, name="report_kind")
        m.d.comb += [
            report_kind.eq(ACTION_NONE),
            report_phase.eq(Phase.COINCIDENT),
            report_reason.eq(Reason.SAME_SAMPLE),
            report_gap.eq(0),
        ]
        with m.If(same_sample):
            m.d.comb += [
                report_kind.eq(ACTION_COINCIDENT),
                report_phase.eq(Phase.COINCIDENT),
                report_reason.eq(Reason.SAME_SAMPLE),
                report_gap.eq(0),
            ]
        with m.Elif(reference_first):
            m.d.comb += [
                report_kind.eq(ACTION_REFERENCE_FIRST),
                report_phase.eq(Phase.REFERENCE_FIRST),
                report_reason.eq(Mux(
                    ref_age == window,
                    Reason.AT_WINDOW_LIMIT,
                    Reason.WITHIN_WINDOW)),
                report_gap.eq(ref_age),
            ]
        with m.Elif(feedback_first):
            m.d.comb += [
                report_kind.eq(ACTION_FEEDBACK_FIRST),
                report_phase.eq(Phase.FEEDBACK_FIRST),
                report_reason.eq(Mux(
                    feedback_age == window,
                    Reason.AT_WINDOW_LIMIT,
                    Reason.WITHIN_WINDOW)),
                report_gap.eq(feedback_age),
            ]
        with m.Elif(reference_timeout):
            m.d.comb += [
                report_kind.eq(ACTION_REFERENCE_TIMEOUT),
                report_phase.eq(Phase.REFERENCE_MISSING),
                report_reason.eq(Reason.REFERENCE_TIMEOUT),
                report_gap.eq(window),
            ]
        with m.Elif(feedback_timeout):
            m.d.comb += [
                report_kind.eq(ACTION_FEEDBACK_TIMEOUT),
                report_phase.eq(Phase.FEEDBACK_MISSING),
                report_reason.eq(Reason.FEEDBACK_TIMEOUT),
                report_gap.eq(window),
            ]

        m.d.comb += [
            fifo.w_data.eq(Cat(report_phase, report_reason, report_gap,
                               sequence)),
            fifo.w_en.eq(push),
            fifo.r_en.eq(self.out_ready),
            self.out_valid.eq(fifo.r_rdy),
            self.out_record.eq(fifo.r_data),
            self.output_full.eq(~fifo.w_rdy),
            self.out_level.eq(fifo.level),
            self.overflow.eq(overflow_sticky),
        ]

        record_position = 0
        m.d.comb += [
            self.out_phase.eq(
                fifo.r_data[record_position:record_position
                            + self.phase_width]),
        ]
        record_position += self.phase_width
        m.d.comb += [
            self.out_reason.eq(
                fifo.r_data[record_position:record_position
                            + self.reason_width]),
        ]
        record_position += self.reason_width
        m.d.comb += [
            self.out_gap.eq(
                fifo.r_data[record_position:record_position
                            + self.gap_width]),
        ]
        record_position += self.gap_width
        m.d.comb += [
            self.out_sequence.eq(
                fifo.r_data[record_position:record_position
                            + self.sequence_width]),
        ]

        m.d.sync += [
            ref_previous.eq(self.ref),
            feedback_previous.eq(self.feedback),
            overflow_sticky.eq(
                overflow_sticky | (report_request & ~fifo.w_rdy)),
        ]

        with m.If(report_request):
            m.d.sync += sequence.eq(sequence + 1)

        reference_loaded = (
            ref_event
            & ~(report_request & (
                (report_kind == ACTION_COINCIDENT)
                | (report_kind == ACTION_FEEDBACK_FIRST)
            ))
        )
        reference_cleared = report_request & (
            (report_kind == ACTION_COINCIDENT)
            | (report_kind == ACTION_REFERENCE_FIRST)
            | (report_kind == ACTION_REFERENCE_TIMEOUT)
        )
        feedback_loaded = (
            feedback_event
            & ~(report_request & (
                (report_kind == ACTION_COINCIDENT)
                | (report_kind == ACTION_REFERENCE_FIRST)
            ))
        )
        feedback_cleared = report_request & (
            (report_kind == ACTION_COINCIDENT)
            | (report_kind == ACTION_FEEDBACK_FIRST)
            | (report_kind == ACTION_FEEDBACK_TIMEOUT)
        )

        with m.If(reference_loaded):
            m.d.sync += [
                ref_pending.eq(1),
                ref_age.eq(1),
            ]
        with m.Elif(reference_cleared):
            m.d.sync += ref_pending.eq(0)
        with m.Elif(ref_pending):
            m.d.sync += ref_age.eq(
                Mux(ref_age < window, ref_age + 1, ref_age))

        with m.If(feedback_loaded):
            m.d.sync += [
                feedback_pending.eq(1),
                feedback_age.eq(1),
            ]
        with m.Elif(feedback_cleared):
            m.d.sync += feedback_pending.eq(0)
        with m.Elif(feedback_pending):
            m.d.sync += feedback_age.eq(
                Mux(feedback_age < window, feedback_age + 1, feedback_age))

        return m


def acceptance_waveform_schedule():
    """Return the required acceptance stimulus as ``(ref_cycles, fb_cycles)``.

    The schedule contains a same-cycle pair, alternating adjacent pairs, a
    reference-only deadline expiry, and a normal pair immediately after it.
    """
    ref_cycles = {0, 2, 6, 8, 12}
    feedback_cycles = {0, 3, 5, 13}
    return ref_cycles, feedback_cycles
