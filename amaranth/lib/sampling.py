"""Sampling terminal queue for two message variants of different widths.

This module implements :class:`SamplingTerminal`, a synchronous first-in first-out queue
purpose-built for a sampling terminal that is handed messages of two fixed layouts
alternating on the same physical stream:

* an *eight-bit* ("narrow", :data:`FrameKind.NARROW`) message whose annotation bit is only
  declared for compatibility and has no physical width -- reading it back must yield zero,
  and it must not occupy any storage;
* a *nine-bit* ("wide", :data:`FrameKind.WIDE`) message that carries one physically existing
  annotation bit, whose value may itself be zero.

A plain FIFO cannot tell these cases apart: both messages can be read back with the same
payload and an annotation value of zero.  :class:`SamplingTerminal` therefore keeps, for
every accepted message, three pieces of information with a single owner:

1. the business payload (``main``, five bits, at the same field position in both variants);
2. the variant of the message (``kind``);
3. the annotation validity state (``note_status``), one of :class:`NoteStatus`.

The three annotation states that read as zero are independently observable even when every
wire value is zero:

* :data:`NoteStatus.PRESENT_ZERO` -- a physical annotation bit exists and its value is zero;
* :data:`NoteStatus.DECLARED_EMPTY` -- the variant declares the annotation, but it has zero
  physical width, so it carries no storage and always reads as zero;
* :data:`NoteStatus.ABSENT` -- a variant that never declares an annotation at all.

The queue is a ring buffer of ``depth`` slots feeding a head register.  A message may be
accepted every cycle while space remains, and a message may be delivered every cycle while
the output side keeps accepting; a push into an empty queue reaches the output after at most
one cycle of latency.  When the output stalls, up to ``depth`` further messages may occupy
the ring beyond the one held at the output.  With the minimum ``depth=2`` this matches the
requirement of at most two in-flight messages beyond the stalled message.  Zero-width
annotations are not stored, so repeatedly switching variants never increases the physical
queue capacity.
"""

from ..hdl import *
from .._utils import final
from . import data, wiring
from .wiring import In, Out


__all__ = ["FrameKind", "NoteStatus", "SamplingTerminal",
           "NARROW_FRAME_LAYOUT", "WIDE_FRAME_LAYOUT",
           "INPUT_FRAME_LAYOUT", "READOUT_LAYOUT"]


@final
class FrameKind:
    """Variants of messages accepted by a sampling terminal.

    Attributes
    ----------
    NARROW : :class:`int`
        Eight-bit message.  Its annotation member is declared but has no physical width
        (zero bits) and no storage is allocated for it.
    WIDE : :class:`int`
        Nine-bit message.  Its annotation member is one physically existing bit whose value
        may be zero.
    """
    NARROW = 0
    WIDE   = 1


@final
class NoteStatus:
    """Annotation validity state of a queued message.

    These states make the ways an annotation can read as zero independently observable: the
    value on the wire alone does not distinguish them.

    Attributes
    ----------
    ABSENT : :class:`int`
        The variant never declares an annotation member.
    DECLARED_EMPTY : :class:`int`
        The variant declares the annotation member, but it has zero physical width; it reads
        as zero and occupies no storage.
    PRESENT_ZERO : :class:`int`
        A physically existing annotation bit is present with the value zero.
    PRESENT_ONE : :class:`int`
        A physically existing annotation bit is present with the value one.
    """
    ABSENT         = 0
    DECLARED_EMPTY = 1
    PRESENT_ZERO   = 2
    PRESENT_ONE    = 3


def _frame_layout(note_width):
    return data.StructLayout({
        "main": unsigned(5),
        "note": unsigned(note_width),
    })


#: Layout of the payload of an eight-bit message.  ``note`` is declared with zero width, so
#: the layout has a five-bit size and no storage is allocated for the annotation.
NARROW_FRAME_LAYOUT = _frame_layout(0)

#: Layout of the payload of a nine-bit message.  ``note`` is one physically existing bit.
WIDE_FRAME_LAYOUT = _frame_layout(1)

#: Physical width of the input frame signal: the five shared payload bits plus the one
#: annotation bit that exists only on the wide variant.  The narrow view leaves the top bit
#: unaddressed, and its zero-width ``note`` member never touches it.
INPUT_FRAME_LAYOUT = WIDE_FRAME_LAYOUT

#: Layout of each entry handed back to the reader.
READOUT_LAYOUT = data.StructLayout({
    "main": unsigned(5),
    "note": unsigned(1),
    "kind": unsigned(1),
    "note_status": unsigned(2),
})


def _incr(signal, modulo):
    if modulo == 2 ** len(signal):
        return signal + 1
    return Mux(signal == modulo - 1, 0, signal + 1)


class SamplingTerminal(wiring.Component):
    """Queue that preserves per-message variant and annotation validity state.

    Parameters
    ----------
    depth : :class:`int`, >= 2
        Number of messages the ring buffer can hold.  The total number of messages that may
        be accepted after the output side stops accepting is ``depth + 1``: the ``depth``
        ring slots plus the head register presented at the output.  With the minimum
        ``depth=2`` this matches the requirement of at most two in-flight messages beyond the
        message stalled at the output side.

    Attributes
    ----------
    i_frame : :py:`In(INPUT_FRAME_LAYOUT)`
        Raw frame payload presented by the sampling terminal.  The signal is as wide as the
        nine-bit message; the narrow message's ``main`` occupies the same low five bits and
        its zero-width ``note`` member never addresses the top bit.  A narrow view through
        :data:`NARROW_FRAME_LAYOUT` therefore keeps its original field positions while the
        reader pauses.
    i_kind : :py:`In(1)`
        Variant of ``i_frame``, one of :class:`FrameKind`.
    i_note_present : :py:`In(1)`
        Whether the offered message declares an annotation member.  For wide messages this
        tracks the physical annotation bit's existence (normally asserted); for narrow
        messages it distinguishes a declared but zero-width annotation from a variant that
        never declares the member.  The three zero-reading outcomes -- :data:`NoteStatus.ABSENT`,
        :data:`NoteStatus.DECLARED_EMPTY` and :data:`NoteStatus.PRESENT_ZERO` -- are recorded
        independently of the value on the wire.
    i_valid : :py:`In(1)`
        Whether a message is being offered on the input.
    o_ready : :py:`In(1)`
        Whether the reader accepts the message presented on the output this cycle.
    o_readout : :py:`Out(READOUT_LAYOUT)`
        Message at the head of the queue.  Its members share a single owner with the entry
        that was accepted: ``main`` (business payload), ``kind`` (variant), ``note``
        (annotation value, always zero when the annotation has no physical width) and
        ``note_status`` (one of :class:`NoteStatus`).
    o_valid : :py:`Out(1)`
        Whether ``o_readout`` holds a message.
    i_ready : :py:`Out(1)`
        Whether the input can accept a message this cycle.
    level : :py:`Out(range(depth + 2))`
        Number of messages currently owned by the terminal, including the one at the output.
    """

    def __init__(self, depth=2, *, narrow_declares_note=True):
        if not isinstance(depth, int) or depth < 2:
            raise TypeError("Sampling terminal depth must be an integer >= 2, not {!r}"
                            .format(depth))
        self._depth = depth
        # Whether the narrow variant declares its (zero-width) annotation member.  The
        # sampling terminal normally receives both messages on layouts that mention the
        # annotation, in which case a narrow message is DECLARED_EMPTY.  A variant that never
        # declares the member at all is represented on the input by i_note_present=0 and
        # classified ABSENT, independently of the zero readback value.
        self._narrow_declares_note = bool(narrow_declares_note)
        super().__init__({
            "i_frame":        In(INPUT_FRAME_LAYOUT),
            "i_kind":         In(1),
            "i_note_present": In(1),
            "i_valid":        In(1),
            "o_ready":        In(1),
            "o_readout":      Out(READOUT_LAYOUT),
            "o_valid":        Out(1),
            "i_ready":        Out(1),
            "level":          Out(range(depth + 2)),
        })

    @property
    def depth(self):
        return self._depth

    @property
    def narrow_declares_note(self):
        return self._narrow_declares_note

    def elaborate(self, platform):
        m = Module()
        depth = self._depth

        # Ring buffer storage.  Each slot stores the five-bit payload, the variant tag and the
        # two-bit annotation status.  The annotation itself needs no separate storage: its
        # physical value, if any, is fully determined by the status (PRESENT_ONE vs. every
        # other state reading as zero), and the zero-width annotation of a narrow message
        # never contributes a bit.
        slot_main   = [Signal(5, reset_less=True, name=f"slot_{i}_main")
                       for i in range(depth)]
        slot_kind   = [Signal(1, reset_less=True, name=f"slot_{i}_kind")
                       for i in range(depth)]
        slot_status = [Signal(2, reset_less=True, name=f"slot_{i}_status")
                       for i in range(depth)]
        # Arrays allow the producer and consumer indices to select slots dynamically.
        main_array   = Array(slot_main)
        kind_array   = Array(slot_kind)
        status_array = Array(slot_status)

        # Producer and consumer indices into the ring, and the number of occupied ring slots.
        produce = Signal(range(depth))
        consume = Signal(range(depth))
        level   = Signal(range(depth + 1))

        # Head register: the message presented at the output.  One register beyond the ring,
        # so a stalled output still leaves all `depth` ring slots available.
        head_main   = Signal(5, reset_less=True)
        head_kind   = Signal(1, reset_less=True)
        head_status = Signal(2, reset_less=True)
        head_valid  = Signal(1)

        do_push = self.i_valid & self.i_ready
        do_pop  = self.o_valid & self.o_ready

        m.d.comb += [
            self.i_ready.eq(level != depth),
            self.level.eq(level + head_valid),
        ]

        # Input-side view of the offered frame.  Both layouts place `main` at bit zero; the
        # wide layout additionally exposes the physical annotation bit, while the narrow
        # layout's zero-width `note` member addresses no bit at all.
        wide_view = data.View(WIDE_FRAME_LAYOUT, self.i_frame.as_value())

        # Status derived at admission time from the variant, the existence of the annotation
        # and the physical annotation bit.  A zero-width annotation reads as zero by
        # construction and is classified DECLARED_EMPTY, never confused with a real zero bit;
        # a variant that does not declare the member at all is classified ABSENT.
        incoming_status = Signal(2)
        narrow_status = (NoteStatus.DECLARED_EMPTY if self._narrow_declares_note
                         else NoteStatus.ABSENT)
        with m.If(self.i_kind == FrameKind.NARROW):
            m.d.comb += incoming_status.eq(
                Mux(self.i_note_present, narrow_status, NoteStatus.ABSENT))
        with m.Else():
            m.d.comb += incoming_status.eq(
                Mux(self.i_note_present,
                    Mux(wide_view.note, NoteStatus.PRESENT_ONE, NoteStatus.PRESENT_ZERO),
                    NoteStatus.ABSENT))

        # The head register is advanced whenever it is empty or being popped.  A push while
        # the ring is empty and the head is being (re)filled bypasses the ring and lands in
        # the head register directly; such a bypass must not also occupy a ring slot.
        do_advance = do_pop | ~head_valid
        do_load    = do_advance & ((level != 0) | do_push)
        bypass     = do_push & (level == 0) & do_advance
        ring_write = do_push & ~bypass
        from_ring  = do_load & (level != 0)

        # Ring writes: a pushed message lands in the producer slot.  Writes happen even on a
        # simultaneous pop: the indices move together, so the ring content stays consistent
        # and the head register is refilled from the consumer slot below.
        with m.If(ring_write):
            m.d.sync += [
                main_array[produce].eq(self.i_frame.main),
                kind_array[produce].eq(self.i_kind),
                status_array[produce].eq(incoming_status),
                produce.eq(_incr(produce, depth)),
            ]

        # Refill source: the consumer slot of the ring, or the incoming message on a bypass,
        # letting a push and a pop pass through the terminal in one cycle.
        refill_main   = Signal(5)
        refill_kind   = Signal(1)
        refill_status = Signal(2)
        m.d.comb += [
            refill_main.eq(main_array[consume]),
            refill_kind.eq(kind_array[consume]),
            refill_status.eq(status_array[consume]),
        ]
        with m.If(level == 0):
            m.d.comb += [
                refill_main.eq(self.i_frame.main),
                refill_kind.eq(self.i_kind),
                refill_status.eq(incoming_status),
            ]

        with m.If(do_load):
            m.d.sync += [
                head_valid.eq(1),
                head_main.eq(refill_main),
                head_kind.eq(refill_kind),
                head_status.eq(refill_status),
            ]
        with m.Elif(do_pop):
            m.d.sync += head_valid.eq(0)

        with m.If(from_ring):
            m.d.sync += consume.eq(_incr(consume, depth))

        # Ring occupancy: a ring write adds one, taking the head refill from the ring removes
        # one.  Both in the same cycle leave the occupancy unchanged.
        with m.If(ring_write & ~from_ring):
            m.d.sync += level.eq(level + 1)
        with m.If(from_ring & ~ring_write):
            m.d.sync += level.eq(level - 1)

        # Output presentation.  The annotation value exists only for wide messages; for every
        # other state it reads as zero, matching both the zero-width declaration and the
        # absence of any annotation.
        m.d.comb += [
            self.o_valid.eq(head_valid),
            self.o_readout.main.eq(head_main),
            self.o_readout.kind.eq(head_kind),
            self.o_readout.note_status.eq(head_status),
            self.o_readout.note.eq(head_status == NoteStatus.PRESENT_ONE),
        ]

        return m
