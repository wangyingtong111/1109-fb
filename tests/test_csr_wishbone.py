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
    """Read-only status register with read side effects.

    The device is notified that the status has been consumed by ``element.r_stb``; it then
    counts the notification and clears the pending events.
    """
    def __init__(self, width, name):
        super().__init__({
            "element": In(csr.Element.Signature(width, "r")),
            "r_count": Out(unsigned(8)),
            "data":    Out(width)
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
            self.assertEqual(ctx.get(reg_2.r_count), 0)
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

    def test_read_side_effects(self):
        # A read-only status register, wider than the CSR data port, that notifies the device
        # when its contents are consumed; and an ordinary register without read side effects.
        status = _MockStatusRegister(16, name="status")
        reg    = _MockRegister(16, name="reg")

        memory_map = MemoryMap(addr_width=4, data_width=8)
        memory_map.add_resource(status, name=("status",), size=2)      # addr 0..1
        memory_map.add_resource(reg,    name=("reg",),    size=2, addr=4) # addr 4..5
        # addr 2..3 and 6..15 are undefined

        mux = csr.Multiplexer(memory_map)
        dut = WishboneCSRBridge(mux.bus, data_width=32)

        async def do_read(ctx, adr, sel, pauses=()):
            """Performs a Wishbone read, inserting wait states (STB low, CYC high) before the
            bus cycles listed in ``pauses``, and returns the read data."""
            ctx.set(dut.wb_bus.we, 0)
            ctx.set(dut.wb_bus.adr, adr)
            ctx.set(dut.wb_bus.sel, sel)
            ctx.set(dut.wb_bus.cyc, 1)
            ctx.set(dut.wb_bus.stb, 1)
            cycle = 0
            while True:
                await ctx.tick()
                if ctx.get(dut.wb_bus.ack):
                    break
                cycle += 1
                if cycle in pauses:
                    ctx.set(dut.wb_bus.stb, 0)
                    await ctx.tick().repeat(3)
                    ctx.set(dut.wb_bus.stb, 1)
            data = ctx.get(dut.wb_bus.dat_r)
            ctx.set(dut.wb_bus.stb, 0)
            ctx.set(dut.wb_bus.cyc, 0)
            await ctx.tick()
            return data

        async def do_aborted_read(ctx, adr, sel, abort_after):
            """Starts a Wishbone read and aborts it (CYC low) after ``abort_after`` bus cycles."""
            ctx.set(dut.wb_bus.we, 0)
            ctx.set(dut.wb_bus.adr, adr)
            ctx.set(dut.wb_bus.sel, sel)
            ctx.set(dut.wb_bus.cyc, 1)
            ctx.set(dut.wb_bus.stb, 1)
            for _ in range(abort_after):
                await ctx.tick()
            ctx.set(dut.wb_bus.cyc, 0)
            ctx.set(dut.wb_bus.stb, 0)
            await ctx.tick().repeat(2)

        async def testbench(ctx):
            # Two events are pending in the status register.
            ctx.set(status.data, 0b11)

            # A legal full-width read consumes the status exactly once. The undefined
            # addresses above the register read as zero and do not alias onto ``reg``.
            data = await do_read(ctx, adr=0, sel=0b1111)
            self.assertEqual(data, 0x00000003)
            self.assertEqual(ctx.get(status.r_count), 1)
            self.assertEqual(ctx.get(status.data), 0)
            self.assertEqual(ctx.get(reg.r_count), 0)
            self.assertEqual(ctx.get(reg.w_count), 0)

            # A full-width read with wait states between the sub-word accesses still
            # consumes the status exactly once.
            ctx.set(status.data, 0b11)
            data = await do_read(ctx, adr=0, sel=0b1111, pauses=(1, 3))
            self.assertEqual(data, 0x00000003)
            self.assertEqual(ctx.get(status.r_count), 2)
            self.assertEqual(ctx.get(status.data), 0)

            # A partial read that does not cover the last chunk of the register commits
            # no side effects; the pending events and a subsequent normal read are
            # unaffected.
            ctx.set(status.data, 0b11)
            data = await do_read(ctx, adr=0, sel=0b0001)
            self.assertEqual(data, 0x00000003)
            self.assertEqual(ctx.get(status.r_count), 2)
            self.assertEqual(ctx.get(status.data), 0b11)
            data = await do_read(ctx, adr=0, sel=0b1111)
            self.assertEqual(data, 0x00000003)
            self.assertEqual(ctx.get(status.r_count), 3)
            self.assertEqual(ctx.get(status.data), 0)

            # An ordinary register without read side effects is read as before; the wide
            # access crossing into undefined addresses above it does not alias onto
            # ``status``.
            ctx.set(reg.data, 0xbeef)
            data = await do_read(ctx, adr=1, sel=0b1111)
            self.assertEqual(data, 0x0000beef)
            self.assertEqual(ctx.get(reg.r_count), 1)
            self.assertEqual(ctx.get(status.r_count), 3)
            # A fully undefined address reads as zero and consumes nothing.
            data = await do_read(ctx, adr=2, sel=0b1111)
            self.assertEqual(data, 0x00000000)
            self.assertEqual(ctx.get(status.r_count), 3)
            self.assertEqual(ctx.get(reg.r_count), 1)

            # A read aborted before the last chunk of the register is read consumes
            # nothing; the bridge returns to its idle state and a subsequent normal read
            # behaves as if the aborted access never happened.
            ctx.set(status.data, 0b11)
            await do_aborted_read(ctx, adr=0, sel=0b1111, abort_after=1)
            self.assertEqual(ctx.get(status.r_count), 3)
            self.assertEqual(ctx.get(status.data), 0b11)
            data = await do_read(ctx, adr=0, sel=0b1111)
            self.assertEqual(data, 0x00000003)
            self.assertEqual(ctx.get(status.r_count), 4)
            self.assertEqual(ctx.get(status.data), 0)

            # Reading the register byte by byte (a legal access order different from the
            # wide read) completes with the same definition: the device is notified exactly
            # once, when the last chunk of the register is read.
            ctx.set(status.data, 0x0203) # two events, one in each byte
            data = await do_read(ctx, adr=0, sel=0b0001)
            self.assertEqual(data, 0x00000003)
            self.assertEqual(ctx.get(status.r_count), 4)
            self.assertEqual(ctx.get(status.data), 0x0203)
            data = await do_read(ctx, adr=0, sel=0b0010)
            self.assertEqual(data, 0x00000200)
            self.assertEqual(ctx.get(status.r_count), 5)
            self.assertEqual(ctx.get(status.data), 0)

            # Back-to-back normal reads each consume the status exactly once.
            ctx.set(status.data, 0b11)
            data = await do_read(ctx, adr=0, sel=0b1111)
            self.assertEqual(data, 0x00000003)
            ctx.set(status.data, 0b01)
            data = await do_read(ctx, adr=0, sel=0b1111)
            self.assertEqual(data, 0x00000001)
            self.assertEqual(ctx.get(status.r_count), 7)
            self.assertEqual(ctx.get(status.data), 0)

        m = Module()
        m.submodules.status = status
        m.submodules.reg = reg
        m.submodules.mux = mux
        m.submodules.dut = dut

        sim = Simulator(m)
        sim.add_clock(1e-6)
        sim.add_testbench(testbench)
        with sim.write_vcd(vcd_file="test_csr_wishbone_read_side_effects.vcd"):
            sim.run()
