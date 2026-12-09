from migen.fhdl.structure import *
from migen.fhdl.module import Module


__all__ = [
    "QuadraturePhaseTracker",
    "QuadratureDecoder",
    "QuadratureEncoder",
    "TRANS_NONE",
    "TRANS_INIT",
    "TRANS_REPEAT",
    "TRANS_FORWARD",
    "TRANS_REVERSE",
    "TRANS_AMBIGUOUS",
    "PHASE_PAIR_NONE",
    "PHASE_PAIR_OPPOSITE_02",
    "PHASE_PAIR_OPPOSITE_13",
]

TRANS_NONE = 0
TRANS_INIT = 1
TRANS_REPEAT = 2
TRANS_FORWARD = 3
TRANS_REVERSE = 4
TRANS_AMBIGUOUS = 5

PHASE_PAIR_NONE = 0
PHASE_PAIR_OPPOSITE_02 = 1
PHASE_PAIR_OPPOSITE_13 = 2


class QuadraturePhaseTracker(Module):
    """Cycle-accurate tracker for a four-phase quadrature measurement axis.

    The canonical phase index follows ``0 -> 1 -> 2 -> 3 -> 0`` in the forward
    direction and the reverse order for backward motion. Adjacent phases are
    one observed legal step; equal phases are repeats and do not move the
    position. Opposite phases differ by two cyclic steps and therefore skip
    one intermediate phase; their direction is not observable from the phase
    pair alone. Such an event widens the credible interval, clears
    `known_o`, and sets the matching sticky pair flag and count.

    When `sample_enable_i` is low, all registered state is held. A pulse on
    `reference_valid_i` samples `reference_position_i` in the same clock beat
    and makes it the exact position, collapsing the interval. Ambiguity history
    is retained after reference correction.

    `transition_o` uses ``TRANS_INIT`` after the first sampled phase,
    ``TRANS_REPEAT`` for equal phases, ``TRANS_FORWARD`` and
    ``TRANS_REVERSE`` for adjacent steps, and ``TRANS_AMBIGUOUS`` for opposite
    phase jumps. `direction_o` is ``1``, ``-1``, or ``0``; `direction_known_o`
    is low for an unresolved opposite-phase jump.
    """

    def __init__(self, position_width=16, count_width=8, initial_position=0):
        self.phase_i = Signal(2)
        self.sample_enable_i = Signal(reset=1)
        self.reference_position_i = Signal(
            (position_width, True), reset=initial_position)
        self.reference_valid_i = Signal()

        self.position_o = Signal(
            (position_width, True), reset=initial_position)
        self.position_min_o = Signal(
            (position_width, True), reset=initial_position)
        self.position_max_o = Signal(
            (position_width, True), reset=initial_position)
        self.known_o = Signal(reset=1)
        self.direction_o = Signal((2, True))
        self.direction_known_o = Signal()
        self.transition_o = Signal(3, reset=TRANS_NONE)
        self.ambiguous_pair_o = Signal(2, reset=PHASE_PAIR_NONE)
        self.ambiguous_02_seen_o = Signal()
        self.ambiguous_13_seen_o = Signal()
        self.ambiguous_count_o = Signal(count_width)
        self.reference_event_o = Signal()

        self.phase_previous_r = Signal(2)
        self.phase_seen_r = Signal()

        transition_kind = Signal(3)
        pair_02 = Signal()
        pair_13 = Signal()
        opposite_pair = Cat(pair_02, pair_13)
        ambiguity_count_max = (1 << count_width) - 1

        self.comb += [
            Case(Cat(self.phase_i, self.phase_previous_r), {
                0b0000: transition_kind.eq(TRANS_REPEAT),
                0b0101: transition_kind.eq(TRANS_REPEAT),
                0b1010: transition_kind.eq(TRANS_REPEAT),
                0b1111: transition_kind.eq(TRANS_REPEAT),

                0b0001: transition_kind.eq(TRANS_FORWARD),
                0b0110: transition_kind.eq(TRANS_FORWARD),
                0b1011: transition_kind.eq(TRANS_FORWARD),
                0b1100: transition_kind.eq(TRANS_FORWARD),

                0b0011: transition_kind.eq(TRANS_REVERSE),
                0b0100: transition_kind.eq(TRANS_REVERSE),
                0b1001: transition_kind.eq(TRANS_REVERSE),
                0b1110: transition_kind.eq(TRANS_REVERSE),

                0b0010: transition_kind.eq(TRANS_AMBIGUOUS),
                0b1000: transition_kind.eq(TRANS_AMBIGUOUS),
                0b0111: transition_kind.eq(TRANS_AMBIGUOUS),
                0b1101: transition_kind.eq(TRANS_AMBIGUOUS),
            }),
            pair_02.eq(
                ((self.phase_previous_r == 0) & (self.phase_i == 2)) |
                ((self.phase_previous_r == 2) & (self.phase_i == 0))),
            pair_13.eq(
                ((self.phase_previous_r == 1) & (self.phase_i == 3)) |
                ((self.phase_previous_r == 3) & (self.phase_i == 1))),
        ]

        direction_from_kind = Case(transition_kind, {
            TRANS_REPEAT: self.direction_o.eq(0),
            TRANS_FORWARD: self.direction_o.eq(1),
            TRANS_REVERSE: self.direction_o.eq(-1),
            TRANS_AMBIGUOUS: self.direction_o.eq(0),
        })

        self.sync += [
            self.reference_event_o.eq(0),
            If(self.sample_enable_i,
                self.reference_event_o.eq(self.reference_valid_i),
                If(self.reference_valid_i,
                    self.position_o.eq(self.reference_position_i),
                    self.position_min_o.eq(self.reference_position_i),
                    self.position_max_o.eq(self.reference_position_i),
                    self.known_o.eq(1),
                    self.phase_previous_r.eq(self.phase_i),
                    self.phase_seen_r.eq(1),
                    If(self.phase_seen_r,
                        self.transition_o.eq(transition_kind),
                        direction_from_kind,
                        self.direction_known_o.eq(
                            transition_kind != TRANS_AMBIGUOUS),
                        If(transition_kind == TRANS_AMBIGUOUS,
                            self.ambiguous_pair_o.eq(opposite_pair),
                            If(pair_02,
                                self.ambiguous_02_seen_o.eq(1)),
                            If(pair_13,
                                self.ambiguous_13_seen_o.eq(1)),
                            If(self.ambiguous_count_o != ambiguity_count_max,
                                self.ambiguous_count_o.eq(
                                    self.ambiguous_count_o + 1)))
                    ).Else(
                        self.transition_o.eq(TRANS_INIT),
                        self.direction_o.eq(0),
                        self.direction_known_o.eq(0)
                    )
                ).Else(
                    If(~self.phase_seen_r,
                        self.phase_previous_r.eq(self.phase_i),
                        self.phase_seen_r.eq(1),
                        self.transition_o.eq(TRANS_INIT),
                        self.direction_o.eq(0),
                        self.direction_known_o.eq(0)
                    ).Else(
                        self.transition_o.eq(transition_kind),
                        self.phase_previous_r.eq(self.phase_i),
                        Case(transition_kind, {
                            TRANS_REPEAT: [
                                self.direction_o.eq(0),
                                self.direction_known_o.eq(1),
                            ],
                            TRANS_FORWARD: [
                                self.position_o.eq(self.position_o + 1),
                                self.position_min_o.eq(
                                    self.position_min_o + 1),
                                self.position_max_o.eq(
                                    self.position_max_o + 1),
                                self.direction_o.eq(1),
                                self.direction_known_o.eq(1),
                            ],
                            TRANS_REVERSE: [
                                self.position_o.eq(self.position_o - 1),
                                self.position_min_o.eq(
                                    self.position_min_o - 1),
                                self.position_max_o.eq(
                                    self.position_max_o - 1),
                                self.direction_o.eq(-1),
                                self.direction_known_o.eq(1),
                            ],
                            TRANS_AMBIGUOUS: [
                                self.position_min_o.eq(
                                    self.position_min_o - 2),
                                self.position_max_o.eq(
                                    self.position_max_o + 2),
                                self.known_o.eq(0),
                                self.direction_o.eq(0),
                                self.direction_known_o.eq(0),
                                self.ambiguous_pair_o.eq(opposite_pair),
                                If(pair_02,
                                    self.ambiguous_02_seen_o.eq(1)),
                                If(pair_13,
                                    self.ambiguous_13_seen_o.eq(1)),
                                If(self.ambiguous_count_o !=
                                   ambiguity_count_max,
                                    self.ambiguous_count_o.eq(
                                        self.ambiguous_count_o + 1)),
                            ],
                        })
                    )
                )
            )
        ]


class QuadratureDecoder(Module):
    """Two-channel Gray-code wrapper for `QuadraturePhaseTracker`.

    The documented forward sequence of ``(a_i, b_i)`` is
    ``00 -> 01 -> 11 -> 10 -> 00``. The wrapper maps each Gray pair to the
    canonical phase index and exposes the tracker's registered position,
    direction, validity, interval, and review flags directly.
    """

    def __init__(self, position_width=16, count_width=8,
                 initial_position=0):
        self.a_i = Signal()
        self.b_i = Signal()
        self.sample_enable_i = Signal(reset=1)
        self.reference_position_i = Signal(
            (position_width, True), reset=initial_position)
        self.reference_valid_i = Signal()

        self.phase_o = Signal(2)
        self.position_o = Signal(
            (position_width, True), reset=initial_position)
        self.position_min_o = Signal(
            (position_width, True), reset=initial_position)
        self.position_max_o = Signal(
            (position_width, True), reset=initial_position)
        self.known_o = Signal(reset=1)
        self.direction_o = Signal((2, True))
        self.direction_known_o = Signal()
        self.transition_o = Signal(3, reset=TRANS_NONE)
        self.ambiguous_pair_o = Signal(2)
        self.ambiguous_02_seen_o = Signal()
        self.ambiguous_13_seen_o = Signal()
        self.ambiguous_count_o = Signal(count_width)
        self.reference_event_o = Signal()

        self.submodules.tracker = QuadraturePhaseTracker(
            position_width=position_width,
            count_width=count_width,
            initial_position=initial_position)

        self.comb += [
            Case(Cat(self.b_i, self.a_i), {
                0b00: self.phase_o.eq(0),
                0b01: self.phase_o.eq(1),
                0b11: self.phase_o.eq(2),
                0b10: self.phase_o.eq(3),
                "default": self.phase_o.eq(0),
            }),
            self.tracker.phase_i.eq(self.phase_o),
            self.tracker.sample_enable_i.eq(self.sample_enable_i),
            self.tracker.reference_position_i.eq(self.reference_position_i),
            self.tracker.reference_valid_i.eq(self.reference_valid_i),
            self.position_o.eq(self.tracker.position_o),
            self.position_min_o.eq(self.tracker.position_min_o),
            self.position_max_o.eq(self.tracker.position_max_o),
            self.known_o.eq(self.tracker.known_o),
            self.direction_o.eq(self.tracker.direction_o),
            self.direction_known_o.eq(self.tracker.direction_known_o),
            self.transition_o.eq(self.tracker.transition_o),
            self.ambiguous_pair_o.eq(self.tracker.ambiguous_pair_o),
            self.ambiguous_02_seen_o.eq(
                self.tracker.ambiguous_02_seen_o),
            self.ambiguous_13_seen_o.eq(
                self.tracker.ambiguous_13_seen_o),
            self.ambiguous_count_o.eq(self.tracker.ambiguous_count_o),
            self.reference_event_o.eq(self.tracker.reference_event_o),
        ]


QuadratureEncoder = QuadratureDecoder
