"""Convert the default frame synchronizer configuration to Verilog."""

from pathlib import Path

from myhdl import ResetSignal, Signal, intbv

from frame_sync import SEARCH, frame_sync


def convert(path=None, name="frame_sync", **params):
    if path is None:
        path = Path(__file__).resolve().parent
    params.setdefault("frame_len", 8)
    params.setdefault("phase_window", 1)
    params.setdefault("acquire_frames", 2)
    params.setdefault("holdover_frames", 2)

    clk = Signal(bool(0))
    reset_n = ResetSignal(0, active=0, isasync=False)
    start_pulse = Signal(bool(0))
    frame_pos = Signal(intbv(0, min=0, max=params["frame_len"]))
    sync_state = Signal(intbv(SEARCH, min=0, max=4))
    lock_event = Signal(bool(0))
    loss_event = Signal(bool(0))
    dut = frame_sync(
        clk,
        reset_n,
        start_pulse,
        frame_pos,
        sync_state,
        lock_event,
        loss_event,
        **params,
    )
    dut.convert(hdl="Verilog", path=str(path), name=name)
    output = Path(path) / ("%s.v" % name)
    lines = [line.rstrip() for line in output.read_text(encoding="utf-8").splitlines()]
    if lines and lines[0].startswith("// File:"):
        lines[0] = "// File: %s.v" % name
        output.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return output


if __name__ == "__main__":
    print(convert())
