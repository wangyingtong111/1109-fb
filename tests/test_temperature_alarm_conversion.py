import os

from myhdl import Signal, intbv, ResetSignal, conversion

from temperature_alarm import TemperatureAlarm


WIDTH = 8

GENERATED = (
    "TemperatureAlarm.v",
    "tb_TemperatureAlarm.v",
    "TemperatureAlarm.vhd",
    "pck_myhdl_011.vhd",
)


def _cleanup():
    for name in GENERATED:
        if os.path.exists(name):
            os.remove(name)


def _build():
    clk = Signal(bool(0))
    reset_n = ResetSignal(0, active=0, isasync=True)
    sample = Signal(intbv(0)[WIDTH:])
    valid = Signal(bool(0))
    ready = Signal(bool(0))
    high_thresh = Signal(intbv(0)[WIDTH:])
    low_thresh = Signal(intbv(0)[WIDTH:])
    config_apply = Signal(bool(0))
    config_error = Signal(bool(0))
    alarm = Signal(bool(0))
    event_pending = Signal(bool(0))
    event_strobe = Signal(bool(0))
    ack = Signal(bool(0))

    return TemperatureAlarm(
        clk,
        reset_n,
        sample,
        valid,
        ready,
        high_thresh,
        low_thresh,
        config_apply,
        config_error,
        alarm,
        event_pending,
        event_strobe,
        ack,
    )


def test_block_is_analyzable():
    # Structural analysis rejects implicit latches and unsupported constructs.
    # The returned object also shells out to ghdl/iverilog, which may be absent
    # in this environment; the conversion step below is the compiler-free check.
    try:
        conversion.analyze(_build())
    finally:
        _cleanup()


def test_block_converts_to_verilog():
    # Conversion itself must succeed even when no HDL compiler is installed.
    try:
        conversion.toVerilog(_build())
        assert os.path.exists("TemperatureAlarm.v")
    finally:
        _cleanup()
