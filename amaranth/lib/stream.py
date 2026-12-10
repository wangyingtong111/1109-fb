from ..hdl import *
from .._utils import final
from ..utils import ceil_log2
from . import wiring
from .wiring import In, Out


@final
class Signature(wiring.Signature):
    """Signature of a unidirectional data stream.

    .. note::

        "Minimal streams" as defined in `RFC 61`_ lack support for complex payloads, such as
        multiple lanes or packetization, as well as introspection of the payload. This limitation
        will be lifted in a later release.

        .. _RFC 61: https://amaranth-lang.org/rfcs/0061-minimal-streams.html

    Parameters
    ----------
    payload_shape : :class:`~.hdl.ShapeLike`
        Shape of the payload member.
    payload_init : :ref:`constant-castable <lang-constcasting>` object
        Initial value of the payload member.
    always_valid : :class:`bool`
        Whether the stream has a payload available each cycle.
    always_ready : :class:`bool`
        Whether the stream has its payload accepted whenever it is available (i.e. whether it lacks
        support for backpressure).

    Members
    -------
    payload : :py:`Out(payload_shape)`
        Payload.
    valid : :py:`Out(1)`
        Whether a payload is available. If the stream is :py:`always_valid`, :py:`Const(1)`.
    ready : :py:`In(1)`
        Whether a payload is accepted. If the stream is :py:`always_ready`, :py:`Const(1)`.
    """
    def __init__(self, payload_shape: ShapeLike, *, payload_init=None,
                 always_valid=False, always_ready=False):
        Shape.cast(payload_shape)
        self._payload_shape = payload_shape
        self._always_valid = bool(always_valid)
        self._always_ready = bool(always_ready)

        super().__init__({
            "payload": Out(payload_shape, init=payload_init),
            "valid": Out(1),
            "ready": In(1)
        })

    # payload_shape intentionally not introspectable (for now)

    @property
    def always_valid(self):
        return self._always_valid

    @property
    def always_ready(self):
        return self._always_ready

    def __eq__(self, other):
        return (type(other) is type(self) and
            other._payload_shape == self._payload_shape and
            other.always_valid == self.always_valid and
            other.always_ready == self.always_ready)

    def create(self, *, path=None, src_loc_at=0):
        return Interface(self, path=path, src_loc_at=1 + src_loc_at)

    def __repr__(self):
        always_valid_repr = "" if not self._always_valid else ", always_valid=True"
        always_ready_repr = "" if not self._always_ready else ", always_ready=True"
        return f"stream.Signature({self._payload_shape!r}{always_valid_repr}{always_ready_repr})"


@final
class Interface:
    """A unidirectional data stream.

    Attributes
    ----------
    signature : :class:`Signature`
        Signature of this data stream.
    """

    payload: Signal
    valid: 'Signal | Const'
    ready: 'Signal | Const'

    def __init__(self, signature: Signature, *, path=None, src_loc_at=0):
        if not isinstance(signature, Signature):
            raise TypeError(f"Signature of stream.Interface must be a stream.Signature, not "
                            f"{signature!r}")
        self._signature = signature
        self.__dict__.update(signature.members.create(path=path, src_loc_at=1 + src_loc_at))
        if signature.always_valid:
            self.valid = Const(1)
        if signature.always_ready:
            self.ready = Const(1)

    @property
    def signature(self):
        return self._signature

    @property
    def p(self):
        """Shortcut for :py:`self.payload`.

        This shortcut reduces repetition when manipulating the payload, for example:

        .. code::

            m.d.comb += [
                self.o_stream.p.result.eq(self.i_stream.p.first + self.i_stream.p.second),
                self.o_stream.valid.eq(self.i_stream.valid),
                self.i_stream.ready.eq(self.o_stream.ready),
            ]
        """
        return self.payload

    def __repr__(self):
        return (f"stream.Interface(payload={self.payload!r}, valid={self.valid!r}, "
                f"ready={self.ready!r})")


class Gearbox(wiring.Component):
    """Convert a stream between payload widths while preserving bit order.

    Bits are packed in transfer order, with bit zero of each input payload
    placed at the next unused bit position. The output payload is the same bit
    sequence viewed in fixed-width chunks. Transfers advance only on
    ``valid && ready`` handshakes; a zero payload is never treated as an empty
    transfer.

    The default signature is the ordinary minimal stream with the requested
    payload widths. With ``metadata=True``, separate sideband ports report a
    segment flush, the final output marker, and the number of valid bits in a
    partial tail. Keeping the metadata outside ``payload`` means changing the
    tail-count width does not move or reorder stream data bits.

    Parameters
    ----------
    input_width : int
        Width of each accepted input payload, in bits.
    output_width : int
        Width of each produced output payload, in bits.
    metadata : bool
        Whether to expose segment and partial-tail status ports.
    """

    def __init__(self, input_width, output_width, *, metadata=False):
        if (not isinstance(input_width, int) or isinstance(input_width, bool) or
                input_width <= 0):
            raise ValueError(
                f"input_width must be a positive integer, not {input_width!r}")
        if (not isinstance(output_width, int) or isinstance(output_width, bool) or
                output_width <= 0):
            raise ValueError(
                f"output_width must be a positive integer, not {output_width!r}")

        self._input_width = input_width
        self._output_width = output_width
        self._metadata = bool(metadata)

        members = {
            "sink": In(Signature(input_width)),
            "source": Out(Signature(output_width)),
        }
        if self._metadata:
            members.update({
                "flush": In(1),
                "received": Out(1),
                "last": Out(1),
                "tail_count": Out(ceil_log2(output_width + 1)),
                "done": Out(1),
                "empty": Out(1),
            })
        super().__init__(members)

    @property
    def input_width(self):
        return self._input_width

    @property
    def output_width(self):
        return self._output_width

    @property
    def has_metadata(self):
        return self._metadata

    def elaborate(self, platform):
        m = Module()

        input_width = self._input_width
        output_width = self._output_width
        queue_width = input_width + output_width - 1
        count_width = ceil_log2(queue_width + 1)
        tail_width = ceil_log2(output_width + 1)

        queue = Signal(queue_width, name="gearbox_queue")
        count = Signal(count_width, name="gearbox_count")

        out_accept = self.source.valid & self.source.ready
        full_output = count >= output_width
        out_take = Mux(full_output, output_width, count)
        count_after_output = count - Mux(out_accept, out_take, 0)
        can_accept_input = (queue_width - count_after_output) >= input_width
        in_accept = self.sink.valid & self.sink.ready

        shifted_queue = queue >> Mux(out_accept, out_take, 0)
        appended = Cat(self.sink.payload, Const(0, queue_width - input_width))
        append_offset = count_after_output.as_unsigned()
        appended = (appended << append_offset)[0:queue_width]
        next_queue = shifted_queue | Mux(in_accept, appended, Const(0, queue_width))
        next_count = count_after_output + Mux(in_accept, input_width, 0)

        if self._metadata:
            flush_pending = Signal(name="gearbox_flush_pending")
            flush_prev = Signal(name="gearbox_flush_prev")
            flush_rise = self.flush & ~flush_prev
            flush_effective = flush_pending | flush_rise
            partial_tail = flush_effective & (count > 0) & (count < output_width)
            source_valid = full_output | partial_tail
            last_output = source_valid & flush_effective & (count <= output_width)
            tail_valid = Mux(count < output_width, count[0:tail_width],
                              Const(output_width, tail_width))

            m.d.comb += [
                self.source.valid.eq(source_valid),
                self.source.payload.eq(queue[0:output_width]),
                self.sink.ready.eq(can_accept_input & ~flush_pending),
                self.last.eq(last_output),
                self.tail_count.eq(tail_valid),
            ]

            final_output = out_accept & last_output & ~in_accept
            empty_flush = flush_effective & (count == 0)
            segment_complete = (final_output | empty_flush) & ~in_accept

            m.d.sync += [
                queue.eq(next_queue),
                count.eq(next_count),
                flush_prev.eq(self.flush),
                self.done.eq(0),
                self.empty.eq(0),
            ]
            with m.If(segment_complete):
                m.d.sync += [
                    self.done.eq(self.received),
                    self.empty.eq(~self.received),
                    self.received.eq(0),
                    flush_pending.eq(0),
                ]
            with m.Else():
                with m.If(flush_rise):
                    m.d.sync += flush_pending.eq(1)
                with m.If(in_accept):
                    m.d.sync += self.received.eq(1)
        else:
            m.d.comb += [
                self.source.valid.eq(full_output),
                self.source.payload.eq(queue[0:output_width]),
                self.sink.ready.eq(can_accept_input),
            ]

            m.d.sync += [
                queue.eq(next_queue),
                count.eq(next_count),
            ]

        return m


class SegmentGearbox(Gearbox):
    """A :class:`Gearbox` with segment, tail-range, and empty-segment status."""

    def __init__(self, input_width, output_width):
        super().__init__(input_width, output_width, metadata=True)


StreamGearbox = Gearbox
StreamWidthAdapter = Gearbox
FragmentGearbox = SegmentGearbox
