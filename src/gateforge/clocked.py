"""Reusable synchronous clock-enable and ready/valid building blocks.

The components in this module deliberately use only the rising edge of the
source clock.  A clock-enable is sampled by that edge; it never gates the clock
and never creates an additional sensitivity event.
"""

from typing import TypeVar

from gateforge.concepts import Bus
from gateforge.core import InputNet, OutputNet, ParseException, Reg, Wire
from gateforge.dsl import _else, _elseif, _if, always_ff, namespace, reg, wire


TRegister = TypeVar("TRegister", bound="SampleRegister")


def _CheckWidth(width: int):
    if width <= 0:
        raise ParseException(f"Register width must be positive, has {width}")


class SampleRegister:
    """Single-entry elastic register with a synchronous sample enable.

    ``enable`` permits a new sample at a rising clock edge.  A sample is
    accepted only when the current output slot is free (``valid`` is low) or
    the consumer has taken it (``ready`` is high).  While the slot is
    occupied and not ready, both ``dataOut`` and ``valid`` are held.
    """

    class _Bus(Bus["SampleRegister._Bus"]):
        clk: InputNet[Wire]
        reset: InputNet[Wire]
        enable: InputNet[Wire]
        ready: InputNet[Wire]
        dataIn: InputNet[Wire]
        dataOut: OutputNet[Reg]
        valid: OutputNet[Reg]


    width: int
    iface: _Bus


    def __init__(self, width: int, *, name: str = "SampleRegister"):
        _CheckWidth(width)
        self.width = width
        with namespace(name):
            self.iface = self._Bus.Create(
                clk=wire("clk").input,
                reset=wire("reset").input,
                enable=wire("enable").input,
                ready=wire("ready").input,
                dataIn=wire("dataIn", width).input,
                dataOut=reg("dataOut", width).output,
                valid=reg("valid").output)


    def __call__(self):
        iface = self.iface
        with always_ff(iface.clk.posedge):
            with _if(iface.reset):
                iface.dataOut <<= 0
                iface.valid <<= 0
            with _elseif(iface.valid & ~iface.ready):
                iface.dataOut <<= iface.dataOut
                iface.valid <<= iface.valid
            with _elseif(iface.enable):
                iface.dataOut <<= iface.dataIn
                iface.valid <<= 1
            with _else():
                iface.valid <<= 0


    @classmethod
    def Create(cls: type[TRegister], width: int, **kwargs) -> TRegister:
        return cls(width, **kwargs)


class DualLaneSampleRegister:
    """Two independent clock-enabled elastic registers sharing one clock.

    Lane A and lane B have separate reset, enable and ready inputs.  Pausing,
    resuming or resetting one lane never changes the state of the other lane.
    Both lanes are updated from one ``posedge clk`` event.
    """

    class _Bus(Bus["DualLaneSampleRegister._Bus"]):
        clk: InputNet[Wire]
        resetA: InputNet[Wire]
        resetB: InputNet[Wire]
        enableA: InputNet[Wire]
        enableB: InputNet[Wire]
        readyA: InputNet[Wire]
        readyB: InputNet[Wire]
        dataInA: InputNet[Wire]
        dataInB: InputNet[Wire]
        dataOutA: OutputNet[Reg]
        dataOutB: OutputNet[Reg]
        validA: OutputNet[Reg]
        validB: OutputNet[Reg]


    width: int
    iface: _Bus


    def __init__(self, width: int, *, name: str = "DualLaneSampleRegister"):
        _CheckWidth(width)
        self.width = width
        with namespace(name):
            self.iface = self._Bus.Create(
                clk=wire("clk").input,
                resetA=wire("resetA").input,
                resetB=wire("resetB").input,
                enableA=wire("enableA").input,
                enableB=wire("enableB").input,
                readyA=wire("readyA").input,
                readyB=wire("readyB").input,
                dataInA=wire("dataInA", width).input,
                dataInB=wire("dataInB", width).input,
                dataOutA=reg("dataOutA", width).output,
                dataOutB=reg("dataOutB", width).output,
                validA=reg("validA").output,
                validB=reg("validB").output)


    def __call__(self):
        iface = self.iface
        with always_ff(iface.clk.posedge):
            with _if(iface.resetA):
                iface.dataOutA <<= 0
                iface.validA <<= 0
            with _elseif(iface.validA & ~iface.readyA):
                iface.dataOutA <<= iface.dataOutA
                iface.validA <<= iface.validA
            with _elseif(iface.enableA):
                iface.dataOutA <<= iface.dataInA
                iface.validA <<= 1
            with _else():
                iface.validA <<= 0

            with _if(iface.resetB):
                iface.dataOutB <<= 0
                iface.validB <<= 0
            with _elseif(iface.validB & ~iface.readyB):
                iface.dataOutB <<= iface.dataOutB
                iface.validB <<= iface.validB
            with _elseif(iface.enableB):
                iface.dataOutB <<= iface.dataInB
                iface.validB <<= 1
            with _else():
                iface.validB <<= 0


    @classmethod
    def Create(cls, width: int, **kwargs) -> "DualLaneSampleRegister":
        return cls(width, **kwargs)


ElasticRegister = SampleRegister
ClockEnableRegister = SampleRegister
DualLaneRegister = DualLaneSampleRegister
DualLaneElasticRegister = DualLaneSampleRegister
DualLaneClockEnableRegister = DualLaneSampleRegister


def SampleRegisterModule(width: int = 8):
    _CheckWidth(width)
    component = object.__new__(SampleRegister)
    component.width = width
    component.iface = SampleRegister._Bus.Create(
        clk=wire("clk").input.port,
        reset=wire("reset").input.port,
        enable=wire("enable").input.port,
        ready=wire("ready").input.port,
        dataIn=wire("dataIn", width).input.port,
        dataOut=reg("dataOut", width).output.port,
        valid=reg("valid").output.port)
    component()
    return component


def DualLaneSampleRegisterModule(width: int = 8):
    _CheckWidth(width)
    component = object.__new__(DualLaneSampleRegister)
    component.width = width
    component.iface = DualLaneSampleRegister._Bus.Create(
        clk=wire("clk").input.port,
        resetA=wire("resetA").input.port,
        resetB=wire("resetB").input.port,
        enableA=wire("enableA").input.port,
        enableB=wire("enableB").input.port,
        readyA=wire("readyA").input.port,
        readyB=wire("readyB").input.port,
        dataInA=wire("dataInA", width).input.port,
        dataInB=wire("dataInB", width).input.port,
        dataOutA=reg("dataOutA", width).output.port,
        dataOutB=reg("dataOutB", width).output.port,
        validA=reg("validA").output.port,
        validB=reg("validB").output.port)
    component()
    return component


__all__ = [
    "SampleRegister",
    "DualLaneSampleRegister",
    "ElasticRegister",
    "ClockEnableRegister",
    "DualLaneRegister",
    "DualLaneElasticRegister",
    "DualLaneClockEnableRegister",
    "SampleRegisterModule",
    "DualLaneSampleRegisterModule",
]
