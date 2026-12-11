# amaranth: UnusedElaboratable=no

import unittest
from amaranth import *
from amaranth.lib import wiring
from amaranth.lib.memory import Memory
from amaranth.lib.wiring import In, connect
from amaranth.sim import *

from amaranth_soc import wishbone
from amaranth_soc.wishbone import CycleType, BurstTypeExt, Feature


class RecorderSubordinate(wiring.Component):
    """A classic-only subordinate that records every accepted transfer in hardware.

    It has no ``CTI``/``BTE`` and responds with the ordinary ``STALL``/``ACK`` handshake.
    ``stall``/``err``/``rty`` are driven from the testbench as constant control signals;
    ``ack`` is registered, giving the same one-cycle latency as :class:`WishboneSRAM`.

    The address (and, when requested, select/command/data) of every accepted beat is captured
    into a synchronous :class:`Memory`, so the recorded stream is aligned to clock edges by
    construction and independent of testbench coroutine scheduling.
    """
    def __init__(self, *, addr_width=4, data_width=32, granularity=None, depth=32):
        granularity = granularity or data_width
        sel_width    = data_width // granularity
        super().__init__({
            "bus":   In(wishbone.Signature(addr_width=addr_width, data_width=data_width,
                                           granularity=granularity,
                                           features={"stall"})),
            "stall": In(1),
            "err":   In(1),
            "rty":   In(1),
        })
        self.addr_width = addr_width
        self.data_width = data_width
        self.depth      = depth
        # Hardware log: one entry per accepted beat, written on the accepting clock edge.
        self.log_adr = Memory(depth=depth, shape=addr_width, init=[0] * depth)
        self.log_sel = Memory(depth=depth, shape=sel_width,  init=[0] * depth)
        self.log_we  = Memory(depth=depth, shape=1,          init=[0] * depth)
        self.log_dat = Memory(depth=depth, shape=data_width, init=[0] * depth)
        self.wr_ptr  = Signal(range(depth + 1))

    def elaborate(self, platform):
        m = Module()
        m.submodules.log_adr = self.log_adr
        m.submodules.log_sel = self.log_sel
        m.submodules.log_we  = self.log_we
        m.submodules.log_dat = self.log_dat
        wp     = self.log_adr.write_port()
        wp_sel = self.log_sel.write_port()
        wp_we  = self.log_we.write_port()
        wp_dat = self.log_dat.write_port()

        accepted = self.bus.cyc & self.bus.stb & ~self.stall
        m.d.comb += self.bus.stall.eq(self.stall)
        for port, data in (
            (wp,     self.bus.adr),
            (wp_sel, self.bus.sel),
            (wp_we,  self.bus.we),
            (wp_dat, self.bus.dat_w),
        ):
            m.d.comb += [
                port.addr.eq(self.wr_ptr),
                port.data.eq(data),
                port.en.eq(accepted),
            ]
        with m.If(accepted):
            m.d.sync += self.wr_ptr.eq(self.wr_ptr + 1)
        # Read data echoes the requested address, mirroring a simple memory target.
        with m.If(accepted):
            m.d.sync += self.bus.dat_r.eq(self.bus.adr)
        # A registered acknowledge (suppressed while the local error/retry control is raised).
        with m.If(self.bus.ack):
            m.d.sync += self.bus.ack.eq(0)
        with m.Elif(accepted):
            m.d.sync += self.bus.ack.eq(Mux(self.err | self.rty, 0, 1))
        return m


def build_dut(*, addr_width=4, data_width=32, granularity=None,
              intr_features=None):
    if intr_features is None:
        intr_features = {"stall", "cti", "bte", "err", "rty"}
    m = Module()
    m.submodules.dut = dut = wishbone.BurstAdapter(
        addr_width=addr_width, data_width=data_width, granularity=granularity,
        features=intr_features)
    m.submodules.sub = sub = RecorderSubordinate(
        addr_width=addr_width, data_width=data_width, granularity=granularity)
    connect(m, dut.sub_bus, sub.bus)
    return m, dut, sub


def read_log(ctx, sub, *, count, fields=("adr",)):
    """Read ``count`` entries captured by the hardware log of ``RecorderSubordinate``."""
    memories = {
        "adr": sub.log_adr,
        "sel": sub.log_sel,
        "we":  sub.log_we,
        "dat": sub.log_dat,
    }
    result = []
    for index in range(count):
        if len(fields) == 1:
            result.append(ctx.get(memories[fields[0]].data[index]))
        else:
            result.append(tuple(ctx.get(memories[f].data[index]) for f in fields))
    return result


def run(m, testbench):
    sim = Simulator(m)
    sim.add_clock(1e-6)
    sim.add_testbench(testbench)
    with sim.write_vcd(vcd_file="test.vcd"):
        sim.run()


class BurstAdapterTestCase(unittest.TestCase):
    def test_features(self):
        dut = wishbone.BurstAdapter(addr_width=4, data_width=32,
                                    features={"stall", "cti", "bte"})
        self.assertEqual(dut.intr_bus.features, {
            Feature.STALL, Feature.CTI, Feature.BTE})
        # The subordinate never carries burst encodings; only the ordinary STALL handshake.
        self.assertEqual(dut.sub_bus.features, {Feature.STALL})
        self.assertFalse(hasattr(dut.sub_bus, "cti"))
        self.assertFalse(hasattr(dut.sub_bus, "bte"))
        self.assertEqual(dut.intr_bus.addr_width, 4)
        self.assertEqual(dut.sub_bus.addr_width, 4)
        self.assertEqual(dut.intr_bus.data_width, 32)
        self.assertEqual(dut.sub_bus.data_width, 32)

    def test_features_optional(self):
        dut = wishbone.BurstAdapter(addr_width=4, data_width=32,
                                    features={"stall", "cti", "bte", "err", "rty", "lock"})
        self.assertEqual(dut.intr_bus.features, {
            Feature.STALL, Feature.CTI, Feature.BTE,
            Feature.ERR, Feature.RTY, Feature.LOCK})
        self.assertEqual(dut.sub_bus.features, {Feature.STALL})

    def test_missing_required_feature(self):
        for missing in ("stall", "cti", "bte"):
            features = {"stall", "cti", "bte"} - {missing}
            with self.assertRaisesRegex(ValueError,
                    rf"Initiator bus must include features {missing}"):
                wishbone.BurstAdapter(addr_width=4, data_width=32, features=features)

    def test_lock_feature_accepted_but_not_forwarded(self):
        # The initiator may request LOCK even though the classic subordinate has no LOCK signal;
        # the adapter simply does not forward it.
        dut = wishbone.BurstAdapter(addr_width=4, data_width=32,
                                    features={"stall", "cti", "bte", "lock"})
        self.assertIn(Feature.LOCK, dut.intr_bus.features)
        self.assertFalse(hasattr(dut.sub_bus, "lock"))

    def test_granularity(self):
        dut = wishbone.BurstAdapter(addr_width=4, data_width=16, granularity=8,
                                    features={"stall", "cti", "bte"})
        self.assertEqual(dut.intr_bus.granularity, 8)
        self.assertEqual(dut.sub_bus.granularity, 8)
        self.assertEqual(dut.intr_bus.signature.members["sel"].shape, 2)
        self.assertEqual(dut.sub_bus.signature.members["sel"].shape, 2)


class BurstAdapterSimulationTestCase(unittest.TestCase):
    # ----- helpers ---------------------------------------------------------

    @staticmethod
    async def _start(ctx, dut, *, adr, cti, bte, we=0, sel=None, dat_w=0):
        if sel is None:
            sel = (1 << dut.intr_bus.signature.members["sel"].shape) - 1
        ctx.set(dut.intr_bus.cyc, 1)
        ctx.set(dut.intr_bus.stb, 1)
        ctx.set(dut.intr_bus.adr, adr)
        ctx.set(dut.intr_bus.we, we)
        ctx.set(dut.intr_bus.sel, sel)
        ctx.set(dut.intr_bus.dat_w, dat_w)
        ctx.set(dut.intr_bus.cti, cti)
        ctx.set(dut.intr_bus.bte, bte)

    @staticmethod
    async def _end(ctx, dut):
        ctx.set(dut.intr_bus.cyc, 0)
        ctx.set(dut.intr_bus.stb, 0)

    @staticmethod
    def _accepted_count(ctx, sub):
        return ctx.get(sub.wr_ptr)

    @staticmethod
    def _log(ctx, sub, count, *, fields=("adr",)):
        return read_log(ctx, sub, count=count, fields=fields)

    # ----- classic single-beat access -------------------------------------

    def test_classic_passthrough(self):
        m, dut, sub = build_dut()

        async def testbench(ctx):
            ctx.set(sub.stall, 0)
            # An ordinary classic read: a single independent access forwarded as-is. It has no
            # classification delay, so it is accepted and acknowledged on the first clock.
            await self._start(ctx, dut, adr=9,
                              cti=CycleType.CLASSIC, bte=BurstTypeExt.LINEAR)
            await ctx.tick()
            self.assertEqual(ctx.get(dut.intr_bus.stall), 0)
            self.assertEqual(ctx.get(dut.intr_bus.ack), 1)
            self.assertEqual(ctx.get(dut.intr_bus.err), 0)
            await self._end(ctx, dut)
            await ctx.tick()
            # A classic subordinate never sees any burst encoding.
            self.assertFalse(hasattr(sub.bus, "cti"))
            self.assertFalse(hasattr(sub.bus, "bte"))
            self.assertEqual(self._accepted_count(ctx, sub), 1)
            self.assertEqual(self._log(ctx, sub, 1), [9])

        run(m, testbench)

    def test_classic_after_burst_is_independent(self):
        m, dut, sub = build_dut()

        async def testbench(ctx):
            ctx.set(sub.stall, 0)
            # A four-beat wrapping burst starting at address 3: 3, 0, 1, 2.
            await self._start(ctx, dut, adr=3,
                              cti=CycleType.INCR_BURST, bte=BurstTypeExt.WRAP_4)
            await self._run_ready_burst(ctx, dut)
            await self._end(ctx, dut)
            await ctx.tick()
            self.assertEqual(self._accepted_count(ctx, sub), 4)

            # The adjacent classic read keeps its own independent single-beat access and cannot
            # receive an acknowledge that belonged to the burst.
            await self._start(ctx, dut, adr=11,
                              cti=CycleType.CLASSIC, bte=BurstTypeExt.LINEAR)
            await ctx.tick()
            self.assertEqual(ctx.get(dut.intr_bus.ack), 1)
            await self._end(ctx, dut)
            await ctx.tick()
            self.assertEqual(self._accepted_count(ctx, sub), 5)
            self.assertEqual(self._log(ctx, sub, 5), [3, 0, 1, 2, 11])

        run(m, testbench)

    # ----- supported wrapping burst ---------------------------------------

    @staticmethod
    async def _run_ready_burst(ctx, dut):
        """Drive a ready four-beat burst and return once the log is complete.

        One classification cycle (request held, no subordinate access) is followed by four ready
        cycles that accept the four beats, and one quiet DONE cycle that lets the final hardware
        log entry settle. The caller may then read the log before deasserting CYC.
        """
        # Classification cycle: request held, no subordinate access.
        await ctx.tick()
        assert ctx.get(dut.intr_bus.stall) == 1
        assert ctx.get(dut.sub_bus.stb) == 0
        # Four ready cycles accept the four beats, one per clock.
        for _ in range(4):
            await ctx.tick()
            assert ctx.get(dut.intr_bus.stall) == 0
        # Quiet DONE cycle: the tail log entry settles and the request is held until CYC drops.
        await ctx.tick()
        assert ctx.get(dut.sub_bus.stb) == 0

    def test_wrap4_address_sequence(self):
        m, dut, sub = build_dut()

        async def testbench(ctx):
            ctx.set(sub.stall, 0)
            # Base 11 wraps inside the 8..11 window: 11, then 8, 9, 10.
            await self._start(ctx, dut, adr=11,
                              cti=CycleType.INCR_BURST, bte=BurstTypeExt.WRAP_4)
            await self._run_ready_burst(ctx, dut)
            self.assertEqual(self._log(ctx, sub, 4), [11, 8, 9, 10])
            await self._end(ctx, dut)

        run(m, testbench)

    def test_wrap4_wraps_to_window_start(self):
        m, dut, sub = build_dut()

        async def testbench(ctx):
            ctx.set(sub.stall, 0)
            # Low two bits go 3 -> 0 on the second beat: an actual wrap the subordinate cannot
            # derive on its own.
            await self._start(ctx, dut, adr=3,
                              cti=CycleType.INCR_BURST, bte=BurstTypeExt.WRAP_4)
            await self._run_ready_burst(ctx, dut)
            self.assertEqual(self._log(ctx, sub, 4), [3, 0, 1, 2])
            await self._end(ctx, dut)

        run(m, testbench)

    def test_wrap4_acknowledges(self):
        m, dut, sub = build_dut()

        async def testbench(ctx):
            ctx.set(sub.stall, 0)
            await self._start(ctx, dut, adr=4,
                              cti=CycleType.INCR_BURST, bte=BurstTypeExt.WRAP_4)
            # tick 0: classification, no subordinate access and no acknowledge.
            await ctx.tick()
            self.assertEqual(ctx.get(dut.intr_bus.ack), 0)
            # tick 1: first beat accepted; its registered ACK is not yet presented.
            await ctx.tick()
            self.assertEqual(ctx.get(dut.intr_bus.ack), 0)
            # The registered ACK of beat N is presented while beat N+1 is accepted.
            await ctx.tick()  # beat 1 accepted, beat 0 ACK
            self.assertEqual(ctx.get(dut.intr_bus.ack), 1)
            await ctx.tick()  # beat 2
            self.assertEqual(ctx.get(dut.intr_bus.ack), 0)
            await ctx.tick()  # beat 3 (tail), beat 2 ACK
            self.assertEqual(ctx.get(dut.intr_bus.ack), 1)
            # DONE cycle: no further strobe; the four beats were logged exactly once.
            await ctx.tick()
            self.assertEqual(ctx.get(dut.sub_bus.stb), 0)
            self.assertEqual(self._accepted_count(ctx, sub), 4)
            self.assertEqual(self._log(ctx, sub, 4), [4, 5, 6, 7])
            await self._end(ctx, dut)

        run(m, testbench)

    def test_wrap4_stall_keeps_address_semantics(self):
        m, dut, sub = build_dut()

        async def testbench(ctx):
            ctx.set(sub.stall, 1)
            await self._start(ctx, dut, adr=3,
                              cti=CycleType.INCR_BURST, bte=BurstTypeExt.WRAP_4)
            await ctx.tick()  # classification: nothing downstream
            self.assertEqual(ctx.get(dut.sub_bus.stb), 0)
            # The first beat is held for several cycles; its address stays stable.
            for _ in range(3):
                await ctx.tick()
                self.assertEqual(ctx.get(dut.intr_bus.stall), 1)
                self.assertEqual(ctx.get(dut.sub_bus.adr), 3)
                self.assertEqual(self._accepted_count(ctx, sub), 0)
            ctx.set(sub.stall, 0)
            for _ in range(4):
                await ctx.tick()
            await ctx.tick()  # DONE: tail log entry settles
            self.assertEqual(self._log(ctx, sub, 4), [3, 0, 1, 2])
            await self._end(ctx, dut)

        run(m, testbench)

    def test_wrap4_sel_and_write_passthrough(self):
        # A 32-bit port with byte granularity exposes four select columns.
        m, dut, sub = build_dut(addr_width=4, data_width=32, granularity=8)

        async def testbench(ctx):
            ctx.set(sub.stall, 0)
            await self._start(ctx, dut, adr=4,
                              cti=CycleType.INCR_BURST, bte=BurstTypeExt.WRAP_4,
                              we=1, sel=0b1010, dat_w=0xdeadbeef)
            await self._run_ready_burst(ctx, dut)
            # Every beat carries the same select column / command / data semantics.
            self.assertEqual(
                self._log(ctx, sub, 4, fields=("sel", "we", "dat")),
                [(0b1010, 1, 0xdeadbeef)] * 4)
            await self._end(ctx, dut)

        run(m, testbench)

    def test_wrap4_tail_and_back_to_back(self):
        m, dut, sub = build_dut()

        async def testbench(ctx):
            ctx.set(sub.stall, 0)
            await self._start(ctx, dut, adr=0,
                              cti=CycleType.INCR_BURST, bte=BurstTypeExt.WRAP_4)
            await self._run_ready_burst(ctx, dut)
            self.assertEqual(ctx.get(dut.sub_bus.stb), 0)
            await self._end(ctx, dut)
            await ctx.tick()
            # Immediately start another burst without an idle gap.
            await self._start(ctx, dut, adr=12,
                              cti=CycleType.INCR_BURST, bte=BurstTypeExt.WRAP_4)
            await self._run_ready_burst(ctx, dut)
            self.assertEqual(self._log(ctx, sub, 8),
                             [0, 1, 2, 3, 12, 13, 14, 15])
            await self._end(ctx, dut)

        run(m, testbench)

    def test_wrap4_abort_does_not_reserve_beats(self):
        m, dut, sub = build_dut()

        async def testbench(ctx):
            ctx.set(sub.stall, 0)
            await self._start(ctx, dut, adr=3,
                              cti=CycleType.INCR_BURST, bte=BurstTypeExt.WRAP_4)
            await ctx.tick()              # classification
            await ctx.tick()              # first beat (address 3) accepted
            await ctx.tick()              # let the hardware log entry settle
            self.assertEqual(self._accepted_count(ctx, sub), 1)
            self.assertEqual(self._log(ctx, sub, 1), [3])
            await self._end(ctx, dut)     # abort before the remaining beats
            await ctx.tick()

            # A fresh burst after the abort starts over from its own base. Base 5 wraps as
            # 5, 6, 7, 4.
            await self._start(ctx, dut, adr=5,
                              cti=CycleType.INCR_BURST, bte=BurstTypeExt.WRAP_4)
            await self._run_ready_burst(ctx, dut)
            self.assertEqual(self._accepted_count(ctx, sub), 5)
            self.assertEqual(self._log(ctx, sub, 5), [3, 5, 6, 7, 4])
            await self._end(ctx, dut)

        run(m, testbench)

    # ----- unsupported declarations are rejected --------------------------

    def test_unsupported_burst_rejected_no_subordinate_access(self):
        m, dut, sub = build_dut()

        async def testbench(ctx):
            # Eight-beat wrapping cannot be expressed on a classic subordinate.
            await self._start(ctx, dut, adr=3,
                              cti=CycleType.INCR_BURST, bte=BurstTypeExt.WRAP_8)
            for _ in range(3):
                await ctx.tick()
                self.assertEqual(ctx.get(dut.intr_bus.ack), 0)
                self.assertEqual(ctx.get(dut.intr_bus.err), 1)
                self.assertEqual(ctx.get(dut.sub_bus.stb), 0)
            await self._end(ctx, dut)
            await ctx.tick()
            self.assertEqual(self._accepted_count(ctx, sub), 0)

        run(m, testbench)

    def test_all_unsupported_declarations(self):
        m, dut, sub = build_dut()

        async def testbench(ctx):
            declarations = [
                (CycleType.INCR_BURST,   BurstTypeExt.LINEAR),
                (CycleType.INCR_BURST,   BurstTypeExt.WRAP_16),
                (CycleType.CONST_BURST,  BurstTypeExt.WRAP_4),
                (CycleType.CONST_BURST,  BurstTypeExt.LINEAR),
                (CycleType.END_OF_BURST, BurstTypeExt.WRAP_4),
            ]
            for cti, bte in declarations:
                await self._start(ctx, dut, adr=2, cti=cti, bte=bte)
                for _ in range(2):
                    await ctx.tick()
                    self.assertEqual(ctx.get(dut.intr_bus.ack), 0)
                    self.assertEqual(ctx.get(dut.intr_bus.err), 1)
                    self.assertEqual(ctx.get(dut.intr_bus.rty), 0)
                await self._end(ctx, dut)
                await ctx.tick()
            self.assertEqual(self._accepted_count(ctx, sub), 0)

        run(m, testbench)

    def test_unsupported_retry_without_error_feature(self):
        m, dut, sub = build_dut(intr_features={"stall", "cti", "bte", "rty"})
        self.assertFalse(hasattr(dut.intr_bus, "err"))

        async def testbench(ctx):
            await self._start(ctx, dut, adr=3,
                              cti=CycleType.INCR_BURST, bte=BurstTypeExt.WRAP_16)
            for _ in range(2):
                await ctx.tick()
                self.assertEqual(ctx.get(dut.intr_bus.rty), 1)
                self.assertEqual(ctx.get(dut.intr_bus.ack), 0)
            await self._end(ctx, dut)
            await ctx.tick()
            self.assertEqual(self._accepted_count(ctx, sub), 0)

        run(m, testbench)

    def test_unsupported_ack_when_no_error_nor_retry(self):
        m, dut, sub = build_dut(intr_features={"stall", "cti", "bte"})
        self.assertFalse(hasattr(dut.intr_bus, "err"))
        self.assertFalse(hasattr(dut.intr_bus, "rty"))

        async def testbench(ctx):
            await self._start(ctx, dut, adr=3,
                              cti=CycleType.CONST_BURST, bte=BurstTypeExt.WRAP_4)
            for _ in range(2):
                await ctx.tick()
                # Without ERR/RTY the rejection terminates via ACK, but no subordinate access.
                self.assertEqual(ctx.get(dut.intr_bus.ack), 1)
                self.assertEqual(ctx.get(dut.sub_bus.stb), 0)
            await self._end(ctx, dut)
            await ctx.tick()
            self.assertEqual(self._accepted_count(ctx, sub), 0)

        run(m, testbench)

    # ----- data width and granularity -------------------------------------

    def test_narrow_port_classic_timing(self):
        m, dut, sub = build_dut(addr_width=4, data_width=8)
        self.assertEqual(dut.intr_bus.data_width, 8)
        self.assertEqual(dut.intr_bus.signature.members["sel"].shape, 1)

        async def testbench(ctx):
            ctx.set(sub.stall, 0)
            await self._start(ctx, dut, adr=7,
                              cti=CycleType.CLASSIC, bte=BurstTypeExt.LINEAR,
                              dat_w=0xab)
            await ctx.tick()
            self.assertEqual(ctx.get(dut.intr_bus.ack), 1)
            await self._end(ctx, dut)
            await ctx.tick()
            self.assertEqual(
                self._log(ctx, sub, 1, fields=("adr", "dat")), [(7, 0xab)])

        run(m, testbench)

    def test_narrow_port_wrap4(self):
        m, dut, sub = build_dut(addr_width=4, data_width=8)

        async def testbench(ctx):
            ctx.set(sub.stall, 0)
            await self._start(ctx, dut, adr=3,
                              cti=CycleType.INCR_BURST, bte=BurstTypeExt.WRAP_4)
            await self._run_ready_burst(ctx, dut)
            self.assertEqual(self._log(ctx, sub, 4), [3, 0, 1, 2])
            await self._end(ctx, dut)

        run(m, testbench)

    def test_wide_port_wrap4(self):
        # Widest common width with byte granularity gives eight select columns.
        m, dut, sub = build_dut(addr_width=4, data_width=64, granularity=8)
        self.assertEqual(dut.intr_bus.signature.members["sel"].shape, 8)

        async def testbench(ctx):
            ctx.set(sub.stall, 0)
            await self._start(ctx, dut, adr=9,
                              cti=CycleType.INCR_BURST, bte=BurstTypeExt.WRAP_4,
                              sel=0xff)
            await self._run_ready_burst(ctx, dut)
            self.assertEqual(self._log(ctx, sub, 4), [9, 10, 11, 8])
            await self._end(ctx, dut)

        run(m, testbench)

    def test_granularity_sel_passthrough(self):
        # 16-bit port with 8-bit granularity: two select columns are forwarded per beat.
        m, dut, sub = build_dut(addr_width=4, data_width=16, granularity=8)

        async def testbench(ctx):
            ctx.set(sub.stall, 0)
            await self._start(ctx, dut, adr=3,
                              cti=CycleType.INCR_BURST, bte=BurstTypeExt.WRAP_4,
                              sel=0b01)
            await self._run_ready_burst(ctx, dut)
            self.assertEqual(self._log(ctx, sub, 4, fields=("sel",)),
                             [0b01] * 4)

        run(m, testbench)

    # ----- subordinate stall during a burst -------------------------------

    def test_subordinate_stall_mid_burst(self):
        m, dut, sub = build_dut()

        async def testbench(ctx):
            ctx.set(sub.stall, 0)
            await self._start(ctx, dut, adr=3,
                              cti=CycleType.INCR_BURST, bte=BurstTypeExt.WRAP_4)
            await ctx.tick()             # classification
            await ctx.tick()             # first beat (address 3) accepted
            # Assert STALL. The pending beat is now held at a stable address and the burst cannot
            # advance while the subordinate keeps stalling.
            ctx.set(sub.stall, 1)
            held_address = None
            for _ in range(4):
                await ctx.tick()
                self.assertEqual(ctx.get(dut.intr_bus.stall), 1)
                current_address = ctx.get(dut.sub_bus.adr)
                if held_address is None:
                    held_address = current_address
                else:
                    self.assertEqual(current_address, held_address)
            # Release STALL and drain the remaining beats with a fixed, bounded number of cycles.
            ctx.set(sub.stall, 0)
            for _ in range(6):
                await ctx.tick()
            await self._end(ctx, dut)
            await ctx.tick()
            self.assertEqual(self._accepted_count(ctx, sub), 4)
            self.assertEqual(self._log(ctx, sub, 4), [3, 0, 1, 2])

        run(m, testbench)


if __name__ == "__main__":
    unittest.main()


