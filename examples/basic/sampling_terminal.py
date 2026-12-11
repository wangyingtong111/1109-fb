"""Sampling terminal with eight-bit and nine-bit message variants.

The sampling terminal receives two fixed message layouts on the same stream:

* eight-bit messages declare an annotation member that has no physical width, so reading it
  back always yields zero and it occupies no storage;
* nine-bit messages carry a physically existing annotation bit, whose value may itself be
  zero.

A plain FIFO cannot distinguish a real zero annotation from an annotation that does not
exist, so both messages could be read back identically.  The ``SamplingTerminal`` records the
variant and the annotation validity state of every accepted message alongside its payload.

Running the file without arguments prints a short simulated trace; RTLIL can be emitted with::

    python examples/basic/sampling_terminal.py generate -t il
"""

from amaranth import *
from amaranth.lib import data, wiring
from amaranth.lib.sampling import (
    FrameKind, NoteStatus, SamplingTerminal,
    NARROW_FRAME_LAYOUT, WIDE_FRAME_LAYOUT,
)
from amaranth.cli import main


class SamplingTerminalDemo(wiring.Component):
    """Component exposing the sampling terminal at its own signature boundary."""

    def __init__(self):
        self.terminal = SamplingTerminal(depth=2)
        super().__init__(dict(self.terminal.signature.members))

    def elaborate(self, platform):
        m = Module()
        m.submodules.terminal = terminal = self.terminal
        wiring.connect(m, wiring.flipped(self), terminal)

        # Both fixed layouts place the five-bit payload (main) at bit zero.  The narrow
        # layout's `note` member is zero bits wide and addresses no physical storage; the wide
        # layout's `note` member is the one-bit annotation above the payload.
        assert NARROW_FRAME_LAYOUT["main"].offset == WIDE_FRAME_LAYOUT["main"].offset == 0
        assert NARROW_FRAME_LAYOUT["note"].width == 0
        assert WIDE_FRAME_LAYOUT["note"].width == 1

        # The wide view exposes the physically existing annotation bit of a nine-bit message.
        # The terminal derives the annotation status from i_kind, i_note_present and this bit
        # at admission time, so a real zero bit and a missing annotation never get conflated.
        wide_frame = data.View(WIDE_FRAME_LAYOUT, terminal.i_frame.as_value())
        assert len(wide_frame.note) == 1

        return m


_STATUS_NAMES = {
    NoteStatus.ABSENT:         "ABSENT",
    NoteStatus.DECLARED_EMPTY: "DECLARED_EMPTY",
    NoteStatus.PRESENT_ZERO:   "PRESENT_ZERO",
    NoteStatus.PRESENT_ONE:    "PRESENT_ONE",
}


if __name__ == "__main__":
    import sys
    from amaranth.sim import Simulator, Period

    if len(sys.argv) > 1:
        # Standard CLI: generate, simulate a generated testbench, etc.
        main(SamplingTerminalDemo())
        sys.exit(0)

    dut = SamplingTerminalDemo()
    terminal = dut

    # (kind, note_present, payload, annotation bit)
    messages = [
        (FrameKind.NARROW, 1, 0b10101, 0),  # DECLARED_EMPTY: zero-width annotation
        (FrameKind.WIDE,   1, 0b10101, 0),  # PRESENT_ZERO:   a real annotation equal to zero
        (FrameKind.WIDE,   1, 0b00011, 1),  # PRESENT_ONE:    a real annotation equal to one
        (FrameKind.NARROW, 0, 0b11111, 0),  # ABSENT:         the member is never declared
    ]

    async def testbench(ctx):
        ctx.set(terminal.i_valid, 0)
        ctx.set(terminal.o_ready, 0)
        await ctx.tick()
        send_idx, received = 0, 0
        while received < len(messages):
            if send_idx < len(messages):
                kind, present, payload, note = messages[send_idx]
                ctx.set(terminal.i_valid, 1)
                ctx.set(terminal.i_kind, kind)
                ctx.set(terminal.i_note_present, present)
                ctx.set(terminal.i_frame.as_value(), payload | (note << 5))
            else:
                ctx.set(terminal.i_valid, 0)
            ctx.set(terminal.o_ready, 1)
            if send_idx < len(messages) and ctx.get(terminal.i_ready):
                send_idx += 1
            if ctx.get(terminal.o_valid) and ctx.get(terminal.o_ready):
                readout = terminal.o_readout
                print(
                    f"main={ctx.get(readout.main):05b} "
                    f"note={ctx.get(readout.note)} "
                    f"kind={ctx.get(readout.kind)} "
                    f"note_status={_STATUS_NAMES[ctx.get(readout.note_status)]}")
                received += 1
            await ctx.tick()

    sim = Simulator(dut)
    sim.add_clock(Period(MHz=1))
    sim.add_testbench(testbench)
    sim.run()
