#
# This file is part of LiteJESD204
#
# Copyright (c) 2016-2019 Florent Kermarrec <florent@enjoy-digital.fr>
# SPDX-License-Identifier: BSD-2-Clause

from collections import namedtuple

from migen import *

from litex.gen.genlib.misc import WaitTimer

from litejesd204.common import control_characters


Control = namedtuple("Control", "value")

# Layout -------------------------------------------------------------------------------------------

def link_layout(data_width):
    layout = [
        ("data", data_width),
        ("ctrl", data_width//8),

        ("last", 1),

        ("frame_last", data_width//8),
        ("multiframe_last", data_width//8)
    ]
    return layout

# Scrambling ---------------------------------------------------------------------------------------

def swizzle(s, data_width):
    return Cat(*[s[data_width-8*(i+1):data_width-8*i] for i in range(data_width//8)])

@ResetInserter()
class Scrambler(Module):
    """Scrambler
    cf section 5.2.3
    """
    def __init__(self, data_width, seed=0x7f80):
        self.enable  = Signal(reset=1)
        self.sink    = sink   = Record([("data", data_width)])
        self.source  = source = Record([("data", data_width)])
        self.valid   = Signal()
        self.latency = 1

        # # #

        state    = Signal(15, reset=seed)
        feedback = Signal(data_width)
        full     = Signal(data_width+15)

        self.comb += [
            full.eq(Cat(feedback, state)),
            feedback.eq(full[15:15+data_width] ^
                        full[14:14+data_width] ^
                        swizzle(sink.data, data_width))
        ]

        source.data.reset_less = True
        self.sync += [
            self.valid.eq(1),
            state.eq(full),
            If(self.enable,
                source.data.eq(swizzle(feedback, data_width))
            ).Else(
                source.data.eq(sink.data)
            )
        ]


@ResetInserter()
class Descrambler(Scrambler):
    """Scrambler
    cf section 5.2.3
    """
    def __init__(self, data_width, seed=0x7f80):
        self.enable  = Signal(reset=1)
        self.sink    = sink   = Record([("data", data_width)])
        self.source  = source = Record([("data", data_width)])
        self.valid   = Signal()
        self.latency = 1

        # # #

        state    = Signal(15, reset=seed)
        feedback = Signal(data_width)
        full     = Signal(data_width+15)

        self.comb += [
            full.eq(Cat(swizzle(sink.data, data_width), state)),
            feedback.eq(full[15:15+data_width] ^
                        full[14:14+data_width] ^
                        full[0:32])
        ]

        source.data.reset_less = True
        self.sync += [
            self.valid.eq(1),
            state.eq(full),
            If(self.enable,
                source.data.eq(swizzle(feedback, data_width))
            ).Else(
                source.data.eq(sink.data)
            )
        ]


# Framing ------------------------------------------------------------------------------------------

@ResetInserter()
class Framer(Module):
    """Framer"""
    def __init__(self, data_width, octets_per_frame, frames_per_multiframe):
        self.enable  = Signal(reset=1)
        self.sink    = sink   = Record([("data", data_width)])
        self.source  = source = Record(link_layout(data_width))
        self.latency = 0

        # # #

        frame_width           = octets_per_frame*8
        frames_per_clock      = data_width//frame_width
        clocks_per_multiframe = frames_per_multiframe//frames_per_clock

        # At least a frame per clock
        assert frame_width <= data_width
        # Multiple number of frame per clock
        assert data_width%frame_width == 0
        # Multiframes aligned on clock
        assert frames_per_multiframe%frames_per_clock == 0

        frame_last = 0
        for i in range(data_width//8):
            if (i+1)%octets_per_frame == 0:
                frame_last |= (1<<i)

        counter = Signal(8)
        self.sync += counter.eq(counter+1)
        self.sync += If(source.multiframe_last != 0, counter.eq(0))

        self.comb += [
            source.data.eq(sink.data),
            If(self.enable,
                source.frame_last.eq(frame_last),
                If(counter == (clocks_per_multiframe-1),
                    source.multiframe_last.eq(1<<(data_width//8)-1)
                )
            )
        ]

@ResetInserter()
class Deframer(Module):
    """Deframer"""
    def __init__(self, data_width, octets_per_frame, frames_per_multiframe):
        self.sink    = sink   = Record(link_layout(data_width))
        self.source  = source = Record([("data", data_width)])
        self.latency = 0

        # # #

        frame_width           = octets_per_frame*8
        frames_per_clock      = data_width//frame_width
        clocks_per_multiframe = frames_per_multiframe//frames_per_clock

        # at least a frame per clock
        assert frame_width <= data_width
        # multiple number of frame per clock
        assert data_width%frame_width == 0
        # multiframes aligned on clock
        assert frames_per_multiframe%frames_per_clock == 0

        # FIXME: start on multiframe boundary?
        self.comb += source.data.eq(sink.data)

# Alignment ----------------------------------------------------------------------------------------

class AlignInserter(Module):
    """Alignment Character Inserter
    cf section 5.3.3.4.3
    Without scrambling, the last octet of a frame is compared with the last octet of the previous
    frame (octets_per_frame octets earlier on the lane). restart (framer reset, during CGS/ILAS):
    the first frame after it is not compared with the data of the previous clock (not sent).
    """
    def __init__(self, data_width, octets_per_frame=4):
        self.scrambling = Signal(reset=1)
        self.restart    = Signal()
        self.sink       = sink   = Record(link_layout(data_width))
        self.source     = source = Record(link_layout(data_width))
        self.latency = 0

        # # #

        octets_per_clock = data_width//8
        assert octets_per_frame <= octets_per_clock

        self.comb += source.eq(sink)

        # Lane octets: previous clock then current clock (original data).
        sink_data_d       = Signal(data_width)
        sink_data_d_valid = Signal()
        self.sync += [
            sink_data_d.eq(sink.data),
            sink_data_d_valid.eq(~self.restart),
        ]
        octets = ([sink_data_d[8*i:8*(i+1)] for i in range(octets_per_clock)] +
                  [sink.data[8*i:8*(i+1)]   for i in range(octets_per_clock)])

        for i in range(octets_per_clock):
            data      = sink.data[8*i:8*(i+1)]
            data_last = octets[octets_per_clock + i - octets_per_frame] # Previous frame's octet.
            data_last_valid = sink_data_d_valid if (i < octets_per_frame) else 1
            data_equal      = data_last_valid & (data == data_last)
            self.comb += [
                # With    Scrambling : If last octet in a multiframe equals "A" control character.
                # Without Scrambling : If last octet in a multiframe equals last octet of previous frame.
                If(sink.multiframe_last[i],
                    If(( self.scrambling & (data == control_characters["A"])) |
                       (~self.scrambling & data_equal),
                        source.ctrl[i].eq(1),
                        source.data[8*i:8*(i+1)].eq(control_characters["A"]),
                    )
                # With    Scrambling : If last octet in a frame (not at a end of multiframe) equals "F" control character.
                # Without Scrambling : If last octet in a frame (not at a end of multiframe) equals last octet of previous frame.
                ).Elif(sink.frame_last[i],
                    If(( self.scrambling & (data == control_characters["F"])) |
                       (~self.scrambling & data_equal),
                        source.ctrl[i].eq(1),
                        source.data[8*i:8*(i+1)].eq(control_characters["F"]),
                    )
                )
            ]


class AlignReplacer(Module):
    """Alignment Character Replacer
    cf section 5.3.3.4.3
    Without scrambling, /A/ and /F/ are replaced with the last octet of the previous frame
    (octets_per_frame octets earlier on the lane), as restored.
    """
    def __init__(self, data_width, octets_per_frame=4):
        self.scrambling = Signal(reset=1)
        self.sink       = sink   = Record(link_layout(data_width))
        self.source     = source = Record(link_layout(data_width))
        self.latency = 0

        # # #

        octets_per_clock = data_width//8
        assert octets_per_frame <= octets_per_clock

        self.comb += source.eq(sink)

        # Lane octets (restored): previous clock then current clock.
        restored   = [Signal(8) for i in range(octets_per_clock)]
        restored_d = Signal(data_width)
        self.sync += restored_d.eq(Cat(*restored))
        octets = ([restored_d[8*i:8*(i+1)] for i in range(octets_per_clock)] + restored)

        for i in range(octets_per_clock):
            data      = sink.data[8*i:8*(i+1)]
            data_last = octets[octets_per_clock + i - octets_per_frame] # Previous frame's octet.
            is_align  = sink.ctrl[i] & ((data == control_characters["A"]) | (data == control_characters["F"]))
            self.comb += [
                restored[i].eq(data),
                If(self.scrambling,
                    # No Replacement, just set ctrl to 0.
                    source.ctrl[i].eq(0)
                ).Elif(is_align,
                    # If "A" or "F" control character, replace with last octet of previous frame.
                    source.ctrl[i].eq(0),
                    restored[i].eq(data_last),
                ),
                source.data[8*i:8*(i+1)].eq(restored[i]),
            ]


# Aligner word statuses. Until a boundary is proven the words are HUNT; once proven a word is
# NORMAL (no marker at the boundary), CONFIRMED (a real /R/ starts the word at the proven boundary)
# or CONFLICT (this word also exposed another candidate). The three never share the encoding of
# ordinary data, so reading the status number alone tells a confirmed boundary, a candidate clash
# and plain data apart.
aligner_statuses = {
    "HUNT":      0, # No proven boundary yet (or relock window expired).
    "NORMAL":    1, # Proven, word carries no /R/ at the boundary.
    "CONFIRMED": 2, # Proven, word starts with a real /R/ at the confirmed boundary.
    "CONFLICT":  3, # Another candidate competes with the confirmed boundary in this word.
}

# Finite pairing window after the lock is lost: beats during which the already-observed part of
# the last proven boundary stays readable. Bounded, so an idle lane with no legal control character
# never grows any retention, and a pending candidate never spills into a fresh HUNT round.
aligner_relock_window = 2


class Aligner(Module):
    """Octet alignment on /R/ with bounded multi-candidate tracking.

    The PHY delivers four octets per beat and may place the first octet of a frame in any of the
    four positions. A boundary candidate is a *real* /R/ control character: its K flag must be set
    and its value must be K28.0, so an ordinary data octet equal to 0x1c without the K flag is never
    mistaken for a marker.

    A lone /R/ immediately establishes the boundary (standard JESD204B behaviour). Up to four
    candidates are tracked in parallel, one slot per octet position: when two markers arrive in the
    same beat the proven boundary is kept and the word is tagged CONFLICT instead of silently
    rotating to the last one. After the lock is lost, a finite relock window keeps the already
    proven part readable; a candidate does not carry over to the next HUNT round and a half word of
    the old group is never merged into a freshly completed one.

    A two-word skid buffer on the sink back-pressures the PHY when the downstream stops reading and
    keeps an already accepted word on its real boundary; the legacy rolling-window mux follows it
    unchanged, preserving the 1-beat latency and bit-order in normal flow. The resources (four
    candidate slots, two skid words and the finite window) stay bounded however long the lane goes
    without a legal control character.
    """
    def __init__(self, data_width):
        assert data_width == 32
        octets_per_clock = data_width//8
        self.sink    = sink   = Record(link_layout(data_width))
        self.source  = source = Record(link_layout(data_width))
        self.latency = 1

        self.hold      = Signal()   # Freeze boundary updates (set once ILAS reception starts).
        self.alignment = Signal(2)  # Current proven byte alignment (diagnostics).
        self.realign   = Signal()   # Pulse: /R/ candidate at a position != current alignment.
        self.lose_lock = Signal()   # Pulse: the confirmed boundary was lost (link restart/error).

        # Flow: the sink is back-pressured once the two-word skid buffer is full.
        self.sink_ready   = Signal(reset=1)
        self.source_valid = Signal()
        # Per-word boundary actually used, and its confirmation status (see aligner_statuses).
        self.source_boundary = Signal(2)
        self.source_status   = Signal(2)

        # # #

        # ---- Sink skid buffer (head register + one overflow slot) ----------
        # In normal flow no head is held and the live sink word passes through combinationally, so
        # the alignment pipeline keeps the exact legacy single-register latency and bit-order. When
        # the reader stalls, the in-flight word is latched as the held head and one more word may be
        # parked in the overflow slot; a full pair back-pressures the sink. The reader drains head
        # then overflow, so nothing is lost or duplicated and every word keeps its real boundary.
        sk_head_v = Signal()
        sk_head_d = Signal(data_width, reset_less=True)
        sk_head_c = Signal(octets_per_clock, reset_less=True)
        sk_over_v = Signal()
        sk_over_d = Signal(data_width, reset_less=True)
        sk_over_c = Signal(octets_per_clock, reset_less=True)
        source_ready = Signal(reset=1)

        pass_through = Signal()
        self.comb += pass_through.eq(~sk_head_v)
        # The lane presents a beat every cycle it is not back-pressured. In bypass (empty queue)
        # that live beat is the source; once the input stream ends the testbench stops clocking
        # accepted beats, so validity tracks queue occupancy or a present (ready) bypass beat.
        bypass_valid = Signal()
        self.comb += bypass_valid.eq(pass_through & self.sink_ready)
        sk_level = Signal(max=3)
        self.comb += sk_level.eq(sk_head_v + sk_over_v)
        # The sink can present unless both retention registers are occupied.
        self.comb += self.sink_ready.eq(sk_level < 2)
        sk_pop = sk_head_v & source_ready
        bypass_consumed = bypass_valid & source_ready
        # A beat enters the alignment pipeline when the held head or the bypass word is consumed.
        accept = Signal()
        self.comb += accept.eq(sk_pop | bypass_consumed)
        sk_enq = self.sink_ready & ~bypass_consumed

        in_data = Signal(data_width)
        in_ctrl = Signal(octets_per_clock)
        self.comb += [
            If(pass_through,
                in_data.eq(sink.data),
                in_ctrl.eq(sink.ctrl),
            ).Else(
                in_data.eq(sk_head_d),
                in_ctrl.eq(sk_head_c),
            )
        ]

        self.sync += [
            # Bounded two-slot queue; matches a software head/overflow FIFO under all push/pop
            # combinations, including simultaneous dequeue+enqueue (no dropped or duplicated word).
            Case(sk_level, {
                0: [
                    If(sk_enq,
                        sk_head_v.eq(1),
                        sk_head_d.eq(sink.data),
                        sk_head_c.eq(sink.ctrl),
                    )
                ],
                1: [
                    If(sk_pop,
                        If(sk_enq,
                            # Head drained and a new word arrives: replace the head.
                            sk_head_v.eq(1),
                            sk_head_d.eq(sink.data),
                            sk_head_c.eq(sink.ctrl),
                        ).Else(
                            sk_head_v.eq(0),
                        )
                    ).Elif(sk_enq,
                        sk_over_v.eq(1),
                        sk_over_d.eq(sink.data),
                        sk_over_c.eq(sink.ctrl),
                    )
                ],
                2: [
                    # Full: sink_ready is low, so no enqueue; a pop promotes the overflow word.
                    If(sk_pop,
                        sk_head_v.eq(1),
                        sk_head_d.eq(sk_over_d),
                        sk_head_c.eq(sk_over_c),
                        sk_over_v.eq(0),
                    )
                ],
            })
        ]

        # ---- Candidate detection (real /R/ only: K flag set AND K28.0) ----
        candidate = Signal(octets_per_clock)
        for i in range(octets_per_clock):
            self.comb += candidate[i].eq(
                in_ctrl[i] & (in_data[8*i:8*(i+1)] == control_characters["R"]))
        n_candidates = Signal(max=octets_per_clock + 1)
        self.comb += n_candidates.eq(sum(candidate))
        multi_candidate = Signal()
        self.comb += multi_candidate.eq(n_candidates >= 2)
        candidate_pos = Signal(2)
        for i in range(octets_per_clock):
            self.comb += If(candidate[i], candidate_pos.eq(i))

        # ---- Bounded phase / candidate state -------------------------------
        HUNT_P, LOCKED_P, RELOCK_P = range(3)
        phase = Signal(2, reset=HUNT_P)
        proven = Signal()
        self.comb += proven.eq(phase != HUNT_P)
        alignment = self.alignment
        relock_left = Signal(max=aligner_relock_window + 1)
        cand_pending = Signal(octets_per_clock)
        seen_array = Array([cand_pending[i] for i in range(octets_per_clock)])
        pair_match = Signal()
        self.comb += pair_match.eq((n_candidates == 1) & seen_array[candidate_pos])
        set_pending = {i: cand_pending[i].eq(1) for i in range(octets_per_clock)}

        # ---- Rolling window + output mux (legacy bit-order/latency) --------
        last_data = Signal(32, reset_less=True)
        last_ctrl = Signal(4,  reset_less=True)
        data = Cat(last_data, in_data)
        ctrl = Cat(last_ctrl, in_ctrl)
        mux_data = Signal(data_width)
        mux_ctrl = Signal(octets_per_clock)
        cases = {}
        for i in range(octets_per_clock):
            cases[i] = [
                mux_data.eq(data[8*i:]),
                mux_ctrl.eq(ctrl[i:]),
            ]
        self.comb += Case(alignment, cases)

        # Per-word status from the aligned output word, so metadata always matches the data shown.
        out_is_r = Signal()
        self.comb += out_is_r.eq(
            mux_ctrl[0] & (mux_data[0:8] == control_characters["R"]))
        out_r_terms = [
            mux_ctrl[i] & (mux_data[8*i:8*(i+1)] == control_characters["R"])
            for i in range(octets_per_clock)
        ]
        out_r_count = Signal(max=octets_per_clock + 1)
        self.comb += out_r_count.eq(sum(out_r_terms))
        mux_status = Signal(2)
        self.comb += [
            If(~proven,
                If(multi_candidate,
                    mux_status.eq(aligner_statuses["CONFLICT"])
                ).Else(
                    mux_status.eq(aligner_statuses["HUNT"])
                )
            ).Elif(out_is_r & (out_r_count == 1),
                mux_status.eq(aligner_statuses["CONFIRMED"])
            ).Elif(out_r_count >= 1,
                mux_status.eq(aligner_statuses["CONFLICT"])
            ).Else(
                mux_status.eq(aligner_statuses["NORMAL"])
            )
        ]

        # ---- Source (the mux is the output; valid while the pipeline has a word) ---------------
        self.comb += [
            self.source_valid.eq(sk_head_v | bypass_valid),
            source.data.eq(mux_data),
            source.ctrl.eq(mux_ctrl),
            self.source_boundary.eq(alignment),
            self.source_status.eq(mux_status),
        ]
        self.source.ready = source_ready

        self.sync += [
            If(accept,
                last_data.eq(in_data),
                last_ctrl.eq(in_ctrl),
            ),
            self.realign.eq(0),
            If(accept,
                If(self.lose_lock,
                    phase.eq(RELOCK_P),
                    relock_left.eq(aligner_relock_window),
                    cand_pending.eq(0)
                ).Elif(~self.hold,
                    If(phase == HUNT_P,
                        If(multi_candidate,
                            self.realign.eq(1)
                        ).Elif(n_candidates == 1,
                            phase.eq(LOCKED_P),
                            alignment.eq(candidate_pos),
                            cand_pending.eq(0)
                        )
                    ).Elif(phase == RELOCK_P,
                        If(relock_left != 0,
                            relock_left.eq(relock_left - 1)
                        ),
                        If(multi_candidate,
                            self.realign.eq(1)
                        ).Elif(n_candidates == 1,
                            If(pair_match,
                                phase.eq(LOCKED_P),
                                relock_left.eq(0),
                                cand_pending.eq(0)
                            ).Else(
                                Case(candidate_pos, set_pending)
                            )
                        ),
                        If(relock_left == 0,
                            phase.eq(HUNT_P),
                            cand_pending.eq(0)
                        )
                    ).Else(
                        If(n_candidates >= 1,
                            If(multi_candidate,
                                self.realign.eq(1)
                            ).Else(
                                alignment.eq(candidate_pos),
                                If(candidate_pos != alignment,
                                    self.realign.eq(1)
                                )
                            )
                        )
                    )
                )
            )
        ]

# Code Group Synchronization -----------------------------------------------------------------------

class CGSGenerator(Module):
    """Code Group Synchronization"""
    def __init__(self, data_width):
        self.source = source = Record(link_layout(data_width))

        # # #

        data = Signal(data_width)
        ctrl = Signal(data_width//8)
        for i in range(data_width//8):
            self.comb += [
                source.data[8*i:8*(i+1)].eq(control_characters["K"]),
                source.ctrl[i].eq(1)
            ]

class CGSChecker(Module):
    """Code Group Synchronization"""
    def __init__(self, data_width):
        self.sink  = sink  = Record(link_layout(data_width))
        self.valid = valid = Signal()

        # # #

        data = Signal(data_width)
        ctrl = Signal(data_width//8)
        self.comb += valid.eq(1)
        for i in range(data_width//8):
            self.comb += [
                If(sink.data[8*i:8*(i+1)] != control_characters["K"],
                    valid.eq(0)
                ),
                If(sink.ctrl[i] != 1,
                    valid.eq(0)
                )
            ]

# Initial Lane Alignment Sequence ------------------------------------------------------------------

class ILAS:
    """Initial Lane Alignment Sequence
    cf section 5.3.3.5
    """
    def __init__(self, data_width, octets_per_frame, frames_per_multiframe, configuration_data, with_counter=True):

        # Compute ILAS's octets

        octets_per_multiframe = octets_per_frame*frames_per_multiframe

        octets = []
        for i in range(4):
            if with_counter:
                multiframe = [(i*octets_per_multiframe + j) & 0xff
                    for j in range(octets_per_multiframe)]
            else:
                multiframe = [0]*octets_per_multiframe
            multiframe[0]  = Control(control_characters["R"])
            multiframe[-1] = Control(control_characters["A"])
            if i == 1:
                multiframe[1] = Control(control_characters["Q"])
                multiframe[2:2+len(configuration_data)] = configuration_data
            octets += multiframe

        # Pack ILAS's octets in a lookup table

        octets_per_clock = data_width//8

        self.data_words = data_words = []
        self.ctrl_words = ctrl_words = []
        for i in range(len(octets)//octets_per_clock):
            data_word = 0
            ctrl_word = 0
            for j in range(octets_per_clock):
                octet = octets[i*octets_per_clock+j]
                if isinstance(octet, Control):
                    data_word |= (octet.value << 8*j)
                    ctrl_word |= (1 << j)
                else:
                    data_word |= (octet << 8*j)
            data_words.append(data_word)
            ctrl_words.append(ctrl_word)

        #print("ILAs datas/ctrls:")
        #for data, ctrl in zip(data_words, ctrl_words):
        #    print(f"data: 0x{data:08x}, ctrl: 0x{ctrl:02x}")

        assert len(data_words) == (octets_per_frame*frames_per_multiframe*4//octets_per_clock)

@ResetInserter()
class ILASGenerator(ILAS, Module):
    """Initial Lane Alignment Sequence Generator
    cf section 5.3.3.5
    """
    def __init__(self, data_width, octets_per_frame, frames_per_multiframe, configuration_data, with_counter=True):
        self.source = source = Record(link_layout(data_width))
        self.done = Signal()

        # # #

        # Compute ILAS's data/ctrl words
        ILAS.__init__(self, data_width, octets_per_frame, frames_per_multiframe, configuration_data, with_counter)

        data_lut = Memory(data_width, len(self.data_words), init=self.data_words)
        data_port = data_lut.get_port(async_read=True)
        self.specials += data_lut, data_port

        ctrl_lut = Memory(data_width//8, len(self.ctrl_words), init=self.ctrl_words)
        ctrl_port = ctrl_lut.get_port(async_read=True)
        self.specials += ctrl_lut, ctrl_port

        # Stream data/ctrl from lookup tables
        counter = Signal(max=len(self.data_words)+1)
        self.comb += [
            source.last.eq(counter == (len(self.data_words)-1)),
            data_port.adr.eq(counter),
            ctrl_port.adr.eq(counter),
            source.data.eq(data_port.dat_r),
            source.ctrl.eq(ctrl_port.dat_r)
        ]
        self.sync += [
            If(counter != len(self.data_words),
                counter.eq(counter + 1)
            )
        ]

        # Done
        self.comb += self.done.eq(counter == len(self.data_words))


class ILASStartChecker(Module):
    """Code Group Synchronization"""
    def __init__(self, data_width):
        self.sink  = sink  = Record(link_layout(data_width))
        self.valid = valid = Signal()

        # # #

        self.comb += [
            valid.eq(1),
            If((~sink.ctrl[0]) | (sink.data[0:8] != control_characters["R"]),
                valid.eq(0)
            ),
            If(sink.ctrl[1] | sink.ctrl[2] | sink.ctrl[3],
                valid.eq(0)
            ),
        ]


@ResetInserter()
class ILASChecker(ILAS, Module):
    """Initial Lane Alignment Sequence Checker
    cf section 5.3.3.5
    """
    def __init__(self, data_width, octets_per_frame, frames_per_multiframe, configuration_data, with_counter=True):
        self.sink  = sink  = Record(link_layout(data_width))
        self.done  = done  = Signal()
        self.valid = valid = Signal()

        # # #

        # Detect start
        start =  ILASStartChecker(data_width)
        self.submodules.start = start
        self.comb += start.sink.eq(sink)

        # Compute ILAS's data/ctrl words
        ILAS.__init__(self, data_width, octets_per_frame, frames_per_multiframe, configuration_data, with_counter)

        data_lut  = Memory(data_width, len(self.data_words), init=self.data_words)
        data_port = data_lut.get_port(async_read=True)
        self.specials += data_lut, data_port

        ctrl_lut  = Memory(data_width//8, len(self.ctrl_words), init=self.ctrl_words)
        ctrl_port = ctrl_lut.get_port(async_read=True)
        self.specials += ctrl_lut, ctrl_port

        self.data = data_port.dat_r
        self.ctrl = ctrl_port.dat_r

        # Compare data/ctrl with lookup tables
        counter = Signal(max=len(self.data_words)+1)
        self.comb += [
            data_port.adr.eq(counter),
            ctrl_port.adr.eq(counter),
        ]
        self.sync += [
            If(counter != len(self.data_words),
                counter.eq(counter + 1),
            )
        ]
        self.comb += [
            valid.eq(1),
            If(sink.data != self.data,
                valid.eq(0)
            ),
            If(sink.ctrl != self.ctrl,
                valid.eq(0)
            )
        ]

        # Done
        self.comb += self.done.eq(counter == len(self.data_words))

# Link TX ------------------------------------------------------------------------------------------

class LiteJESD204BLinkTXDatapath(Module):
    def __init__(self, data_width, octets_per_frame, frames_per_multiframe):
        self.sink   = Record([("data", data_width)])
        self.source = Record(link_layout(data_width))

        # # #

        # Scrambling
        self.submodules.scrambler = scrambler = Scrambler(data_width)

        # Framing
        framer = Framer(data_width, octets_per_frame, frames_per_multiframe)
        self.submodules.framer = framer

        # Alignment
        self.submodules.align_inserter = align_inserter = AlignInserter(data_width, octets_per_frame)
        self.comb += align_inserter.scrambling.eq(scrambler.enable)

        # Flow
        self.latency = scrambler.latency + framer.latency + align_inserter.latency
        self.comb += [
            scrambler.sink.eq(self.sink),
            framer.reset.eq(~scrambler.valid),
            framer.sink.eq(scrambler.source),
            align_inserter.sink.eq(framer.source),
            align_inserter.restart.eq(framer.reset),
            self.source.eq(align_inserter.source)
        ]


@ResetInserter()
class LiteJESD204BLinkTX(Module):
    """Link TX layer"""
    def __init__(self, data_width, jesd_settings, n=0):
        self.jsync     = Signal() # Input
        self.jref      = Signal() # Input
        self.lmfc_zero = Signal() # Input
        self.ready     = Signal() # Output

        self.sink   = sink   = Record([("data", data_width)])
        self.source = source = Record(link_layout(data_width))

        # # #

        # Code Group Synchronization
        cgs = CGSGenerator(data_width)
        self.submodules.cgs = cgs

        # Initial Lane Alignment Sequence
        ilas = ILASGenerator(data_width,
            jesd_settings.octets_per_lane,
            jesd_settings.transport.k,
            jesd_settings.get_configuration_data(n))
        self.submodules.ilas = ilas

        # Datapath
        datapath = LiteJESD204BLinkTXDatapath(data_width,
            jesd_settings.octets_per_lane,
            jesd_settings.transport.k)
        self.submodules.datapath = datapath
        self.comb += datapath.sink.eq(sink)
        self.comb += datapath.framer.enable.eq(int(jesd_settings.framing))

        # Sync
        jsync_timer = WaitTimer(4) # Distinguish errors reporting / re-synchronization requests.
        self.submodules += jsync_timer
        self.comb += jsync_timer.wait.eq(~self.jsync)

        # FSM
        self.submodules.fsm = fsm = FSM(reset_state="SEND-CGS")
        fsm.act("SEND-CGS",
            ilas.reset.eq(1),
            datapath.scrambler.reset.eq(1),
            datapath.framer.reset.eq(1),
            source.data.eq(cgs.source.data),
            source.ctrl.eq(cgs.source.ctrl),
            # Start ILAS on first LMFC after jsync is asserted
            If(self.lmfc_zero & self.jsync,
                NextState("SEND-ILAS")
            )
        )
        fsm.act("SEND-ILAS",
            datapath.framer.reset.eq(1),
            source.data.eq(ilas.source.data),
            source.ctrl.eq(ilas.source.ctrl),
            If(ilas.source.last,
                NextState("SEND-DATA")
            )
        )
        fsm.act("SEND-DATA",
            self.ready.eq(1),
            source.eq(datapath.source),
            If(jsync_timer.done,
                NextState("SEND-CGS")
            )
        )

# Link RX ------------------------------------------------------------------------------------------

class LiteJESD204BLinkRXDatapath(Module):
    def __init__(self, data_width, octets_per_frame, frames_per_multiframe):
        self.sink   = Record(link_layout(data_width))
        self.source = Record([("data", data_width)])

        # # #

        # Alignment
        self.submodules.align_replacer = align_replacer = AlignReplacer(data_width, octets_per_frame)

        # Deframing
        deframer = Deframer(data_width,
            octets_per_frame,
            frames_per_multiframe)
        self.submodules.deframer = deframer

        # Descrambling
        self.submodules.descrambler = descrambler = Descrambler(data_width)
        self.comb += align_replacer.scrambling.eq(descrambler.enable)

        # Flow
        self.latency = align_replacer.latency + deframer.latency + descrambler.latency
        self.comb += [
            align_replacer.sink.eq(self.sink),
            deframer.sink.eq(align_replacer.source),
            descrambler.sink.eq(deframer.source),
            self.source.eq(descrambler.source)
        ]


@ResetInserter()
class LiteJESD204BLinkRX(Module):
    """Link RX layer"""
    def __init__(self, data_width, jesd_settings, n=0, ilas_check=True):
        self.jsync      = Signal() # Output
        self.jref       = Signal() # Input
        self.lmfc_zero  = Signal() # Input
        self.ready      = Signal() # Output
        self.align      = Signal() # Output
        self.ilas_check = Signal(reset=int(ilas_check))
        self.alignment  = Signal(2) # Output (diagnostics): lane byte alignment.
        self.realign    = Signal()  # Output (diagnostics): /R/ at unexpected position.

        self.sink   = sink   = Record(link_layout(data_width))
        self.source = source = Record([("data", data_width)])

        # # #

        # Aligner
        aligner = Aligner(data_width)
        self.submodules.aligner = aligner

        # Code Group Synchronization
        cgs = CGSChecker(data_width)
        self.submodules.cgs = cgs

        # Initial Lane Alignment Sequence
        ilas = ILASChecker(data_width,
            jesd_settings.octets_per_lane,
            jesd_settings.transport.k,
            jesd_settings.get_configuration_data(n))
        self.submodules.ilas = ilas

        # Datapath
        datapath = LiteJESD204BLinkRXDatapath(data_width,
            jesd_settings.octets_per_lane,
            jesd_settings.transport.k)
        self.submodules.datapath = datapath
        self.comb += source.eq(datapath.source)

        # Flow
        self.comb += [
            aligner.sink.eq(sink),
            cgs.sink.eq(aligner.source),
            ilas.sink.eq(aligner.source),
            datapath.sink.eq(aligner.source),
            self.alignment.eq(aligner.alignment),
            self.realign.eq(aligner.realign),
        ]

        # FSM
        self.submodules.fsm = fsm = FSM(reset_state="RECEIVE-CGS")
        fsm.act("RECEIVE-CGS",
            self.align.eq(1),
            ilas.reset.eq(1),
            datapath.deframer.reset.eq(1),
            datapath.descrambler.reset.eq(1),
            # Assert jsync in first LMFC after CGS
            If(self.lmfc_zero & cgs.valid,
                NextState("ASSERT-SYNC")
            )
        )
        fsm.act("ASSERT-SYNC",
            self.jsync.eq(1),
            ilas.reset.eq(1),
            datapath.deframer.reset.eq(1),
            datapath.descrambler.reset.eq(1),
            If(ilas.start.valid,
                ilas.reset.eq(0),
                NextState("RECEIVE-ILAS")
            )
        )
        fsm.act("RECEIVE-ILAS",
            self.jsync.eq(1),
            aligner.hold.eq(1),
            datapath.deframer.reset.eq(1),
            datapath.descrambler.reset.eq(1),
            If(ilas.done,
                NextState("RECEIVE-DATA")
            ).Elif(self.ilas_check & ~ilas.valid,
                NextState("RECEIVE-CGS")
            )
        )
        fsm.act("RECEIVE-DATA",
            self.jsync.eq(1),
            self.ready.eq(1),
            aligner.hold.eq(1),
            If(cgs.valid,
                NextState("RECEIVE-CGS")
            )
        )
