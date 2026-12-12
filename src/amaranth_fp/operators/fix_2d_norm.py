"""Backward-compatible fixed-point 2-D norm operator.

``Fix2DNorm`` is the original class name used by the repository and by the
task's focused probe.  Its datapath is the exact rounded, saturating,
ready/valid streaming magnitude implemented in
:class:`amaranth_fp.operators.fix_2d_magnitude.Fix2DMagnitude`.

The legacy ``x``/``y``/``o`` ports remain available.  When a legacy testbench
only drives ``x`` and ``y`` and waits ``latency`` cycles, the compatibility
defaults accept the presented pair and always accept the result.  New
streaming designs can drive ``in_valid``/``out_ready`` and observe
``out_valid``, ``magnitude`` (mirrored by the legacy ``o`` port), and
``overflow``.
"""
from __future__ import annotations

from amaranth import Signal, unsigned

from .fix_2d_magnitude import Fix2DMagnitude

__all__ = ["Fix2DNorm"]


class Fix2DNorm(Fix2DMagnitude):
    """Signed fixed-point 2-D Euclidean norm with legacy ``o`` output.

    Parameters match the historical API:

    ``Fix2DNorm(msb_in, lsb_in=0)`` where the component width is
    ``msb_in - lsb_in + 1``.  The result uses the same raw LSB scale as the
    inputs and is rounded half up.  ``overflow`` is asserted when the exact
    rounded magnitude exceeds the largest positive signed output value; ``o``
    is then saturated to that maximum instead of wrapping.
    """

    def __init__(self, msb_in: int, lsb_in: int = 0) -> None:
        super().__init__(msb_in, lsb_in, legacy_free_run=True)
        # Historical output port.  It is a distinct top-level port named ``o``;
        # the combinational assignment is optimized into the same result net.
        self.o = Signal(unsigned(self.width), name="o")

    def elaborate(self, platform):
        m = super().elaborate(platform)
        m.d.comb += self.o.eq(self.magnitude)
        return m
