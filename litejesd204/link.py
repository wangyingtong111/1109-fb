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


class Aligner(Module):
    """Byte aligner for the 32-bit (four-octet) receive lane.

    The PHY word boundary is arbitrary after reset or after the lane has slipped.  /R/ (K28.0)
    is the only character that carries a byte-boundary reference here, and it is only a
    candidate when the accompanying octet ``ctrl`` bit is set.  A payload octet that happens to
    contain the /R/ bitmap is therefore never allowed to move the alignment.

    Boundary selection and boundary confirmation are deliberately separate.  A single candidate
    selects the rotation immediately (the data path keeps its original one-clock latency), but
    the first word that straddles the old and new beats is reported as ``S_CANDIDATE``.  It
    becomes ``S_LOCKED`` on the following accepted beat.  Several candidates in the same beat
    are not resolved by priority: the rotation is left alone and ``S_CONFLICT`` is reported.

    The four candidate positions, one pending position, one accepted data beat and one output
    holding beat are the complete state.  No history is accumulated while the lane carries no
    legal control characters, so a long marker-less interval cannot grow the storage.
    """
    # Per-output confirmation status.
    S_HUNT      = 0b00
    S_CANDIDATE = 0b01
    S_CONFLICT  = 0b10
    S_LOCKED    = 0b11

    # Descriptive aliases for users that do not want to depend on the S_* spelling.
    HUNT      = S_HUNT
    CANDIDATE = S_CANDIDATE
    CONFLICT  = S_CONFLICT
    LOCKED    = S_LOCKED

    def __init__(self, data_width):
        assert data_width == 32
        octets_per_clock = data_width//8

        # The output record carries the metadata with the data it describes.  The extra fields
        # are ignored by the existing link-layout consumers through Record.eq's field matching.
        source_layout = link_layout(data_width) + [
            ("alignment",  2),
            ("boundary",   2),
            ("status",     2),
            ("candidates", octets_per_clock),
            ("conflict",   1),
            ("valid",      1),
            ("ready",      1),
        ]
        self.sink    = sink   = Record(link_layout(data_width) + [("ready", 1)])
        self.source  = source = Record(source_layout)
        source.ready.reset = 1 # Downstream is always ready unless a consumer deasserts it.
        self.latency = 1

        self.hold      = Signal()  # Freeze alignment updates (set once ILAS reception starts).
        self.alignment = Signal(2) # Current byte alignment (diagnostics).
        self.realign   = Signal()  # Pulse: /R/ seen at a position != current alignment.

        # # #

        alignment = self.alignment

        # Public per-beat observations.
        self.ready        = source.ready   # Consumer ready (input, default asserted).
        self.source_valid = source.valid   # Always a valid output beat (input may be back-pressured).
        self.valid        = source.valid
        self.status       = source.status  # Status attached to the output beat.
        self.state        = source.status
        self.boundary     = source.boundary
        self.conflict     = Signal()       # Pulse: more than one qualified /R/ in one input beat.
        self.conflict_pulse = self.conflict
        self.confirmed    = Signal()       # Pulse: pending candidate completed.
        self.candidates   = Signal(octets_per_clock) # Qualified /R/ positions in the input beat.
        self.sink_ready   = sink.ready
        self.hunting      = Signal()
        self.locked       = Signal()
        self.candidate_valid = Signal()
        self.candidate    = Signal(2)

        # Internal state and output holding registers.
        state        = Signal(2, reset=self.S_HUNT)
        pending      = Signal()
        pending_pos  = Signal(2)
        have_lock    = Signal()
        flush        = Signal() # Drop one beat when a new rotation would overlap old output.

        last_data = Signal(32, reset_less=True)
        last_ctrl = Signal(4,  reset_less=True)

        hold_data       = Signal(data_width, reset_less=True)
        hold_ctrl       = Signal(octets_per_clock, reset_less=True)
        hold_boundary   = Signal(2, reset_less=True)
        hold_status     = Signal(2, reset_less=True)
        hold_candidates = Signal(octets_per_clock, reset_less=True)
        hold_conflict   = Signal(reset_less=True)
        holding         = Signal()

        # Qualify every marker with its ctrl bit.  Keep the complete bitmap instead of reducing
        # it in a priority chain, which used to make the last position win silently.
        marker     = Signal(octets_per_clock)
        any_marker = Signal()
        multi      = Signal()
        single     = Signal()
        marker_pos = Signal(2)
        for i in range(octets_per_clock):
            self.comb += marker[i].eq(
                sink.ctrl[i] & (sink.data[8*i:8*(i+1)] == control_characters["R"]))
        self.comb += [
            any_marker.eq(marker != 0),
            multi.eq((marker != 0) & ((marker & (marker - 1)) != 0)),
            single.eq((marker != 0) & ((marker & (marker - 1)) == 0)),
            self.candidates.eq(marker),
        ]
        self.any_marker = any_marker
        self.multiple   = multi
        self.single     = single
        self.pending    = pending
        self.flush      = flush

        marker_cases = {}
        for i in range(octets_per_clock):
            marker_cases[1 << i] = marker_pos.eq(i)
        self.comb += [
            marker_pos.eq(0),
            Case(marker, marker_cases),
        ]

        # Candidate / lock state.  A single marker selects a rotation immediately, but the
        # status remains CANDIDATE until one more accepted beat has completed the first word.
        # A conflict never selects a rotation and never erases an already proven lock.
        self.sync += [
            self.realign.eq(0),
            self.conflict.eq(0),
            self.confirmed.eq(0),
            If(self.ready,
                flush.eq(0),
                If(multi,
                    # Two or more competing candidate positions are not a boundary.
                    self.conflict.eq(1),
                    state.eq(self.S_CONFLICT),
                    pending.eq(0),
                ).Elif(single,
                    If(~self.hold,
                        If(marker_pos != alignment,
                            # Moving to an earlier octet in the same beat would make the new
                            # word overlap bytes already retired under the old rotation.
                            If(marker_pos < alignment,
                                flush.eq(1)
                            ),
                            alignment.eq(marker_pos),
                            self.realign.eq(1),
                            pending.eq(1),
                            pending_pos.eq(marker_pos),
                            have_lock.eq(0),
                            state.eq(self.S_CANDIDATE),
                        ).Elif(pending & (pending_pos == marker_pos),
                            # The same boundary was seen again before its first word completed.
                            pending.eq(0),
                            have_lock.eq(1),
                            state.eq(self.S_LOCKED),
                            self.confirmed.eq(1),
                        ).Elif(have_lock,
                            # A normal /R/ at the current multiframe boundary re-confirms it.
                            pending.eq(0),
                            state.eq(self.S_LOCKED),
                            self.confirmed.eq(1),
                        ).Else(
                            pending.eq(1),
                            pending_pos.eq(marker_pos),
                            state.eq(self.S_CANDIDATE),
                        )
                    ).Else(
                        # Alignment is frozen for ILAS/data, but an unexpected marker remains
                        # visible through realign and through the candidate bitmap.
                        If(marker_pos != alignment,
                            self.realign.eq(1)
                        ),
                        pending.eq(0),
                        If(have_lock,
                            state.eq(self.S_LOCKED)
                        ).Else(
                            state.eq(self.S_HUNT)
                        ),
                    )
                ).Else(
                    # No marker: a pending boundary completes on this beat.  If the only
                    # interruption was a conflict, return to the previously proven state.
                    If(pending,
                        pending.eq(0),
                        have_lock.eq(1),
                        state.eq(self.S_LOCKED),
                        self.confirmed.eq(1),
                    ).Elif(state == self.S_CONFLICT,
                        If(have_lock,
                            state.eq(self.S_LOCKED)
                        ).Else(
                            state.eq(self.S_HUNT)
                        )
                    )
                )
            )
        ]

        # Data selection.  This is the original little-endian octet rotation and is kept
        # unchanged, so fixed-alignment and steady-lock output ordering do not move.
        self.sync += If(self.ready,
            last_data.eq(sink.data),
            last_ctrl.eq(sink.ctrl)
        )
        data = Cat(last_data, sink.data)
        ctrl = Cat(last_ctrl, sink.ctrl)
        raw_data = Signal(data_width)
        raw_ctrl = Signal(octets_per_clock)
        cases = {}
        for i in range(octets_per_clock):
            cases[i] = [
                raw_data.eq(data[8*i:]),
                raw_ctrl.eq(ctrl[i:]),
            ]
        self.comb += Case(alignment, cases)

        # One-deep output holding register: a valid result and its metadata are frozen together
        # while the downstream is stalled.  ``sink.ready`` freezes the accepted input as well.
        self.comb += [
            sink.ready.eq(self.ready),
            If(holding,
                source.valid.eq(1),
                source.data.eq(hold_data),
                source.ctrl.eq(hold_ctrl),
                source.alignment.eq(hold_boundary),
                source.boundary.eq(hold_boundary),
                source.status.eq(hold_status),
                source.candidates.eq(hold_candidates),
                source.conflict.eq(hold_conflict),
            ).Else(
                source.valid.eq(~flush),
                source.data.eq(Mux(flush, 0, raw_data)),
                source.ctrl.eq(Mux(flush, 0, raw_ctrl)),
                source.alignment.eq(alignment),
                source.boundary.eq(alignment),
                source.status.eq(state),
                source.candidates.eq(marker),
                source.conflict.eq(state == self.S_CONFLICT),
            ),
        ]
        self.sync += [
            If(self.ready,
                If(holding,
                    holding.eq(0)
                )
            ).Else(
                If(~holding & ~flush,
                    hold_data.eq(raw_data),
                    hold_ctrl.eq(raw_ctrl),
                    hold_boundary.eq(alignment),
                    hold_status.eq(state),
                    hold_candidates.eq(marker),
                    hold_conflict.eq(state == self.S_CONFLICT),
                    holding.eq(1),
                )
            )
        ]

        # Convenience queries for the confirmation state.
        self.comb += [
            self.hunting.eq(self.status == self.S_HUNT),
            self.locked.eq(self.status == self.S_LOCKED),
            self.candidate_valid.eq(pending),
            self.candidate.eq(pending_pos),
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
