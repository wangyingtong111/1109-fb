"""Streaming floating-point to fixed-point conversion for complex values.

The real and imaginary results share a single result port: every accepted
complex input produces two beats on ``data_out`` (real first, then imaginary),
each tagged with the component it belongs to and its own overflow flag.

The two conversion pipelines run independently and are kept continuously fed
from an input FIFO, so a component still in flight is never overwritten by a
bubble.  The overflow flag of one side is never reported on the other side's
beat.  Both FIFOs are library primitives with fixed, elaboration-time depth, so
all storage is clocked (latch-free) and state does not grow with runtime.
"""
from __future__ import annotations

from amaranth import *
from amaranth.lib.fifo import SyncFIFO

from ..format import FPFormat
from ..pipelined import PipelinedComponent
from .fp2fix import FP2Fix

__all__ = ["FP2FixComplex"]


class FP2FixComplex(PipelinedComponent):
    """Complex FP-to-fixed converter with a shared, back-pressured result port.

    Parameters
    ----------
    fmt : FPFormat
        Source floating-point format (shared by both components).
    int_width : int
        Integer part width of each fixed-point component.
    frac_width : int
        Fractional part width of each fixed-point component.
    signed : bool
        Whether the fixed-point components are signed (2's complement).

    Handshake
    ---------
    An input is accepted only while both ``valid_in`` and ``ready_in`` are
    high.  Stalling ``ready_out`` holds the value and status on the shared port
    without dropping data.
    """

    def __init__(self, fmt: FPFormat, int_width: int, frac_width: int,
                 signed: bool, fifo_depth: int = 16) -> None:
        super().__init__()
        self.fmt = fmt
        self.int_width = int_width
        self.frac_width = frac_width
        self.is_signed = signed
        # Fixed at elaboration time; storage never grows with runtime.
        self.fifo_depth = fifo_depth

        fp_w = fmt.width
        fix_w = int_width + frac_width
        self.fix_width = fix_w

        # Input stream: one complex sample per beat.
        self.valid_in = Signal(name="valid_in")
        self.ready_in = Signal(name="ready_in")
        self.re_in = Signal(fp_w, name="re_in")
        self.im_in = Signal(fp_w, name="im_in")

        # Shared result stream: two beats (real, then imaginary) per sample.
        self.valid_out = Signal(name="valid_out")
        self.ready_out = Signal(name="ready_out")
        self.data_out = Signal(fix_w, name="data_out")
        # 0 selects the real component, 1 the imaginary component.
        self.component = Signal(name="component")
        # Overflow belonging to the component presented on this beat.
        self.overflow = Signal(name="overflow")

        self._conv_re = FP2Fix(fmt, int_width, frac_width, signed)
        self._conv_im = FP2Fix(fmt, int_width, frac_width, signed)
        self.latency = self._conv_re.latency

    def elaborate(self, platform) -> Module:
        m = Module()
        m.submodules.conv_re = conv_re = self._conv_re
        m.submodules.conv_im = conv_im = self._conv_im

        conv_latency = self.latency
        REAL, IMAG = 0, 1
        fp_w = self.fmt.width
        fix_w = self.fix_width

        # The input FIFO absorbs producer bursts.  The output FIFO is deep
        # enough to hold the input FIFO contents plus every pipeline stage, so
        # the converters can be launched on every cycle an input is available
        # without ever stalling (no input bubbles), even under an indefinitely
        # stalled shared output port.
        in_depth = self.fifo_depth
        out_depth = self.fifo_depth

        # ------------------------------------------------------------------
        # Input FIFO packs the two FP components of one complex sample.
        # ------------------------------------------------------------------
        in_fifo = SyncFIFO(width=2 * fp_w, depth=in_depth)
        m.submodules.in_fifo = in_fifo
        m.d.comb += [
            in_fifo.w_data.eq(Cat(self.re_in, self.im_in)),
            in_fifo.w_en.eq(self.valid_in & in_fifo.w_rdy),
            self.ready_in.eq(in_fifo.w_rdy),
        ]

        # ------------------------------------------------------------------
        # Output FIFO stores packed converted results.
        # ------------------------------------------------------------------
        out_fifo = SyncFIFO(width=2 * fix_w + 2, depth=out_depth)
        m.submodules.out_fifo = out_fifo

        # Skid stage: whenever an input word is available it is popped and
        # latched for the converters.  When the FIFO is empty the latch holds,
        # so the always-clocked converters see a continuous stream of valid
        # samples and never a zero bubble that would corrupt an in-flight word.
        launch = Signal(name="launch")
        m.d.comb += launch.eq(in_fifo.r_rdy)
        m.d.comb += in_fifo.r_en.eq(launch)
        pipe_re = Signal(fp_w, name="pipe_re")
        pipe_im = Signal(fp_w, name="pipe_im")
        with m.If(launch):
            m.d.sync += [
                pipe_re.eq(in_fifo.r_data[:fp_w]),
                pipe_im.eq(in_fifo.r_data[fp_w:]),
            ]
        m.d.comb += [
            conv_re.fp_in.eq(pipe_re),
            conv_im.fp_in.eq(pipe_im),
        ]

        # Validity chain covering the skid register plus the converter latency.
        # A launch marker reaches the output exactly when the corresponding
        # skidded sample emerges from the converters.
        chain_len = conv_latency + 1
        launch_pipe = Signal(chain_len, name="launch_pipe")
        m.d.sync += launch_pipe.eq(
            Cat(launch, launch_pipe[:chain_len - 1])
        )
        result_valid = Signal(name="result_valid")
        m.d.comb += result_valid.eq(launch_pipe[chain_len - 1])

        m.d.comb += [
            out_fifo.w_data.eq(Cat(
                conv_re.fix_out, conv_im.fix_out,
                conv_re.overflow, conv_im.overflow)),
            out_fifo.w_en.eq(result_valid),
        ]

        # ------------------------------------------------------------------
        # Output head FSM: emit each output FIFO word as two tagged beats on
        # the shared port, never reading while the port is not ready.
        # ------------------------------------------------------------------
        head_re = Signal(fix_w, name="head_re")
        head_im = Signal(fix_w, name="head_im")
        head_ovf_re = Signal(name="head_ovf_re")
        head_ovf_im = Signal(name="head_ovf_im")

        class HeadState:
            EMPTY = 0
            REAL = 1
            IMAG = 2
        head_state = Signal(2, name="head_state")

        handover = Signal(name="handover")
        m.d.comb += handover.eq(
            (head_state != HeadState.EMPTY) & self.ready_out
        )
        imag_handover = Signal(name="imag_handover")
        m.d.comb += imag_handover.eq(
            handover & (head_state == HeadState.IMAG)
        )

        load_head = Signal(name="load_head")
        m.d.comb += load_head.eq(out_fifo.r_rdy & self.ready_out & (
            (head_state == HeadState.EMPTY) | imag_handover
        ))
        m.d.comb += out_fifo.r_en.eq(load_head)

        with m.If(load_head):
            m.d.sync += [
                head_re.eq(out_fifo.r_data[:fix_w]),
                head_im.eq(out_fifo.r_data[fix_w:2 * fix_w]),
                head_ovf_re.eq(out_fifo.r_data[2 * fix_w]),
                head_ovf_im.eq(out_fifo.r_data[2 * fix_w + 1]),
                head_state.eq(HeadState.REAL),
            ]
        with m.Elif(handover & (head_state == HeadState.REAL)):
            m.d.sync += head_state.eq(HeadState.IMAG)
        with m.Elif(imag_handover):
            m.d.sync += head_state.eq(HeadState.EMPTY)

        # ------------------------------------------------------------------
        # Shared output port.
        # ------------------------------------------------------------------
        m.d.comb += [
            self.valid_out.eq(head_state != HeadState.EMPTY),
            self.component.eq(head_state == HeadState.IMAG),
        ]
        with m.If(head_state == HeadState.IMAG):
            m.d.comb += [
                self.data_out.eq(head_im),
                self.overflow.eq(head_ovf_im),
            ]
        with m.Else():
            m.d.comb += [
                self.data_out.eq(head_re),
                self.overflow.eq(head_ovf_re),
            ]

        return m
