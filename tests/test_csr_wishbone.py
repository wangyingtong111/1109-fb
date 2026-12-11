# amaranth: UnusedElaboratable=no

import unittest
from amaranth import *
from amaranth.lib import wiring
from amaranth.lib.wiring import In, Out
from amaranth.sim import *

from amaranth_soc import csr
from amaranth_soc.csr.wishbone import *
from amaranth_soc.memory import MemoryMap


class _MockRegister(wiring.Component):
    def __init__(self, width, name):
        super().__init__({
            "element": In(csr.Element.Signature(width, "rw")),
            "r_count": Out(unsigned(8)),
            "w_count": Out(unsigned(8)),
            "data":    Out(width)
        })
        self._name = name

    def elaborate(self, platform):
        m = Module()

        with m.If(self.element.r_stb):
            m.d.sync += self.r_count.eq(self.r_count + 1)
        m.d.comb += self.element.r_data.eq(self.data)

        with m.If(self.element.w_stb):
            m.d.sync += self.w_count.eq(self.w_count + 1)
            m.d.sync += self.data.eq(self.element.w_data)

        return m

    def __repr__(self):
        return f"_MockRegister('{self._name}')"


class _MockStatusRegister(wiring.Component):
    """Read-only narrow status register with a read-consumption side effect."""
    def __init__(self, width, name):
        super().__init__({
            "element": In(csr.Element.Signature(width, "r")),
            "r_count": Out(unsigned(8)),
            "data":    Out(width),
        })
        self._name = name

    def elaborate(self, platform):
        m = Module()

        m.d.comb += self.element.r_data.eq(self.data)
        with m.If(self.element.r_stb):
            m.d.sync += self.r_count.eq(self.r_count + 1)
            m.d.sync += self.data.eq(0)

        return m

    def __repr__(self):
        return f"_MockStatusRegister('{self._name}')"


class WishboneCSRBridgeTestCase(unittest.TestCase):
    def test_wrong_csr_bus(self):
        with self.assertRaisesRegex(TypeError,
                r"CSR bus must be an instance of csr\.Interface, not 'foo'"):
            WishboneCSRBridge("foo")

    def test_wrong_csr_bus_data_width(self):
        csr_bus = csr.Signature(addr_width=10, data_width=7).create()
        with self.assertRaisesRegex(ValueError,
                r"CSR bus data width must be one of 8, 16, 32, 64, not 7"):
            WishboneCSRBridge(csr_bus)

    def test_narrow(self):
        reg_1 = _MockRegister( 8, name="reg_1")
        reg_2 = _MockRegister(16, name="reg_2")

        memory_map = MemoryMap(addr_width=10, data_width=8)
        memory_map.add_resource(reg_1, name=("reg_1",), size=1)
        memory_map.add_resource(reg_2, name=("reg_2",), size=2)

        mux = csr.Multiplexer(memory_map)
        dut = WishboneCSRBridge(mux.bus)

        async def testbench(ctx):
            ctx.set(dut.wb_bus.cyc, 1)
            ctx.set(dut.wb_bus.sel, 0b1)
            ctx.set(dut.wb_bus.we, 1)

            ctx.set(dut.wb_bus.adr, 0)
            ctx.set(dut.wb_bus.stb, 1)
            ctx.set(dut.wb_bus.dat_w, 0x55)
            await ctx.tick().repeat(2)
            self.assertEqual(ctx.get(dut.wb_bus.ack), 1)
            ctx.set(dut.wb_bus.stb, 0)
            await ctx.tick()
            self.assertEqual(ctx.get(dut.wb_bus.ack), 0)
            self.assertEqual(ctx.get(reg_1.r_count), 0)
            self.assertEqual(ctx.get(reg_1.w_count), 1)
            self.assertEqual(ctx.get(reg_1.data), 0x55)

            ctx.set(dut.wb_bus.adr, 1)
            ctx.set(dut.wb_bus.stb, 1)
            ctx.set(dut.wb_bus.dat_w, 0xaa)
            await ctx.tick().repeat(2)
            ctx.set(dut.wb_bus.stb, 0)
            self.assertEqual(ctx.get(dut.wb_bus.ack), 1)
            await ctx.tick()
            self.assertEqual(ctx.get(dut.wb_bus.ack), 0)
            self.assertEqual(ctx.get(reg_2.r_count), 0)
            self.assertEqual(ctx.get(reg_2.w_count), 0)
            self.assertEqual(ctx.get(reg_2.data), 0)

            ctx.set(dut.wb_bus.adr, 2)
            ctx.set(dut.wb_bus.stb, 1)
            ctx.set(dut.wb_bus.dat_w, 0xbb)
            await ctx.tick().repeat(2)
            self.assertEqual(ctx.get(dut.wb_bus.ack), 1)
            ctx.set(dut.wb_bus.stb, 0)
            await ctx.tick()
            self.assertEqual(ctx.get(dut.wb_bus.ack), 0)
            self.assertEqual(ctx.get(reg_2.r_count), 0)
            self.assertEqual(ctx.get(reg_2.w_count), 1)
            self.assertEqual(ctx.get(reg_2.data), 0xbbaa)

            ctx.set(dut.wb_bus.we, 0)

            ctx.set(dut.wb_bus.adr, 0)
            ctx.set(dut.wb_bus.stb, 1)
            await ctx.tick().repeat(2)
            self.assertEqual(ctx.get(dut.wb_bus.ack), 1)
            self.assertEqual(ctx.get(dut.wb_bus.dat_r), 0x55)
            ctx.set(dut.wb_bus.stb, 0)
            await ctx.tick()
            self.assertEqual(ctx.get(dut.wb_bus.ack), 0)
            self.assertEqual(ctx.get(reg_1.r_count), 1)
            self.assertEqual(ctx.get(reg_1.w_count), 1)

            ctx.set(dut.wb_bus.adr, 1)
            ctx.set(dut.wb_bus.stb, 1)
            await ctx.tick().repeat(2)
            self.assertEqual(ctx.get(dut.wb_bus.ack), 1)
            self.assertEqual(ctx.get(dut.wb_bus.dat_r), 0xaa)
            ctx.set(dut.wb_bus.stb, 0)
            await ctx.tick()
            self.assertEqual(ctx.get(dut.wb_bus.ack), 0)
            self.assertEqual(ctx.get(reg_2.r_count), 1)
            self.assertEqual(ctx.get(reg_2.w_count), 1)

            ctx.set(reg_2.data, 0x33333)

            ctx.set(dut.wb_bus.adr, 2)
            ctx.set(dut.wb_bus.stb, 1)
            await ctx.tick().repeat(2)
            self.assertEqual(ctx.get(dut.wb_bus.ack), 1)
            self.assertEqual(ctx.get(dut.wb_bus.dat_r), 0xbb)
            ctx.set(dut.wb_bus.stb, 0)
            await ctx.tick()
            self.assertEqual(ctx.get(dut.wb_bus.ack), 0)
            self.assertEqual(ctx.get(reg_2.r_count), 1)
            self.assertEqual(ctx.get(reg_2.w_count), 1)

        m = Module()
        m.submodules.reg_1 = reg_1
        m.submodules.reg_2 = reg_2
        m.submodules.mux = mux
        m.submodules.dut = dut

        sim = Simulator(m)
        sim.add_clock(1e-6)
        sim.add_testbench(testbench)
        with sim.write_vcd(vcd_file="test.vcd"):
            sim.run()

    def test_wide(self):
        reg = _MockRegister(32, name="reg")

        memory_map = MemoryMap(addr_width=10, data_width=8)
        memory_map.add_resource(reg, name=("reg",), size=4)

        mux = csr.Multiplexer(memory_map)
        dut = WishboneCSRBridge(mux.bus, data_width=32)

        async def testbench(ctx):
            ctx.set(dut.wb_bus.cyc, 1)
            ctx.set(dut.wb_bus.adr, 0)
            ctx.set(dut.wb_bus.we, 1)

            ctx.set(dut.wb_bus.dat_w, 0x44332211)
            ctx.set(dut.wb_bus.sel, 0b1111)
            ctx.set(dut.wb_bus.stb, 1)
            await ctx.tick().repeat(5)
            self.assertEqual(ctx.get(dut.wb_bus.ack), 1)
            ctx.set(dut.wb_bus.stb, 0)
            await ctx.tick()
            self.assertEqual(ctx.get(dut.wb_bus.ack), 0)
            self.assertEqual(ctx.get(reg.r_count), 0)
            self.assertEqual(ctx.get(reg.w_count), 1)
            self.assertEqual(ctx.get(reg.data), 0x44332211)

            # partial write
            ctx.set(dut.wb_bus.dat_w, 0xaabbccdd)
            ctx.set(dut.wb_bus.sel, 0b0110)
            ctx.set(dut.wb_bus.stb, 1)
            await ctx.tick().repeat(5)
            self.assertEqual(ctx.get(dut.wb_bus.ack), 1)
            ctx.set(dut.wb_bus.stb, 0)
            await ctx.tick()
            self.assertEqual(ctx.get(dut.wb_bus.ack), 0)
            self.assertEqual(ctx.get(reg.r_count), 0)
            self.assertEqual(ctx.get(reg.w_count), 1)
            self.assertEqual(ctx.get(reg.data), 0x44332211)

            ctx.set(dut.wb_bus.we, 0)

            ctx.set(dut.wb_bus.sel, 0b1111)
            ctx.set(dut.wb_bus.stb, 1)
            await ctx.tick().repeat(5)
            self.assertEqual(ctx.get(dut.wb_bus.ack), 1)
            self.assertEqual(ctx.get(dut.wb_bus.dat_r), 0x44332211)
            ctx.set(dut.wb_bus.stb, 0)
            await ctx.tick()
            self.assertEqual(ctx.get(dut.wb_bus.ack), 0)
            self.assertEqual(ctx.get(reg.r_count), 1)
            self.assertEqual(ctx.get(reg.w_count), 1)

            ctx.set(reg.data, 0xaaaaaaaa)

            # partial read
            ctx.set(dut.wb_bus.sel, 0b0110)
            ctx.set(dut.wb_bus.stb, 1)
            await ctx.tick().repeat(5)
            self.assertEqual(ctx.get(dut.wb_bus.ack), 1)
            self.assertEqual(ctx.get(dut.wb_bus.dat_r), 0x00332200)
            ctx.set(dut.wb_bus.stb, 0)
            await ctx.tick()
            self.assertEqual(ctx.get(dut.wb_bus.ack), 0)
            self.assertEqual(ctx.get(reg.r_count), 1)
            self.assertEqual(ctx.get(reg.w_count), 1)

        m = Module()
        m.submodules.reg = reg
        m.submodules.mux = mux
        m.submodules.dut = dut

        sim = Simulator(m)
        sim.add_clock(1e-6)
        sim.add_testbench(testbench)
        with sim.write_vcd(vcd_file="test.vcd"):
            sim.run()


class CoherentWishboneCSRBridgeTestCase(unittest.TestCase):
    def _build_lanes(self, lane_count, *, data_width=None, status_lanes=()):
        data_width = data_width if data_width is not None else lane_count * 8

        memory_map = MemoryMap(addr_width=5, data_width=8)
        registers = []
        for lane in range(lane_count):
            if lane in status_lanes:
                register = _MockStatusRegister(8, name=f"status_{lane}")
            else:
                register = _MockRegister(8, name=f"lane_{lane}")
            registers.append(register)
            memory_map.add_resource(register, name=(f"lane{lane}",), size=1)

        mux = csr.Multiplexer(memory_map)
        dut = WishboneCSRBridge(mux.bus, data_width=data_width, coherent=True)

        module = Module()
        module.submodules += (*registers, mux, dut)
        return module, dut, registers

    def test_four_lanes_share_one_sample_beat(self):
        module, dut, registers = self._build_lanes(4)
        bus = dut.wb_bus

        async def testbench(ctx):
            async def read(mask):
                ctx.set(bus.cyc, 1)
                ctx.set(bus.we, 0)
                ctx.set(bus.adr, 0)
                ctx.set(bus.sel, mask)
                ctx.set(bus.stb, 1)

                simultaneous_words = []
                for generation in range(1, 6):
                    for lane, register in enumerate(registers):
                        ctx.set(register.data, generation * 16 + lane)
                    simultaneous_words.append(sum(
                        (generation * 16 + lane) << (8 * lane)
                        for lane in range(4) if mask & (1 << lane)))
                    await ctx.tick()

                self.assertEqual(ctx.get(bus.ack), 1)
                word = ctx.get(bus.dat_r)
                metadata = {
                    "word": word,
                    "stamp": ctx.get(dut.last_sample_time),
                    "sequence": ctx.get(dut.sample_sequence),
                    "mask": ctx.get(dut.last_sample_mask),
                    "snapshot": ctx.get(dut.sample_data),
                    "pulse": ctx.get(dut.sample_valid),
                    "alias_stamp": ctx.get(dut.sample_stamp),
                    "alias_counter": ctx.get(dut.sample_counter),
                }
                self.assertIn(word, simultaneous_words)

                ctx.set(bus.stb, 0)
                await ctx.tick()
                return metadata

            first = await read(0b1111)
            self.assertEqual(first["word"], 0x43424140)
            self.assertEqual(first["stamp"], 4)
            self.assertEqual(first["sequence"], 1)
            self.assertEqual(first["mask"], 0b1111)
            self.assertEqual(first["snapshot"], first["word"])
            self.assertEqual(first["alias_stamp"], first["stamp"])
            self.assertEqual(first["alias_counter"], first["sequence"])
            self.assertEqual([ctx.get(register.r_count) for register in registers],
                             [1, 1, 1, 1])

            second = await read(0b0110)
            self.assertEqual(second["word"], 0x00424100)
            self.assertEqual(second["stamp"], 10)
            self.assertEqual(second["sequence"], 2)
            self.assertEqual(second["mask"], 0b0110)
            self.assertEqual(second["snapshot"], second["word"])
            self.assertGreater(second["stamp"], first["stamp"])
            self.assertEqual([ctx.get(register.r_count) for register in registers],
                             [1, 2, 2, 1])

        sim = Simulator(module)
        sim.add_clock(1e-6)
        sim.add_testbench(testbench)
        sim.run()

    def test_two_lane_port(self):
        module, dut, registers = self._build_lanes(2, data_width=16)
        bus = dut.wb_bus

        async def testbench(ctx):
            ctx.set(registers[0].data, 0x12)
            ctx.set(registers[1].data, 0x34)

            ctx.set(bus.cyc, 1)
            ctx.set(bus.we, 0)
            ctx.set(bus.adr, 0)
            ctx.set(bus.sel, 0b11)
            ctx.set(bus.stb, 1)
            await ctx.tick().repeat(3)
            self.assertEqual(ctx.get(bus.ack), 1)
            self.assertEqual(ctx.get(bus.dat_r), 0x3412)
            self.assertEqual(ctx.get(dut.last_sample_mask), 0b11)
            self.assertEqual([ctx.get(register.r_count) for register in registers],
                             [1, 1])

            ctx.set(bus.stb, 0)
            await ctx.tick()

            ctx.set(registers[0].data, 0x56)
            ctx.set(registers[1].data, 0x78)
            ctx.set(bus.sel, 0b10)
            ctx.set(bus.stb, 1)
            await ctx.tick().repeat(3)
            self.assertEqual(ctx.get(bus.ack), 1)
            self.assertEqual(ctx.get(bus.dat_r), 0x7800)
            self.assertEqual(ctx.get(dut.last_sample_mask), 0b10)
            self.assertEqual([ctx.get(register.r_count) for register in registers],
                             [1, 2])

        sim = Simulator(module)
        sim.add_clock(1e-6)
        sim.add_testbench(testbench)
        sim.run()

    def test_pause_back_to_back_and_side_effect_correlation(self):
        module, dut, registers = self._build_lanes(4, status_lanes=(1,))
        bus = dut.wb_bus
        status = registers[1]
        lane0, lane2, lane3 = registers[0], registers[2], registers[3]

        async def read(ctx, mask, *, pause_after=()):
            ctx.set(bus.cyc, 1)
            ctx.set(bus.we, 0)
            ctx.set(bus.adr, 0)
            ctx.set(bus.sel, mask)
            ctx.set(bus.stb, 1)

            cycles = 0
            paused = False
            while True:
                await ctx.tick()
                cycles += 1
                if ctx.get(bus.ack):
                    break
                if cycles in pause_after and not paused:
                    ctx.set(bus.stb, 0)
                    await ctx.tick().repeat(3)
                    ctx.set(bus.stb, 1)
                    paused = True

            word = ctx.get(bus.dat_r)
            stamp = ctx.get(dut.last_sample_time)
            sequence = ctx.get(dut.sample_sequence)

            ctx.set(bus.stb, 0)
            ctx.set(bus.cyc, 0)
            await ctx.tick()
            ctx.set(bus.cyc, 1)
            return word, stamp, sequence

        async def testbench(ctx):
            ctx.set(lane0.data, 0x10)
            ctx.set(status.data, 0xA5)
            ctx.set(lane2.data, 0x32)
            ctx.set(lane3.data, 0x44)

            # A pause in the middle of the handshake must not split the sampled word.
            word, stamp, sequence = await read(ctx, 0b0110, pause_after=(2,))
            self.assertEqual(word, 0x0032A500)
            self.assertEqual(ctx.get(dut.sample_data), word)
            self.assertEqual(sequence, 1)
            self.assertEqual(ctx.get(status.r_count), 1)
            self.assertEqual(ctx.get(status.data), 0)
            self.assertEqual(ctx.get(lane0.r_count), 0)
            self.assertEqual(ctx.get(lane2.r_count), 1)
            self.assertEqual(ctx.get(lane3.r_count), 0)

            # A back-to-back full mask has its own sample and consumption record.
            ctx.set(lane0.data, 0x11)
            ctx.set(status.data, 0x77)
            ctx.set(lane2.data, 0x33)
            ctx.set(lane3.data, 0x44)
            next_word, next_stamp, next_sequence = await read(ctx, 0b1111)
            self.assertEqual(next_word, 0x44337711)
            self.assertEqual(next_sequence, 2)
            self.assertGreater(next_stamp, stamp)
            self.assertEqual(ctx.get(status.r_count), 2)
            self.assertEqual(ctx.get(status.data), 0)
            self.assertEqual(ctx.get(lane0.r_count), 1)
            self.assertEqual(ctx.get(lane2.r_count), 2)
            self.assertEqual(ctx.get(lane3.r_count), 1)

            # An unselected lane remains independently accessible after the wide reads.
            narrow_word, _, narrow_sequence = await read(ctx, 0b0001)
            self.assertEqual(narrow_word, 0x00000011)
            self.assertEqual(narrow_sequence, 3)
            self.assertEqual(ctx.get(lane0.r_count), 2)
            self.assertEqual(ctx.get(status.r_count), 2)
            self.assertEqual(ctx.get(lane2.r_count), 2)
            self.assertEqual(ctx.get(lane3.r_count), 1)

        sim = Simulator(module)
        sim.add_clock(1e-6)
        sim.add_testbench(testbench)
        sim.run()

    def test_constructor_mode_aliases(self):
        memory_map = MemoryMap(addr_width=5, data_width=8)
        register = _MockRegister(8, name="lane0")
        memory_map.add_resource(register, name=("lane0",), size=1)
        mux = csr.Multiplexer(memory_map)

        dut = WishboneCSRBridge(mux.bus, data_width=32, coherent=True,
                                 synchronized=True, coherence=True)
        self.assertTrue(dut.coherent)
        self.assertIs(dut.sample_stamp, dut.last_sample_time)
        self.assertIs(dut.sample_tick, dut.sample_time)
        self.assertIs(dut.sample_counter, dut.sample_sequence)
        self.assertIs(dut.sample_word, dut.sample_data)

        for bridge_cls in (CoherentWishboneCSRBridge,
                           SynchronousWishboneCSRBridge,
                           SynchronizedWishboneCSRBridge,
                           SyncWishboneCSRBridge):
            bridge = bridge_cls(mux.bus, data_width=32)
            self.assertTrue(bridge.coherent)

        default = WishboneCSRBridge(mux.bus, data_width=32)
        self.assertFalse(default.coherent)
        self.assertFalse(hasattr(default, "sample_time"))

        with self.assertRaisesRegex(ValueError,
                                    r"sample_timestamp_width must be a positive integer"):
            WishboneCSRBridge(mux.bus, data_width=32, coherent=True,
                              sample_timestamp_width=0)

        with self.assertRaisesRegex(TypeError, r"unexpected keyword argument"):
            WishboneCSRBridge(mux.bus, data_width=32, definitely_unknown_option=True)
