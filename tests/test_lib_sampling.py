# amaranth: UnusedElaboratable=no

import random

from amaranth.hdl import *
from amaranth.sim import *
from amaranth.lib import data, wiring
from amaranth.lib.sampling import *

from .utils import *


class SamplingTerminalConstructionTestCase(FHDLTestCase):
    def test_layouts(self):
        # The narrow annotation is declared but has no physical width; the wide one is a bit.
        self.assertEqual(NARROW_FRAME_LAYOUT.size, 5)
        self.assertEqual(WIDE_FRAME_LAYOUT.size, 6)
        self.assertEqual(NARROW_FRAME_LAYOUT["note"].width, 0)
        self.assertEqual(WIDE_FRAME_LAYOUT["note"].width, 1)
        # The five-bit payload keeps the same field position in both fixed layouts.
        self.assertEqual(NARROW_FRAME_LAYOUT["main"].offset, 0)
        self.assertEqual(WIDE_FRAME_LAYOUT["main"].offset, 0)
        # The input signal is as wide as the nine-bit message; the narrow view leaves the
        # annotation bit unaddressed.
        self.assertEqual(INPUT_FRAME_LAYOUT, WIDE_FRAME_LAYOUT)
        self.assertEqual(READOUT_LAYOUT.size, 9)

    def test_nested_layout_exact_paths(self):
        # Same short member names in a nested layout remain reachable through exact paths.
        outer = data.StructLayout({
            "narrow": NARROW_FRAME_LAYOUT,
            "wide":   WIDE_FRAME_LAYOUT,
        })
        sig = Signal(outer)
        self.assertEqual(len(Value.cast(sig.narrow.note)), 0)
        self.assertEqual(len(Value.cast(sig.wide.note)), 1)
        self.assertEqual(sig.narrow.note.shape(), unsigned(0))
        self.assertEqual(sig.wide.note.shape(), unsigned(1))

    def test_depth_wrong(self):
        for bad in (1, 0, -1, 2.0, "2", None):
            with self.assertRaisesRegex(TypeError,
                    r"^Sampling terminal depth must be an integer >= 2, not "):
                SamplingTerminal(depth=bad)

    def test_signature(self):
        dut = SamplingTerminal(depth=2)
        self.assertEqual(dut.depth, 2)
        self.assertTrue(dut.narrow_declares_note)
        members = dut.signature.members
        self.assertEqual(members["i_frame"].shape, INPUT_FRAME_LAYOUT)
        # Inputs are incoming and outputs outgoing at the component boundary.
        self.assertEqual(members["i_frame"].flow, wiring.Flow.In)
        self.assertEqual(members["i_valid"].flow, wiring.Flow.In)
        self.assertEqual(members["o_readout"].shape, READOUT_LAYOUT)
        self.assertEqual(members["o_readout"].flow, wiring.Flow.Out)
        self.assertEqual(members["i_ready"].flow, wiring.Flow.Out)
        self.assertEqual(Shape.cast(members["level"].shape), unsigned(2))
        dut2 = SamplingTerminal(depth=4, narrow_declares_note=False)
        self.assertEqual(dut2.depth, 4)
        self.assertFalse(dut2.narrow_declares_note)
        self.assertEqual(Shape.cast(dut2.signature.members["level"].shape), unsigned(3))


def _expected_status(kind, present, note, *, narrow_declares_note):
    if kind == FrameKind.NARROW:
        if present and narrow_declares_note:
            return NoteStatus.DECLARED_EMPTY
        return NoteStatus.ABSENT
    if present:
        return NoteStatus.PRESENT_ONE if note else NoteStatus.PRESENT_ZERO
    return NoteStatus.ABSENT


class SamplingTerminalSimTestCase(FHDLTestCase):
    def _run(self, dut, trace, *, read_stall_cycles=0):
        expected = []
        for kind, present, main, note in trace:
            status = _expected_status(
                kind, present, note,
                narrow_declares_note=dut.narrow_declares_note)
            expected.append((main,
                             1 if status == NoteStatus.PRESENT_ONE else 0,
                             kind, status))

        async def testbench(ctx):
            ctx.set(dut.i_valid, 0)
            ctx.set(dut.o_ready, 0)
            await ctx.tick()
            got, send_idx = [], 0
            stall_left = read_stall_cycles
            for _ in range(4 * len(trace) + 50):
                if send_idx < len(trace):
                    kind, present, main, note = trace[send_idx]
                    ctx.set(dut.i_valid, 1)
                    ctx.set(dut.i_kind, kind)
                    ctx.set(dut.i_note_present, present)
                    ctx.set(dut.i_frame.as_value(), main | (note << 5))
                else:
                    ctx.set(dut.i_valid, 0)
                if stall_left > 0:
                    ctx.set(dut.o_ready, 0)
                    stall_left -= 1
                else:
                    ctx.set(dut.o_ready, 1)
                if send_idx < len(trace) and ctx.get(dut.i_ready):
                    send_idx += 1
                if ctx.get(dut.o_valid) and ctx.get(dut.o_ready):
                    got.append((ctx.get(dut.o_readout.main),
                                ctx.get(dut.o_readout.note),
                                ctx.get(dut.o_readout.kind),
                                ctx.get(dut.o_readout.note_status)))
                await ctx.tick()
                if send_idx == len(trace) and len(got) == len(trace):
                    break
            ctx.set(dut.i_valid, 0)
            ctx.set(dut.o_ready, 0)
            self.assertEqual(send_idx, len(trace))
            self.assertEqual(got, expected)

        sim = Simulator(dut)
        sim.add_clock(Period(MHz=1))
        sim.add_testbench(testbench)
        sim.run()

    def test_annotation_states_distinguishable(self):
        # Both messages read back with main=21 and note=0, but the status differs.
        trace = [
            (FrameKind.NARROW, 1, 21, 0),  # declared, zero-width -> DECLARED_EMPTY
            (FrameKind.WIDE,   1, 21, 0),  # real zero bit        -> PRESENT_ZERO
            (FrameKind.WIDE,   1,  3, 1),  # real one bit         -> PRESENT_ONE
            (FrameKind.NARROW, 0, 31, 0),  # never declared       -> ABSENT
        ]
        self._run(SamplingTerminal(depth=2), trace)

    def test_absent_when_narrow_does_not_declare(self):
        dut = SamplingTerminal(depth=2, narrow_declares_note=False)
        trace = [
            (FrameKind.NARROW, 0, 7, 0),
            (FrameKind.NARROW, 1, 8, 0),  # present flag ignored for the ABSENT variant
            (FrameKind.WIDE,   1, 9, 0),
        ]
        self._run(dut, trace)

    def test_adjacent_equal_messages_independent(self):
        trace = [
            (FrameKind.NARROW, 1, 14, 0),
            (FrameKind.WIDE,   1, 14, 0),
            (FrameKind.NARROW, 1, 14, 0),
            (FrameKind.WIDE,   1, 14, 0),
        ]
        # The reader stalls first: the shorter accepted message keeps being interpreted at its
        # original field positions while wider messages arrive afterwards.
        self._run(SamplingTerminal(depth=2), trace, read_stall_cycles=4)

    def test_sustained_throughput_and_latency(self):
        dut = SamplingTerminal(depth=2)
        trace = [(i & 1, 1, (i * 3) & 0x1f, i & 1) for i in range(16)]

        async def testbench(ctx):
            ctx.set(dut.i_valid, 0)
            ctx.set(dut.o_ready, 1)
            await ctx.tick()
            first_output_cycle = None
            got = []
            for cycle, (kind, present, main, note) in enumerate(trace):
                ctx.set(dut.i_valid, 1)
                ctx.set(dut.i_kind, kind)
                ctx.set(dut.i_note_present, present)
                ctx.set(dut.i_frame.as_value(), main | (note << 5))
                if ctx.get(dut.o_valid):
                    if first_output_cycle is None:
                        first_output_cycle = cycle
                    got.append((ctx.get(dut.o_readout.main),
                                ctx.get(dut.o_readout.kind)))
                await ctx.tick()
            ctx.set(dut.i_valid, 0)
            for _ in range(10):
                if ctx.get(dut.o_valid):
                    got.append((ctx.get(dut.o_readout.main),
                                ctx.get(dut.o_readout.kind)))
                await ctx.tick()
                if len(got) == len(trace):
                    break
            # One message per cycle, and the first result appears no later than cycle 1, i.e.
            # the added latency is at most one beat.
            self.assertEqual(first_output_cycle, 1)
            self.assertEqual([m for m, _ in got],
                             [main for _, _, main, _ in trace])

        sim = Simulator(dut)
        sim.add_clock(Period(MHz=1))
        sim.add_testbench(testbench)
        sim.run()

    def test_stall_boundary(self):
        for depth in (2, 3):
            with self.subTest(depth=depth):
                dut = SamplingTerminal(depth=depth)

                async def testbench(ctx):
                    ctx.set(dut.i_valid, 0)
                    ctx.set(dut.o_ready, 0)
                    await ctx.tick()
                    accepted = []
                    for i in range(depth + 4):
                        ctx.set(dut.i_valid, 1)
                        ctx.set(dut.i_kind, FrameKind.WIDE)
                        ctx.set(dut.i_note_present, 1)
                        ctx.set(dut.i_frame.as_value(), (10 + i) | (1 << 5))
                        if ctx.get(dut.i_ready):
                            accepted.append(10 + i)
                        await ctx.tick()
                    ctx.set(dut.i_valid, 0)
                    # Exactly depth ring slots plus the head register fill up.
                    self.assertEqual(len(accepted), depth + 1)
                    self.assertEqual(ctx.get(dut.level), depth + 1)
                    # The stalled head remains stable.
                    head = (ctx.get(dut.o_readout.main),
                            ctx.get(dut.o_readout.note_status))
                    for _ in range(3):
                        await ctx.tick()
                    self.assertEqual(head, (accepted[0], NoteStatus.PRESENT_ONE))
                    # Drain in order.
                    ctx.set(dut.o_ready, 1)
                    drained = []
                    for _ in range(4 * depth + 10):
                        if ctx.get(dut.o_valid):
                            drained.append(ctx.get(dut.o_readout.main))
                        await ctx.tick()
                        if len(drained) == len(accepted):
                            break
                    self.assertEqual(drained, accepted)
                    await ctx.tick()
                    self.assertEqual(ctx.get(dut.o_valid), 0)
                    self.assertEqual(ctx.get(dut.level), 0)

                sim = Simulator(dut)
                sim.add_clock(Period(MHz=1))
                sim.add_testbench(testbench)
                sim.run()

    def test_reset_clears_queue(self):
        dut = SamplingTerminal(depth=2)
        m = Module()
        m.domains.sync = cd_sync = ClockDomain()
        m.submodules.dut = dut

        async def testbench(ctx):
            self.assertEqual(ctx.get(dut.level), 0)
            self.assertEqual(ctx.get(dut.o_valid), 0)
            ctx.set(dut.i_valid, 1)
            ctx.set(dut.i_kind, FrameKind.WIDE)
            ctx.set(dut.i_note_present, 1)
            ctx.set(dut.o_ready, 0)
            for i in range(3):
                ctx.set(dut.i_frame.as_value(), (5 + i) | (1 << 5))
                await ctx.tick()
            ctx.set(dut.i_valid, 0)
            self.assertEqual(ctx.get(dut.level), 3)
            self.assertEqual(ctx.get(dut.i_ready), 0)
            # Asserting reset empties the terminal.
            ctx.set(cd_sync.rst, 1)
            await ctx.tick()
            await ctx.tick()
            self.assertEqual(ctx.get(dut.level), 0)
            self.assertEqual(ctx.get(dut.o_valid), 0)
            self.assertEqual(ctx.get(dut.i_ready), 1)
            ctx.set(cd_sync.rst, 0)
            # The terminal accepts and delivers again after reset.
            ctx.set(dut.i_valid, 1)
            ctx.set(dut.i_kind, FrameKind.WIDE)
            ctx.set(dut.i_note_present, 1)
            ctx.set(dut.i_frame.as_value(), 0b11011)
            ctx.set(dut.o_ready, 1)
            delivered = False
            for _ in range(10):
                if ctx.get(dut.o_valid):
                    self.assertEqual(ctx.get(dut.o_readout.main), 0b11011)
                    delivered = True
                    break
                await ctx.tick()
            self.assertTrue(delivered)

        sim = Simulator(m)
        sim.add_clock(Period(MHz=1))
        sim.add_testbench(testbench)
        sim.run()

    def test_random_stress(self):
        for depth in (2, 3, 4):
            with self.subTest(depth=depth):
                rng = random.Random(0x5A17 + depth)
                count = 200
                trace = [
                    (rng.choice([FrameKind.NARROW, FrameKind.WIDE]),
                     rng.choice([0, 1]),
                     rng.randrange(32),
                     rng.randrange(2))
                    for _ in range(count)
                ]
                dut = SamplingTerminal(depth=depth)
                expected = []
                for kind, present, main, note in trace:
                    status = _expected_status(
                        kind, present, note, narrow_declares_note=True)
                    expected.append((main,
                                     1 if status == NoteStatus.PRESENT_ONE else 0,
                                     kind, status))

                async def testbench(ctx):
                    ctx.set(dut.i_valid, 0)
                    ctx.set(dut.o_ready, 0)
                    await ctx.tick()
                    got, send_idx, peak = [], 0, 0
                    for _ in range(8 * count + 50):
                        if send_idx < count and rng.random() < 0.8:
                            kind, present, main, note = trace[send_idx]
                            ctx.set(dut.i_valid, 1)
                            ctx.set(dut.i_kind, kind)
                            ctx.set(dut.i_note_present, present)
                            ctx.set(dut.i_frame.as_value(), main | (note << 5))
                        else:
                            ctx.set(dut.i_valid, 0)
                        ctx.set(dut.o_ready, 1 if rng.random() < 0.7 else 0)
                        peak = max(peak, ctx.get(dut.level))
                        self.assertLessEqual(ctx.get(dut.level), depth + 1)
                        if send_idx < count and ctx.get(dut.i_ready) and \
                                ctx.get(dut.i_valid):
                            send_idx += 1
                        if ctx.get(dut.o_valid) and ctx.get(dut.o_ready):
                            got.append((ctx.get(dut.o_readout.main),
                                        ctx.get(dut.o_readout.note),
                                        ctx.get(dut.o_readout.kind),
                                        ctx.get(dut.o_readout.note_status)))
                        await ctx.tick()
                        if send_idx == count and len(got) == count:
                            break
                    self.assertEqual(send_idx, count)
                    self.assertEqual(got, expected)
                    self.assertLessEqual(peak, depth + 1)

                sim = Simulator(dut)
                sim.add_clock(Period(MHz=1))
                sim.add_testbench(testbench)
                sim.run()
