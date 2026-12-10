#
# This file is part of LiteJESD204
#
# Copyright (c) 2016-2019 Florent Kermarrec <florent@enjoy-digital.fr>
# SPDX-License-Identifier: BSD-2-Clause

from math import ceil

from migen import *

from litex.gen import *


def seed_to_data(seed, random=True):
    return ((seed + 1)*0x31415979 + 1) & 0xffff if random else seed

def check_converter_data_width(jesd_settings, converter_data_width):
    n = jesd_settings.phy.n
    assert (converter_data_width >= n) and (converter_data_width % n == 0), \
        f"converter_data_width ({converter_data_width}) must be a non-zero multiple of N ({n})."

def lane_data_width_error(jesd_settings, converter_data_width, lane_data_width, required):
    # converter_data_width giving the required lane width: samples_per_clock*N with
    # samples_per_clock = required*L/(N'*M).
    ps                = jesd_settings.phy
    samples_per_clock = (required*ps.l)/(ps.np*ps.m)
    return (f"converter_data_width ({converter_data_width}) gives {lane_data_width}-bit lanes, "
            f"the core needs {required}-bit lanes (converter_data_width = {samples_per_clock*ps.n:g} "
            f"with L={ps.l}, M={ps.m}, N={ps.n}, N'={ps.np}).")


def tail_layout(jesd_settings):
    """Return the N'-bit word tail layout.

    A word is ordered, from most significant to least significant, as the N conversion bits,
    the CS control bits and the remaining tail padding. Configurations that advertise CS larger
    than the N' - N tail have no physical control field in this transport implementation; they
    keep the historical sample-only mapping.
    """
    tail_bits = jesd_settings.phy.np - jesd_settings.phy.n
    control_bits = min(jesd_settings.transport.cs, tail_bits)
    padding_bits = tail_bits - control_bits
    return tail_bits, control_bits, padding_bits

# Transport TX -------------------------------------------------------------------------------------

class LiteJESD204BTransportTX(Module):
    """Transport TX layer
    inputs:
    - jesd_settings:        JESD204B settings
    - converter_data_width: Converters' data width
    cf section 5.1.3
    """
    def __init__(self, jesd_settings, converter_data_width):
        check_converter_data_width(jesd_settings, converter_data_width)

        # Compute parameters
        samples_per_clock = converter_data_width//jesd_settings.phy.n
        samples_per_frame = jesd_settings.transport.s
        tail_bits, control_bits, padding_bits = tail_layout(jesd_settings)
        lane_data_width   = (samples_per_clock*
                             jesd_settings.phy.np*
                             jesd_settings.nconverters)//jesd_settings.nlanes
        self.tail_bits_per_sample     = tail_bits
        self.control_bits_per_sample  = control_bits
        self.padding_bits_per_sample  = padding_bits
        self.control_data_width       = samples_per_clock*control_bits

        # Endpoints
        self.sink = Record([("converter"+str(i), converter_data_width)
            for i in range(jesd_settings.nconverters)])
        self.source = Record([("lane"+str(i), lane_data_width)
            for i in range(jesd_settings.nlanes)])
        self.control_present = Signal()
        self.control_valid = Signal()
        self.comb += [
            self.control_present.eq(int(control_bits > 0)),
            self.control_valid.eq(int(control_bits > 0)),
        ]
        if control_bits:
            control_data_width = samples_per_clock*control_bits
            self.control = Record([("converter"+str(i), control_data_width)
                for i in range(jesd_settings.nconverters)])

        # # #

        current_sample = 0
        current_octet  = 0
        while current_sample < samples_per_clock:
            # Frame's samples
            frame_samples = []
            frame_controls = []
            for j in range(jesd_settings.nconverters):
                for i in range(samples_per_frame):
                    converter_data = getattr(self.sink, "converter"+str(j))
                    sample = Signal(jesd_settings.phy.n)
                    self.comb += sample.eq(
                        converter_data[(current_sample+i)*jesd_settings.phy.n:
                        (current_sample+i+1)*jesd_settings.phy.n])
                    frame_samples.append(sample)
                    if control_bits:
                        control_data = getattr(self.control, "converter"+str(j))
                        control = Signal(control_bits)
                        self.comb += control.eq(
                            control_data[(current_sample+i)*control_bits:
                            (current_sample+i+1)*control_bits])
                        frame_controls.append(control)

            # Frame's words: N sample bits at the top, then CS control bits and tail padding.
            if control_bits:
                frame_words = [
                    (sample << (control_bits + padding_bits)) |
                    (control << padding_bits)
                    for sample, control in zip(frame_samples, frame_controls)
                ]
            else:
                frame_words = [sample << tail_bits for sample in frame_samples]

            # Frame's nibbles
            frame_nibbles = []
            for word in frame_words:
                for i in reversed(range(jesd_settings.nibbles_per_word)):
                    nibble = Signal(4)
                    self.comb += nibble.eq(word[4*i:4*(i+1)])
                    frame_nibbles.append(nibble)

            # Frame's octets
            frame_octets = []
            for i in range(len(frame_nibbles)//2):
                octet = Signal(8)
                self.comb += octet.eq(Cat(frame_nibbles[2*i+1],
                                          frame_nibbles[2*i]))
                frame_octets.append(octet)

            # Lanes' octets for a frame
            for i in range(jesd_settings.nlanes):
                frame_lane_octets = frame_octets[
                    i*jesd_settings.octets_per_lane:
                    (i+1)*jesd_settings.octets_per_lane]
                lane_data = getattr(self.source, "lane"+str(i))
                for j, octet in enumerate(frame_lane_octets):
                    self.comb += lane_data[
                        8*(current_octet+j):
                        8*(current_octet+j+1)].eq(octet)

            current_sample += samples_per_frame
            current_octet += jesd_settings.octets_per_lane

# Transport RX -------------------------------------------------------------------------------------

class LiteJESD204BTransportRX(Module):
    """Transport RX layer
    inputs:
    - jesd_settings:        JESD204B settings
    - converter_data_width: Converters' data width
    cf section 5.1.3
    """
    def __init__(self, jesd_settings, converter_data_width):
        check_converter_data_width(jesd_settings, converter_data_width)

        # Compute parameters
        samples_per_clock = converter_data_width//jesd_settings.phy.n
        samples_per_frame = jesd_settings.transport.s
        tail_bits, control_bits, padding_bits = tail_layout(jesd_settings)
        lane_data_width   = (samples_per_clock*
                             jesd_settings.phy.np*
                             jesd_settings.nconverters)//jesd_settings.nlanes
        self.tail_bits_per_sample     = tail_bits
        self.control_bits_per_sample  = control_bits
        self.padding_bits_per_sample  = padding_bits
        self.control_data_width       = samples_per_clock*control_bits

        # Endpoints
        self.sink = Record([("lane"+str(i), lane_data_width)
            for i in range(jesd_settings.nlanes)])
        self.source = Record([("converter"+str(i), converter_data_width)
            for i in range(jesd_settings.nconverters)])
        self.control_present = Signal()
        self.control_valid = Signal()
        self.comb += [
            self.control_present.eq(int(control_bits > 0)),
            self.control_valid.eq(int(control_bits > 0)),
        ]
        if control_bits:
            control_data_width = samples_per_clock*control_bits
            self.control = Record([("converter"+str(i), control_data_width)
                for i in range(jesd_settings.nconverters)])

        # # #

        current_sample = 0
        current_octet = 0
        while current_sample < samples_per_clock:
            # Frame's octets
            frame_octets = []
            for i in range(jesd_settings.nlanes):
                frame_lane_octets = []
                lane_data = getattr(self.sink, "lane"+str(i))
                for j in range(jesd_settings.octets_per_lane):
                    frame_lane_octets.append(lane_data[
                        8*(current_octet+j):
                        8*(current_octet+j+1)])
                frame_octets += frame_lane_octets

            # Frame's nibbles
            frame_nibbles = []
            for octet in frame_octets:
                for j in reversed(range(2)):
                    frame_nibbles.append(octet[4*j:4*(j+1)])

            # Frame's words
            frame_words = []
            for j in range(jesd_settings.nconverters):
                for i in range(samples_per_frame):
                    word = Signal(jesd_settings.nibbles_per_word*4)
                    for k in range(jesd_settings.nibbles_per_word):
                        self.comb += word[4*k:4*(k+1)].eq(frame_nibbles.pop())
                    frame_words.append(word)

            # Frame's samples and per-sample CS control fields. The remaining low bits are tail
            # padding and are intentionally discarded.
            frame_samples = [word[tail_bits:] for word in frame_words]
            frame_controls = []
            if control_bits:
                frame_controls = [
                    word[padding_bits:padding_bits+control_bits]
                    for word in frame_words
                ]

            # Converters' samples for a frame
            for j in range(jesd_settings.nconverters):
                for i in range(samples_per_frame):
                    converter_data = getattr(self.source, "converter"+str(j))
                    self.comb += converter_data[
                        (current_sample+i)*jesd_settings.phy.n:
                        (current_sample+i+1)*jesd_settings.phy.n].eq(frame_samples.pop())
                    if control_bits:
                        control_data = getattr(self.control, "converter"+str(j))
                        self.comb += control_data[
                            (current_sample+i)*control_bits:
                            (current_sample+i+1)*control_bits].eq(frame_controls.pop())

            current_sample += samples_per_frame
            current_octet  += jesd_settings.octets_per_lane


class LiteJESD204BControlSampleRX(Module):
    """Paired sample/control reports with independent per-converter acknowledgement.

    The transport decoder is combinational. This optional one-cycle holding stage captures the
    complete converter beat (all samples of one link clock together with their CS fields). A
    held report remains readable until that converter's ``ack`` is asserted; a new beat cannot
    overwrite an unacknowledged report. Each converter has its own ``valid``/``ack``/``ready``
    state, so acknowledging one converter never clears or changes another converter's report.
    Continuous input with acknowledgements every cycle is accepted at every link clock, adding
    one registered cycle of steady-state latency.
    """
    def __init__(self, jesd_settings, converter_data_width):
        self.transport = LiteJESD204BTransportRX(jesd_settings, converter_data_width)
        self.submodules.transport = self.transport
        self.sink = self.transport.sink
        self.control_present = self.transport.control_present
        self.input_valid = Signal(reset=1)
        self.reset = Signal()

        samples_per_clock = converter_data_width//jesd_settings.phy.n
        _, control_bits, _ = tail_layout(jesd_settings)
        control_data_width = samples_per_clock*control_bits

        self.source = Record([("converter"+str(i), converter_data_width)
            for i in range(jesd_settings.nconverters)])
        self.valid = Record([("converter"+str(i), 1)
            for i in range(jesd_settings.nconverters)])
        self.ready = Record([("converter"+str(i), 1)
            for i in range(jesd_settings.nconverters)])
        self.ack = Record([("converter"+str(i), 1)
            for i in range(jesd_settings.nconverters)])
        # Registered per-report presence: 0 for a configuration without CS fields, 1 for a real
        # CS field even when all control bits are zero.
        self.control_valid = Record([("converter"+str(i), 1)
            for i in range(jesd_settings.nconverters)])
        # Metadata of the report immediately before the current held report. This stays readable
        # when the next sample is reported and distinguishes "no CS field" from a real zero CS.
        self.previous_control_valid = Record([("converter"+str(i), 1)
            for i in range(jesd_settings.nconverters)])
        self.last_control_valid = self.previous_control_valid
        if control_bits:
            self.control = Record([("converter"+str(i), control_data_width)
                for i in range(jesd_settings.nconverters)])
            self.previous_control = Record([("converter"+str(i), control_data_width)
                for i in range(jesd_settings.nconverters)])
            self.last_control = self.previous_control

        for converter in range(jesd_settings.nconverters):
            name = "converter"+str(converter)
            data_in      = getattr(self.transport.source, name)
            data_out     = getattr(self.source, name)
            valid_out    = getattr(self.valid, name)
            ready_out    = getattr(self.ready, name)
            ack_in       = getattr(self.ack, name)
            present_out  = getattr(self.control_valid, name)
            previous_present_out = getattr(self.previous_control_valid, name)

            accept = Signal()
            self.comb += [
                accept.eq(self.input_valid & (~valid_out | ack_in)),
                ready_out.eq(~valid_out | ack_in),
            ]
            if control_bits:
                control_in  = getattr(self.transport.control, name)
                control_out = getattr(self.control, name)
                previous_control_out = getattr(self.previous_control, name)
                report_load = [
                    data_out.eq(data_in),
                    control_out.eq(control_in),
                    present_out.eq(self.control_present),
                    valid_out.eq(1),
                    previous_control_out.eq(control_out),
                    previous_present_out.eq(present_out),
                ]
            else:
                report_load = [
                    data_out.eq(data_in),
                    present_out.eq(0),
                    valid_out.eq(1),
                    previous_present_out.eq(present_out),
                ]
            reset_statements = [
                valid_out.eq(0),
                data_out.eq(0),
                present_out.eq(0),
                previous_present_out.eq(0),
            ]
            if control_bits:
                reset_statements.extend([
                    control_out.eq(0),
                    previous_control_out.eq(0),
                ])
            self.sync += If(self.reset,
                reset_statements
            ).Elif(accept,
                report_load
            ).Elif(valid_out & ack_in,
                valid_out.eq(0)
            )

# STPL Generator (TX) ------------------------------------------------------------------------------

class LiteJESD204BSTPLGenerator(Module):
    """Simple Transport Layer Pattern Generator
    cf section 5.1.6.2
    """
    def __init__(self, jesd_settings, converter_data_width, random=True):
        self.source = Record([("converter"+str(i), converter_data_width)
            for i in range(jesd_settings.nconverters)])
        self.errors = Signal(32) # unused

        # # #

        samples_per_clock = converter_data_width//jesd_settings.phy.n
        samples_per_frame = jesd_settings.transport.s

        for i in range(jesd_settings.nconverters):
            converter = getattr(self.source, "converter"+str(i))
            for j in range(samples_per_clock):
                data = seed_to_data((i << 8) | j%samples_per_frame, random) & (2**jesd_settings.phy.n - 1)
                self.comb += converter[j*jesd_settings.phy.n:
                                       (j+1)*jesd_settings.phy.n].eq(data)

# STPL Checker (RX) --------------------------------------------------------------------------------

class LiteJESD204BSTPLChecker(Module):
    """Simple Transport Layer Pattern Checker
    cf section 5.1.6.2
    errors: number of link clocks with at least one mismatching sample, counted while enable is
    set, cleared by clear.
    """
    def __init__(self, jesd_settings, converter_data_width, random=True):
        self.sink = Record([("converter"+str(i), converter_data_width)
            for i in range(jesd_settings.nconverters)])
        self.enable = Signal(reset=1) # Input:  Error counting enable.
        self.clear  = Signal()        # Input:  Error count clear.
        self.errors = Signal(32)      # Output: Error count.

        # # #

        samples_per_clock = converter_data_width//jesd_settings.phy.n
        samples_per_frame = jesd_settings.transport.s

        # Per-sample mismatches.
        mismatches = []
        for i in range(jesd_settings.nconverters):
            converter = getattr(self.sink, "converter"+str(i))
            for j in range(samples_per_clock):
                data     = seed_to_data((i << 8) | j%samples_per_frame, random) & (2**jesd_settings.phy.n - 1)
                mismatch = Signal()
                self.comb += mismatch.eq(converter[j*jesd_settings.phy.n:(j+1)*jesd_settings.phy.n] != data)
                mismatches.append(mismatch)

        # Error count (link clocks with at least one mismatching sample).
        self.sync += [
            If(self.clear,
                self.errors.eq(0)
            ).Elif(self.enable & Reduce("OR", mismatches),
                self.errors.eq(self.errors + 1)
            )
        ]
