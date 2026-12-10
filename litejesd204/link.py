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
    def __init__(self, data_width):
        assert data_width == 32
        self.sink    = sink   = Record(link_layout(data_width))
        self.source  = source = Record(link_layout(data_width))
        self.latency = 1

        self.hold      = Signal()  # Freeze alignment updates (set once ILAS reception starts).
        self.alignment = Signal(2) # Current byte alignment (diagnostics).
        self.realign   = Signal()  # Pulse: /R/ seen at a position != current alignment.

        # # #

        alignment = self.alignment

        last_data = Signal(32, reset_less=True)
        last_ctrl = Signal(4,  reset_less=True)

        # Register last data/ctrl
        self.sync += [
            last_data.eq(sink.data),
            last_ctrl.eq(sink.ctrl)
        ]

        # Alignment detection. Updates are held once ILAS reception has started: the position is
        # then locked by the first /R/, and a spurious decode hit during ILAS/DATA must not be
        # allowed to permanently byte-rotate the lane.
        detected       = Signal(2)
        detected_valid = Signal()
        for i in range(4):
            self.comb += [
                If(sink.ctrl[i] & (sink.data[8*i:8*(i+1)] == control_characters["R"]),
                    detected_valid.eq(1),
                    detected.eq(i),
                )
            ]
        self.sync += [
            self.realign.eq(0),
            If(detected_valid,
                If(~self.hold,
                    alignment.eq(detected)
                ),
                If(detected != alignment,
                    self.realign.eq(1)
                ),
            )
        ]

        # Data selection
        data = Cat(last_data, sink.data)
        ctrl = Cat(last_ctrl, sink.ctrl)
        cases = {}
        for i in range(4):
            cases[i] = [
                source.data.eq(data[8*i:]),
                source.ctrl.eq(ctrl[i:]),
            ]
        self.comb += Case(alignment, cases)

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


# ILAS diagnostics ---------------------------------------------------------------------------------

# Per-segment (multiframe) reception state.
ILAS_DIAG_UNKNOWN  = 0b00 # No complete segment seen yet (missing segment).
ILAS_DIAG_MATCH    = 0b01 # Every word of the segment was checked against its reference.
ILAS_DIAG_MISMATCH = 0b10 # At least one word of the segment differed from its reference.
ILAS_DIAG_DATA     = 0b11 # Only ordinary words seen, the segment never completed.

# What part of the first mismatching word differed.
ILAS_PART_DATA  = 0b00 # Data octets.
ILAS_PART_CTRL  = 0b01 # Control (K) flags.
ILAS_PART_START = 0b10 # Segment start marker (/R/ in octet 0, no other K flag).
ILAS_PART_NONE  = 0b11 # No mismatch.


class ILASDiagnostics(ILAS, Module):
    """Per-lane ILAS reception diagnostics.

    A pure observer of the aligned lane word during ILAS: it keeps its own reference lookup table
    and word counter and never touches the data path or the link FSM. It records, per ILAS segment
    (the four multiframes), the reception state and the position/part of the earliest mismatch, so a
    maintenance port can attribute a difference to a specific lane, frame position and field.

    All state is held in synchronous registers with explicit defaults (no latches). Each lane owns
    one instance, so a failing or paused lane never blocks the diagnostics of the others.
    """
    def __init__(self, data_width, octets_per_frame, frames_per_multiframe, configuration_data,
                 with_counter=True, max_attempts=255):
        self.sink   = sink  = Record(link_layout(data_width))
        self.active = Signal() # High while the link FSM receives an ILAS on this lane.

        # # #

        # Reference ILAS words (independent lookup table, the checker keeps its own).
        ILAS.__init__(self, data_width, octets_per_frame, frames_per_multiframe, configuration_data,
            with_counter)

        # Per-segment (4 multiframes) reception state.
        self.segment_status = [Signal(2, reset=ILAS_DIAG_UNKNOWN) for _ in range(4)]
        # First mismatching word of each segment and the part that differed.
        self.mismatch_word = [Signal(bits_for(len(self.data_words) - 1)) for _ in range(4)]
        self.mismatch_part = [Signal(2, reset=ILAS_PART_NONE) for _ in range(4)]

        # Earliest mismatch across the whole sequence (lowest segment, then lowest word).
        self.first_mismatch_segment = Signal(2)
        self.first_mismatch_word    = Signal(bits_for(len(self.data_words) - 1))
        self.first_mismatch_part    = Signal(2, reset=ILAS_PART_NONE)

        # Training bookkeeping.
        self.epoch            = Signal(8)        # Bumped on every ILAS attempt, saturating.
        self.attempts         = Signal(8)        # ILAS attempts seen, saturating at max_attempts.
        self.exhausted        = Signal()         # Sticky: the attempt capacity has been reached.
        self.last_complete    = Signal()         # Sticky: an attempt received all four segments.
        self.last_epoch_valid = Signal()         # Sticky: the completed attempt matched fully.

        data_lut  = Memory(data_width, len(self.data_words), init=self.data_words)
        data_port = data_lut.get_port(async_read=True)
        self.specials += data_lut, data_port

        ctrl_lut  = Memory(data_width//8, len(self.ctrl_words), init=self.ctrl_words)
        ctrl_port = ctrl_lut.get_port(async_read=True)
        self.specials += ctrl_lut, ctrl_port

        nwords            = len(self.data_words)
        words_per_segment = nwords//4
        offset_bits       = bits_for(words_per_segment - 1)

        # Active edge detection and the position of the word compared this cycle. The lookup tables
        # read combinationally in this toolchain, so the LUT output and `sink` describe the same
        # cycle: while active, the word at `compare_index` on the lane is compared directly (no
        # pipeline stage, hence no extra latency and no dropped last word). `position` is the only
        # registered index; compare_index forces 0 on the first active cycle, so a retrain after a
        # stopped attempt restarts at word 0 regardless of the stale position (single driver).
        active_d      = Signal()
        active_start  = Signal()
        active_end    = Signal()
        position      = Signal(max=nwords + 1)
        compare_index = Signal(max=nwords + 1)
        segment       = Signal(2)
        offset        = Signal(offset_bits)
        first_seen    = Signal() # A first (earliest) mismatch was latched this attempt.

        self.comb += [
            active_start.eq(self.active & ~active_d),
            active_end.eq(active_d & ~self.active),
            If(active_start,
                compare_index.eq(0),
            ).Else(
                compare_index.eq(position),
            ),
            offset.eq(compare_index[0:offset_bits]),
            segment.eq(compare_index[offset_bits:]),
            data_port.adr.eq(compare_index),
            ctrl_port.adr.eq(compare_index),
        ]

        data_mismatch  = Signal()
        ctrl_mismatch  = Signal()
        start_mismatch = Signal()
        # Only the words of one ILAS belong to the comparison. active can stay high for an extra
        # cycle around the FSM transition, and user data follows the sequence; both must be ignored.
        in_window = Signal()
        self.comb += in_window.eq(self.active & (compare_index < nwords))
        self.comb += [
            # Gated by active: while idle the position is held at 0 and the lane does not carry an
            # ILAS, so the combinational comparison must not report a difference that the synchronous
            # logic could latch on the active rising edge.
            data_mismatch.eq(in_window & (sink.data != data_port.dat_r)),
            ctrl_mismatch.eq(in_window & (sink.ctrl != ctrl_port.dat_r)),
            # The first word of every segment starts with /R/ in octet 0. Only octet 0 is tested
            # here: segment 1 also carries /Q/ in octet 1, so a full-word start check would reject a
            # valid sequence. Other octets are covered by the data/ctrl LUT comparisons above.
            start_mismatch.eq(in_window & (offset == 0) &
                (~sink.ctrl[0] | (sink.data[0:8] != control_characters["R"]))),
        ]

        # Per-segment "a mismatch was already latched" flags, so only the earliest word is kept.
        segment_error = [Signal() for _ in range(4)]

        mismatch_part = Signal(2)
        self.comb += [
            If(start_mismatch,
                mismatch_part.eq(ILAS_PART_START),
            ).Elif(ctrl_mismatch,
                mismatch_part.eq(ILAS_PART_CTRL),
            ).Else(
                mismatch_part.eq(ILAS_PART_DATA),
            )
        ]
        any_mismatch = data_mismatch | ctrl_mismatch | start_mismatch

        # End of a segment: last word of the segment while still active.
        end_of_segment = Signal()
        self.comb += end_of_segment.eq(offset == (words_per_segment - 1))

        # Explicit defaults hold every register unless updated below (no latches).
        self.sync += [
            active_d.eq(self.active),
            first_seen.eq(first_seen),
            self.exhausted.eq(self.exhausted),
            self.last_complete.eq(self.last_complete),
            self.last_epoch_valid.eq(self.last_epoch_valid),
            self.epoch.eq(self.epoch),
            self.attempts.eq(self.attempts),
        ]
        for i in range(4):
            self.sync += [
                segment_error[i].eq(segment_error[i]),
                self.segment_status[i].eq(self.segment_status[i]),
                self.mismatch_word[i].eq(self.mismatch_word[i]),
                self.mismatch_part[i].eq(self.mismatch_part[i]),
            ]

        # Rising edge of active: a new ILAS attempt starts. Clear the per-attempt observation and
        # bump the bookkeeping; records of a previous (retrained) attempt are not carried over.
        self.sync += If(active_start,
            first_seen.eq(0),
            self.first_mismatch_part.eq(ILAS_PART_NONE),
            self.last_complete.eq(0),
            self.last_epoch_valid.eq(0),
            If(self.epoch != 255,
                self.epoch.eq(self.epoch + 1),
            ),
            If(self.attempts < max_attempts,
                self.attempts.eq(self.attempts + 1),
            ).Else(
                self.exhausted.eq(1),
            ),
            [seg.eq(ILAS_DIAG_UNKNOWN) for seg in self.segment_status],
            [err.eq(0) for err in segment_error],
            [part.eq(ILAS_PART_NONE) for part in self.mismatch_part],
        )

        # While inside the ILAS window: compare the word at compare_index, latch the earliest
        # mismatch, close each segment at its last word and advance the index. Words past the
        # sequence (extra active cycle or user data) leave every register untouched.
        self.sync += If(in_window,
            If(any_mismatch & ~first_seen,
                first_seen.eq(1),
                self.first_mismatch_segment.eq(segment),
                self.first_mismatch_word.eq(compare_index),
                self.first_mismatch_part.eq(mismatch_part),
            ),
            # Single driver for the registered index: 0 on the first window cycle, then advance.
            If(active_start,
                position.eq(1),
            ).Else(
                position.eq(compare_index + 1),
            ),
        )
        for i in range(4):
            self.sync += If(in_window & (segment == i),
                If(any_mismatch & ~segment_error[i],
                    segment_error[i].eq(1),
                    self.mismatch_word[i].eq(compare_index),
                    self.mismatch_part[i].eq(mismatch_part),
                    self.segment_status[i].eq(ILAS_DIAG_MISMATCH),
                ),
                If(end_of_segment,
                    If(segment_error[i] | any_mismatch,
                        self.segment_status[i].eq(ILAS_DIAG_MISMATCH),
                    ).Else(
                        self.segment_status[i].eq(ILAS_DIAG_MATCH),
                    ),
                ),
            )

        # Falling edge of active: the attempt stopped. All four segments closed means the complete
        # ILAS was observed and checked; a segment still UNKNOWN only saw ordinary words.
        complete = Signal()
        all_match = [s == ILAS_DIAG_MATCH for s in self.segment_status]
        self.comb += complete.eq(all_match[0] & all_match[1] & all_match[2] & all_match[3])
        self.sync += If(active_end,
            self.last_complete.eq(complete),
            self.last_epoch_valid.eq(complete),
            [If(self.segment_status[i] == ILAS_DIAG_UNKNOWN,
                    self.segment_status[i].eq(ILAS_DIAG_DATA)
                ) for i in range(4)],
        )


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

        # Per-lane ILAS diagnostics: a pure observer of the aligned word during ILAS, independent of
        # the checker (it runs even when ilas_check is disabled) and of the data path/FSM decision.
        ilas_diag = ILASDiagnostics(data_width,
            jesd_settings.octets_per_lane,
            jesd_settings.transport.k,
            jesd_settings.get_configuration_data(n))
        self.submodules.ilas_diag = ilas_diag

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
            ilas_diag.sink.eq(aligner.source),
            datapath.sink.eq(aligner.source),
            self.alignment.eq(aligner.alignment),
            self.realign.eq(aligner.realign),
        ]

        # FSM
        self.submodules.fsm = fsm = FSM(reset_state="RECEIVE-CGS")
        # The /R/ word that opens the ILAS arrives one cycle before the FSM enters RECEIVE-ILAS (it
        # is what moves ASSERT-SYNC to RECEIVE-ILAS), so observation starts on it and runs for the
        # whole RECEIVE-ILAS. The diagnostics themselves only compare the first ILAS word count, so
        # user data after the sequence is never checked against the lookup table.
        self.comb += ilas_diag.active.eq(
            fsm.ongoing("RECEIVE-ILAS") | (fsm.ongoing("ASSERT-SYNC") & ilas.start.valid))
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
