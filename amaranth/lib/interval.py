"""Per-interval minimum, maximum and sample-count statistics."""

import operator

from .. import *
from .._utils import final
from . import data, stream, wiring
from .fifo import SyncFIFOBuffered
from .wiring import In, Out


__all__ = ["report_layout", "Collector"]


def report_layout(value_shape, count_width):
    """Shape of the :attr:`Collector.report` payload.

    The returned :class:`~.lib.data.StructLayout` describes the statistics gathered for a single
    interval:

    .. py:attribute:: minimum

        :py:`value_shape`. Smallest value accepted during the interval. Only meaningful when
        :py:`empty` is deasserted.

    .. py:attribute:: maximum

        :py:`value_shape`. Largest value accepted during the interval. Only meaningful when
        :py:`empty` is deasserted.

    .. py:attribute:: count

        :py:`unsigned(count_width)`. Number of samples accepted during the interval, saturated
        at :py:`2 ** count_width - 1`.

    .. py:attribute:: empty

        :py:`unsigned(1)`. Asserted if the interval contained no accepted sample. Distinguishes
        an empty interval from an interval whose samples all had the same value (for which
        :py:`minimum` and :py:`maximum` are equal but :py:`empty` is deasserted).

    .. py:attribute:: overflow

        :py:`unsigned(1)`. Asserted if more than :py:`2 ** count_width - 1` samples were
        accepted. When asserted, :py:`count` is saturated while :py:`minimum` and :py:`maximum`
        still reflect every accepted sample.

    Parameters
    ----------
    value_shape : :class:`~.hdl.ShapeLike`
        Shape of the sampled values.
    count_width : :class:`int`
        Width of the :py:`count` field, in bits.

    Returns
    -------
    :class:`~.lib.data.StructLayout`
    """
    value_shape = Shape.cast(value_shape)
    count_width = operator.index(count_width)
    if count_width <= 0:
        raise ValueError(f"Count width must be a positive integer, not {count_width!r}")
    return data.StructLayout({
        "minimum":  value_shape,
        "maximum":  value_shape,
        "count":    unsigned(count_width),
        "empty":    unsigned(1),
        "overflow": unsigned(1),
    })


@final
class Collector(wiring.Component):
    """Collects minimum, maximum and sample-count statistics over delimited intervals.

    Samples arrive on :attr:`input`, one per clock cycle while backpressure allows. A pulse on
    :attr:`last` marks the final sample of an interval: the sample presented in the same cycle is
    included in that interval, and a report is produced. The very next accepted sample (which may
    arrive in the following cycle) starts the next interval. Intervals that contain no samples
    are reported as well, with :py:`empty` asserted; two consecutive intervals may therefore both
    be empty.

    Reports are buffered in a :class:`~.lib.fifo.SyncFIFOBuffered` of depth :py:`depth` and
    streamed out on :attr:`report`, one report per interval, in order. While the report queue is
    full, :attr:`input` is back-pressured so that no sample is lost; the design stores no
    per-interval sample history, only the running extrema, count and a handful of flags.

    The first accepted sample of an interval seeds both extrema (rather than comparing against a
    fixed threshold such as zero), so an interval whose first value is non-zero reports that value
    as its minimum. If more than :py:`2 ** count_width - 1` samples are accepted, :py:`count`
    saturates and :py:`overflow` is asserted, but :py:`minimum` and :py:`maximum` keep tracking
    every accepted value.

    Parameters
    ----------
    value_shape : :class:`~.hdl.ShapeLike`
        Shape of the sampled values. Signed shapes are compared as signed numbers.
    count_width : :class:`int`
        Width, in bits, of the report's :py:`count` field. The largest reportable, non-overflowed
        count is :py:`2 ** count_width - 1` (e.g. 255 for 8 bits, 65535 for 16 bits).
    depth : :class:`int`
        Number of completed-interval reports that may be held waiting for the reader before
        back-pressure is applied to :attr:`input`. Must be a positive integer.

    Attributes
    ----------
    input : :class:`~.lib.stream.Interface`
        Input stream. Its payload is the sampled value.
    last : :py:`In(1)`
        Interval delimiter. When asserted together with an accepted input handshake, the current
        sample closes its interval. May be asserted without an accepted sample, in which case an
        empty interval is reported (or an interval holding only previously accepted samples is
        closed).
    report : :class:`~.lib.stream.Interface`
        Output stream whose payload is a view of :func:`report_layout`.
    level : :py:`Out(range(depth + 1))`
        Number of completed reports currently buffered and waiting to be read.
    """

    def __init__(self, value_shape, count_width, *, depth=2):
        value_shape = Shape.cast(value_shape)
        count_width = operator.index(count_width)
        depth = operator.index(depth)
        if count_width <= 0:
            raise ValueError(f"Count width must be a positive integer, not {count_width!r}")
        if depth <= 0:
            raise ValueError(f"Depth must be a positive integer, not {depth!r}")

        self._value_shape = value_shape
        self._count_width = count_width
        self._depth = depth
        self._max_count = 2 ** count_width - 1
        self._layout = report_layout(value_shape, count_width)

        super().__init__({
            "input":  In(stream.Signature(value_shape)),
            "last":   In(1),
            "report": Out(stream.Signature(self._layout)),
            "level":  Out(range(depth + 1)),
        })

    @property
    def value_shape(self):
        """Shape of the sampled values."""
        return self._value_shape

    @property
    def count_width(self):
        """Width, in bits, of the report's count field."""
        return self._count_width

    @property
    def depth(self):
        """Maximum number of buffered reports."""
        return self._depth

    @property
    def max_count(self):
        """Largest count representable without overflow, :py:`2 ** count_width - 1`."""
        return self._max_count

    def elaborate(self, platform):
        m = Module()

        # Output report queue. A buffered FIFO is used because its output holding register makes
        # the closing edge race-free: on the closing cycle the live state is combinationally
        # presented to ``w_data`` and captured into a register on the same edge that restarts
        # accumulation. The queue is the only multi-entry storage; nothing keeps the full sample
        # history of an interval.
        m.submodules.report_fifo = report_fifo = SyncFIFOBuffered(
            width=Shape.cast(self._layout).width, depth=self._depth)

        # Running state of the interval currently being accumulated.
        minimum  = Signal(self._value_shape, reset_less=True)
        maximum  = Signal(self._value_shape, reset_less=True)
        count    = Signal(unsigned(self._count_width), reset_less=True)
        nonempty = Signal(reset_less=True)
        overflow = Signal(reset_less=True)

        # An interval closes on every ``last`` pulse, whether or not a sample is handshaken in
        # the same cycle: ``last`` without a valid sample closes an interval that then reports
        # as empty. The closing report needs queue space, so a closing cycle is gated on
        # ``report_fifo.w_rdy``; a non-closing sample never needs queue space and is always ready.
        can_close = report_fifo.w_rdy
        accept = self.input.valid & self.input.ready
        close = self.last & can_close
        m.d.comb += self.input.ready.eq(Mux(self.last, can_close, 1))

        # Next-state values after absorbing a sample in the current cycle. Computing these
        # explicitly keeps the closing-edge update in a single driver per register, so the sample
        # presented together with ``last`` is always folded into the interval before it restarts.
        sample_min = Signal(self._value_shape)
        sample_max = Signal(self._value_shape)
        sample_count = Signal(unsigned(self._count_width))
        sample_nonempty = Signal()
        sample_overflow = Signal()

        m.d.comb += [
            sample_nonempty.eq(1),
            sample_min.eq(Mux(nonempty & (minimum < self.input.payload),
                              minimum, self.input.payload)),
            sample_max.eq(Mux(nonempty & (self.input.payload < maximum),
                              maximum, self.input.payload)),
            sample_overflow.eq(overflow | (count == self._max_count)),
            sample_count.eq(Mux(count == self._max_count, count, count + 1)),
        ]

        next_min = Mux(accept, sample_min, minimum)
        next_max = Mux(accept, sample_max, maximum)
        next_count = Mux(accept, sample_count, count)
        next_nonempty = Mux(accept, sample_nonempty, nonempty)
        next_overflow = Mux(accept, sample_overflow, overflow)

        report_value = Signal(self._layout)
        m.d.comb += [
            report_value.minimum.eq(next_min),
            report_value.maximum.eq(next_max),
            report_value.count.eq(next_count),
            report_value.empty.eq(~next_nonempty),
            report_value.overflow.eq(next_overflow),
            report_fifo.w_data.eq(report_value.as_value()),
            report_fifo.r_en.eq(self.report.ready),
            self.report.valid.eq(report_fifo.r_rdy),
            self.report.payload.as_value().eq(report_fifo.r_data),
            self.level.eq(report_fifo.level),
        ]

        # Single driver per register: either restart the interval on a closing edge, or hold the
        # value updated with the current sample.
        with m.If(close):
            # Enqueue the report. The buffered FIFO captures ``w_data`` -- the interval state
            # including any sample accepted in this same cycle -- on this edge, which also
            # restarts accumulation below. The extrema are cleared to a determinate zero so an
            # empty interval never leaks the previous interval's values; they are re-seeded from
            # the next interval's first sample regardless.
            m.d.comb += report_fifo.w_en.eq(1)
            m.d.sync += [
                minimum.eq(0),
                maximum.eq(0),
                nonempty.eq(0),
                overflow.eq(0),
                count.eq(0),
            ]
        with m.Else():
            m.d.sync += [
                minimum.eq(next_min),
                maximum.eq(next_max),
                count.eq(next_count),
                nonempty.eq(next_nonempty),
                overflow.eq(next_overflow),
            ]

        return m
