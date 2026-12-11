#
# This file is part of LiteJESD204
#
# Copyright (c) 2026 Florent Kermarrec <florent@enjoy-digital.fr>
# SPDX-License-Identifier: BSD-2-Clause

from migen import *

from litex.soc.interconnect import stream

# Helpers ------------------------------------------------------------------------------------------

def sample_limits(width, signed=False):
    """Return the inclusive ``(minimum, maximum)`` codes of a confirmed format."""
    assert 1 <= width
    if signed:
        return -(1 << (width - 1)), (1 << (width - 1)) - 1
    return 0, (1 << width) - 1


def interpret_sample(data, width, signed=False):
    """Interpret a bus word read back from the sampling entry.

    The word is interpreted with the format confirmed for that sample (the width
    tag carried by the sample), not with the configuration currently selected:
    samples accepted before a width switch keep their own padding and sign range.

    data:   Bus word (padding bits above width are not valid data).
    width:  Confirmed sample width in bits (the sample's tag).
    signed: Interpret the width-th bit as the sign of the confirmed format.
    """
    assert 1 <= width
    data &= (1 << width) - 1
    if signed and (data & (1 << (width - 1))):
        data -= (1 << width)
    return data


# Alias used by callers that prefer a decode-style name.
decode_sample = interpret_sample

# Sample Width Switch ------------------------------------------------------------------------------

class SampleWidthSwitch(Module):
    """Runtime-switchable converter sample width adapter.

    A fixed-width sampling entry (physical line word of bus_width bits, wiring
    unchanged) serves several converter configurations (sample widths, e.g. 12
    and 16 bits, both occupying the full bus word on the line). Since the
    control side may switch the configuration while accepted samples are still
    waiting to be taken, each sample carries the format confirmed when it was
    presented:

    - converter: the actual converter the sample comes from.
    - width:     the effective word width adopted for the sample.
    - boundary:  the sample boundary marker valid at acceptance.

    On acceptance the sample is masked to its confirmed width: padding bits are
    not valid data and can not be mistaken for observed high bits; signed edges
    are later interpreted per the confirmed format (see interpret_sample).

    A sample presented but not yet accepted when the configuration switches
    (half-sample) keeps the format it was presented with -- it is never
    completed as a sample of the other configuration -- and a reset (recovery)
    drops it. With a single configuration the adapter behaves as the fixed
    format.

    Performance: with no switch, one sample per clock in every configuration;
    the first sample of a new configuration adds at most two system clocks
    (zero when the entry is not full). Extra state is one width tag per waiting
    sample: it grows only with the active width and the number of samples
    allowed to wait (depth).
    """
    def __init__(self, bus_width=16, widths=(12, 16), nconverters=1, depth=4):
        assert len(widths) >= 1
        widths = list(widths)
        assert len(set(widths)) == len(widths), f"duplicate sample widths: {widths}"
        for width in widths:
            assert 1 <= width <= bus_width, \
                f"sample width ({width}) must be within the bus width ({bus_width})."
        assert depth >= 1

        self.widths    = widths
        self.bus_width = bus_width

        config_bits    = max(1, bits_for(len(widths) - 1))
        width_bits     = max(1, bits_for(max(widths)))
        converter_bits = max(1, bits_for(nconverters - 1))

        # Control/Status.
        self.config         = Signal(config_bits)      # Input:  Selected configuration.
        self.active_width   = Signal(width_bits)       # Output: Width of the selected configuration.
        self.pending        = Signal(max=depth + 1)    # Output: Accepted, not yet taken samples.
        self.half_pending   = Signal()                 # Output: A presented sample is not accepted yet.
        self.switch_pending = Signal()                 # Output: Half-sample uses another config.

        # Endpoints (physical line word: bus_width in both directions).
        sink_layout = [
            ("data",      bus_width),
            ("converter", converter_bits),
            ("boundary",  1),
        ]
        source_layout = sink_layout + [("width", width_bits)]
        self.sink   = stream.Endpoint(sink_layout)
        self.source = stream.Endpoint(source_layout)

        # # #

        # Waiting samples (accepted, not yet taken), each with its confirmed format.
        self.submodules.fifo = fifo = stream.SyncFIFO(source_layout, depth)

        # Configuration of a presented but not yet accepted sample (half-sample):
        # latched when the presentation starts so a later switch or a recovery
        # can not re-interpret it as a completed sample of the other configuration.
        hold     = Signal()
        hold_cfg = Signal(config_bits)
        self.sync += [
            If(~self.sink.valid | self.sink.ready,
                hold.eq(0)
            ).Elif(~hold,
                hold.eq(1),
                hold_cfg.eq(self.config)
            )
        ]
        accept_cfg = Signal(config_bits)
        self.comb += accept_cfg.eq(Mux(hold, hold_cfg, self.config))

        width_table = Array(widths)
        mask_table  = Array([(1 << width) - 1 for width in widths])

        self.comb += [
            self.active_width.eq(width_table[self.config]),
            self.half_pending.eq(hold),
            self.switch_pending.eq(hold & (hold_cfg != self.config)),
            self.pending.eq(fifo.level),
        ]

        # Input: mask to the confirmed width (padding is not valid data) and tag.
        self.comb += [
            self.sink.ready.eq(fifo.sink.ready),
            fifo.sink.valid.eq(self.sink.valid),
            fifo.sink.first.eq(self.sink.first),
            fifo.sink.last.eq(self.sink.last),
            fifo.sink.data.eq(self.sink.data & mask_table[accept_cfg]),
            fifo.sink.converter.eq(self.sink.converter),
            fifo.sink.boundary.eq(self.sink.boundary),
            fifo.sink.width.eq(width_table[accept_cfg]),
        ]

        # Output: samples keep the format confirmed at acceptance.
        self.comb += fifo.source.connect(self.source)
