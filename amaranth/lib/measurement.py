"""Retained-statistics measurement pipeline.

This module implements a small measurement chain with two independently
observable kinds of state:

* a two-stage, full-throughput pipeline holding the short-lived sample at the
  normal output; and
* reset-less counters recording accepted and acknowledged measurements.

A reset or flush requested for the short-lived output only clears the pipeline
stages.  The statistics have separate clear controls and are marked
``reset_less``, so a reset of the containing clock domain does not discard
already established counts.  Pausing freezes every register without changing
either the visible output or the counters.

The default interface uses ``valid``/``ready``-style handshaking.  The output
acknowledge signal has an initial value of one, so a bench that does not drive
it receives the legacy every-cycle behavior.  The first sample accepted after
a pipeline clear reaches ``output_data`` two clock edges later.
"""

from .. import *
from . import stream


__all__ = ["Measurement", "MeasurementModule", "MeasurementUnit"]


class Measurement(Elaboratable):
    """Two-stage measurement pipeline with retained statistics.

    Parameters
    ----------
    width : int
        Width of each measurement payload.  The first positional argument is
        also accepted as ``data_width``.
    count_width : int
        Width of the retained counters.
    data_width : int, optional
        Explicit payload width; overrides ``width``.
    stats_width : int, optional
        Explicit counter width; overrides ``count_width``.
    domain : str
        Clock domain used by the pipeline and counters.
    reset_less_statistics : bool
        Mark the retained counters as reset-less.  This is the intended
        configuration for a reset that only clears short-lived output.
    reset_less_domain : bool
        Create the named clock domain without a reset signal.  In this
        configuration the explicit ``reset``/``clear`` input is the authority
        that empties the transient pipeline.
    async_reset : bool
        Create the clock domain with an asynchronously asserted reset when
        ``True``; the default is a synchronous reset.
    """

    def __init__(self, width=8, count_width=32, *, data_width=None,
                 stats_width=None, domain="sync",
                 reset_less_statistics=True, reset_less_domain=False,
                 async_reset=False,
                 **_compatibility_options):
        if data_width is None:
            data_width = width
        if stats_width is None:
            stats_width = count_width
        if not isinstance(data_width, int) or data_width <= 0:
            raise TypeError("measurement data width must be a positive integer")
        if not isinstance(stats_width, int) or stats_width <= 0:
            raise TypeError("measurement counter width must be a positive integer")

        self.data_width = data_width
        self.count_width = stats_width
        self.domain = domain
        self.reset_less_statistics = bool(reset_less_statistics)
        self.clock_domain = ClockDomain(
            domain, reset_less=reset_less_domain, async_reset=async_reset)
        self.domain_reset = self.clock_domain.rst

        self.enable = Signal(init=1, name="measurement_enable")
        self.pause = Signal(name="measurement_pause")
        self.reset = Signal(name="measurement_reset")
        self.clear_statistics = Signal(name="measurement_clear_statistics")

        self.input_valid = Signal(name="measurement_input_valid")
        self.input_data = Signal(data_width, name="measurement_input_data")
        self.input_ready = Signal(name="measurement_input_ready")

        self.output_valid = Signal(name="measurement_output_valid")
        self.output_data = Signal(data_width, name="measurement_output_data")
        self.output_ack = Signal(init=1, name="measurement_output_ack")

        self.count = Signal(stats_width, init=0,
                            reset_less=reset_less_statistics,
                            name="measurement_count")
        self.accepted_count = Signal(stats_width, init=0,
                                     reset_less=reset_less_statistics,
                                     name="measurement_accepted_count")
        self.published_count = Signal(stats_width, init=0,
                                       reset_less=reset_less_statistics,
                                       name="measurement_published_count")

        self.stage1_valid = Signal(name="measurement_stage1_valid")
        self.stage1_data = Signal(data_width, name="measurement_stage1_data")

        self._alias(self.enable, "en", "run_enable")
        self._alias(self.pause, "paused", "pause_request")
        self._alias(self.reset, "rst", "clear", "clear_output", "flush",
                    "reset_output", "clear_pipeline")
        self._alias(self.clear_statistics, "clear_count", "clear_stats",
                    "clear_counters", "reset_statistics")

        self._alias(self.input_valid, "valid_in", "i_valid", "in_valid",
                    "input_valid", "valid")
        self._alias(self.input_data, "data_in", "i_data", "in_data",
                    "input_data", "data")
        self._alias(self.input_ready, "ready_in", "i_ready", "in_ready",
                     "input_ready", "ready")

        self._alias(self.output_valid, "valid_out", "o_valid", "out_valid",
                    "output_valid", "result_valid")
        self._alias(self.output_data, "data_out", "o_data", "out_data",
                    "output_data", "result", "sample")
        self._alias(self.output_ack, "ack", "acknowledge", "out_ready",
                    "o_ready", "ready_out", "output_ready",
                    "output_acknowledge")

        self._alias(self.count, "statistics", "stats", "total",
                    "count_value", "valid_count")
        self._alias(self.accepted_count, "input_count", "received_count",
                    "accepted_total")
        self._alias(self.published_count, "ack_count", "acknowledged_count",
                    "published_total")

        self.input_stream = stream.Interface(
            stream.Signature(data_width).flip())
        self.input_stream.valid = self.input_valid
        self.input_stream.payload = self.input_data
        self.input_stream.ready = self.input_ready
        self._alias(self.input_stream, "in_stream", "i_stream", "input",
                    "rx_stream")

        self.output_stream = stream.Interface(stream.Signature(data_width))
        self.output_stream.valid = self.output_valid
        self.output_stream.payload = self.output_data
        self.output_stream.ready = self.output_ack
        self._alias(self.output_stream, "out_stream", "o_stream", "output",
                    "tx_stream")

    def _alias(self, target, *names):
        for name in names:
            setattr(self, name, target)

    def elaborate(self, platform):
        m = Module()
        m.domains += self.clock_domain
        sync = m.d[self.domain]

        running = self.enable & ~self.pause
        flush_pipeline = self.reset

        output_can_accept = ~self.output_valid | self.output_ack
        stage1_to_output = self.stage1_valid & output_can_accept
        stage1_can_accept_input = ~self.stage1_valid | stage1_to_output

        m.d.comb += self.input_ready.eq(
            running & ~flush_pipeline & stage1_can_accept_input)

        accepted = self.input_valid & self.input_ready
        output_accepted = running & self.output_valid & self.output_ack

        with m.If(self.clear_statistics):
            sync += [
                self.count.eq(0),
                self.accepted_count.eq(0),
                self.published_count.eq(0),
            ]
        with m.Else():
            with m.If(accepted):
                sync += [
                    self.count.eq(self.count + 1),
                    self.accepted_count.eq(self.accepted_count + 1),
                ]
            with m.If(output_accepted):
                sync += self.published_count.eq(self.published_count + 1)

        with m.If(flush_pipeline):
            sync += [
                self.stage1_valid.eq(0),
                self.stage1_data.eq(0),
                self.output_valid.eq(0),
                self.output_data.eq(0),
            ]
        with m.Elif(running):
            with m.If(stage1_to_output):
                sync += [
                    self.output_valid.eq(1),
                    self.output_data.eq(self.stage1_data),
                ]
            with m.Elif(output_accepted):
                sync += self.output_valid.eq(0)

            with m.If(accepted):
                sync += [
                    self.stage1_valid.eq(1),
                    self.stage1_data.eq(self.input_data),
                ]
            with m.Elif(stage1_to_output):
                sync += self.stage1_valid.eq(0)

        return m


class MeasurementModule(Measurement):
    """Compatibility name for :class:`Measurement`."""


class MeasurementUnit(Measurement):
    """Compatibility name for :class:`Measurement`."""
