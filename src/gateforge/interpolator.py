"""
Linear interpolation between two signed control-point values.

The block maps an unsigned position on a normalized scale ``[0, 2**POS_BITS)`` onto a straight
line between two signed endpoints::

    y(pos) = endpoint0 + (endpoint1 - endpoint0) * pos / 2**POS_BITS

The result is rounded to nearest with ties rounded to even, so traversing the same segment in the
opposite direction reaches the same value at the corresponding position. Positions at either scale
boundary are held exactly at the corresponding endpoint and flagged. A three-stage pipeline accepts
one sample per clock cycle and returns every result with a fixed three-cycle latency. Each stage
honors the same clock enable, so pausing the downstream consumer freezes all in-flight samples
together with their boundary attribution.
"""

from typing import Optional

from gateforge.concepts import Interface
from gateforge.core import Dimensions, InputNet, OutputNet, Reg, Wire
from gateforge.dsl import _else, _if, always, call, concat, const, namespace, reg, wire


class LinearInterpolator:
    """
    Parametric signed linear interpolator.

    :param valueBits: Width of the signed endpoint and output values.
    :param posBits: Width of the unsigned fractional position, full scale is ``2**posBits``.
    :param prefix: Name prefix for the generated nets.
    """

    class _Interface(Interface["_Interface"]):
        clk: InputNet[Wire]
        rst: InputNet[Wire]
        enable: InputNet[Wire]
        validIn: InputNet[Wire]
        endpoint0: InputNet[Reg]
        endpoint1: InputNet[Reg]
        position: InputNet[Reg]
        validOut: OutputNet[Reg]
        boundary: OutputNet[Reg]
        result: OutputNet[Reg]


    iface: _Interface


    def __init__(self, valueBits: int = 16, posBits: int = 10, prefix: str = "Interpolator"):
        if valueBits < 2 or posBits < 1:
            raise ValueError("valueBits must be >= 2 and posBits must be >= 1")
        self.valueBits = valueBits
        self.posBits = posBits
        # One extra sign bit keeps the endpoint difference in range.
        self.workBits = valueBits + 1
        # Full fixed-point numerator width. The base occupies the upper work-width bits with its
        # sign replicated, and pb zero fraction bits fill the low part; no information is lost.
        self.numBits = self.workBits + posBits
        self.prefix = prefix

        with namespace(prefix):
            self.iface = LinearInterpolator._Interface.Create(
                clk=wire("CLK").input,
                rst=wire("RST").input,
                enable=wire("EN").input,
                validIn=wire("VALID_IN").input,
                endpoint0=reg("ENDPOINT0", valueBits).input,
                endpoint1=reg("ENDPOINT1", valueBits).input,
                position=reg("POSITION", posBits).input,
                validOut=reg("VALID_OUT").output,
                boundary=reg("BOUNDARY").output,
                result=reg("RESULT", valueBits).output)


    def _SignExtend(self, value):
        """Replicate the sign bit once to widen a signed endpoint to the working width."""
        return concat(value[self.valueBits - 1], value)


    def __call__(self):

        vb = self.valueBits
        pb = self.posBits
        wb = self.workBits
        nb = self.numBits

        with namespace(self.prefix):

            # Stage 1 registers: boundary detection, clamped position and signed slope/base.
            boundaryS1 = reg("boundary_s1")
            highS1 = reg("high_s1")
            baseS1 = reg("base_s1", wb)
            end1S1 = reg("end1_s1", wb)
            slopeS1 = reg("slope_s1", wb)
            posS1 = reg("position_s1", pb)
            validS1 = reg("valid_s1")

            # Stage 2 registers: full-width fixed-point product and its bookkeeping.
            productS2 = reg("product_s2", nb)
            baseS2 = reg("base_s2", wb)
            end1S2 = reg("end1_s2", wb)
            highS2 = reg("high_s2")
            boundaryS2 = reg("boundary_s2")
            validS2 = reg("valid_s2")

            # Stage 3 combinational rounding logic, expressed as named wires for clean synthesis.
            baseScaledW = wire("base_scaled_w", nb)
            numeratorW = wire("numerator_w", nb)
            floorW = wire("floor_w", wb)
            guardW = wire("guard_w")
            stickyW = wire("sticky_w")
            roundUpW = wire("round_up_w")
            roundedW = wire("rounded_w", wb)
            resultW = wire("result_w", wb)

            baseScaledW <<= concat(baseS2, const(0, pb))
            numeratorW <<= productS2 + baseScaledW
            floorW <<= numeratorW.sra(pb)[wb - 1:0]
            guardW <<= numeratorW[pb - 1]
            if pb > 1:
                stickyW <<= numeratorW[pb - 2:0].reduce_or
            else:
                stickyW <<= const(0)
            # Round to nearest, ties to even. A set guard rounds up unless it is an exact
            # half-step tie whose floored neighbor is already even.
            roundUpW <<= guardW & (stickyW != 0).cond(1, floorW[0])
            roundedW <<= roundUpW.cond(floorW + 1, floorW)
            # Boundary samples are held exactly at the upper endpoint; lower boundary already
            # collapses through the zero-clamped position.
            resultW <<= highS2.cond(end1S2, roundedW)

            zero = const(0, pb)
            maxPosition = const((1 << pb) - 1, pb)

            boundaryInput = (self.iface.position == zero) | (self.iface.position == maxPosition)

            with always(self.iface.clk.posedge):
                with _if(self.iface.rst):
                    validS1 <<= 0
                    boundaryS1 <<= 0
                    highS1 <<= 0
                with _else():
                    with _if(self.iface.enable):
                        validS1 <<= self.iface.validIn
                        boundaryS1 <<= boundaryInput
                        highS1 <<= self.iface.position == maxPosition

                        end0 = self._SignExtend(self.iface.endpoint0)
                        end1 = self._SignExtend(self.iface.endpoint1)
                        baseS1 <<= end0
                        end1S1 <<= end1
                        slopeS1 <<= end1 - end0
                        # Clamp the lower boundary so its interpolation collapses to endpoint0.
                        with _if(self.iface.position == zero):
                            posS1 <<= zero
                        with _else():
                            posS1 <<= self.iface.position


            with always(self.iface.clk.posedge):
                with _if(self.iface.rst):
                    validS2 <<= 0
                    boundaryS2 <<= 0
                    highS2 <<= 0
                with _else():
                    with _if(self.iface.enable):
                        validS2 <<= validS1
                        boundaryS2 <<= boundaryS1
                        baseS2 <<= baseS1
                        end1S2 <<= end1S1
                        highS2 <<= highS1
                        # Signed slope times unsigned position, kept at the full numerator width.
                        productS2 <<= call("$signed", slopeS1, dims=Dimensions.Vector(wb)) * \
                                      posS1


            with always(self.iface.clk.posedge):
                with _if(self.iface.rst):
                    self.iface.validOut <<= 0
                    self.iface.boundary <<= 0
                    self.iface.result <<= 0
                with _else():
                    with _if(self.iface.enable):
                        self.iface.validOut <<= validS2
                        self.iface.boundary <<= boundaryS2
                        self.iface.result <<= resultW[vb - 1:0]


def InterpolatorModule(valueBits: int = 16, posBits: int = 10,
                       moduleName: Optional[str] = None):
    """Top-level module factory exposing the interpolator on external ports."""

    def Build():
        interpolator = LinearInterpolator(valueBits=valueBits, posBits=posBits)
        iface = interpolator.iface
        iface.external.Assign(
            clk=wire("CLK").input.port,
            rst=wire("RST").input.port,
            enable=wire("EN").input.port,
            validIn=wire("VALID_IN").input.port,
            endpoint0=reg("ENDPOINT0", valueBits).input.port,
            endpoint1=reg("ENDPOINT1", valueBits).input.port,
            position=reg("POSITION", posBits).input.port,
            validOut=reg("VALID_OUT").output.port,
            boundary=reg("BOUNDARY").output.port,
            result=reg("RESULT", valueBits).output.port)
        interpolator()


    if moduleName is not None:
        Build.__name__ = moduleName
    else:
        Build.__name__ = "InterpolatorModule"
    return Build
