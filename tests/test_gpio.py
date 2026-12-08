# amaranth: UnusedElaboratable=no

import unittest
from amaranth import *
from amaranth.sim import *

from amaranth_soc import gpio


class PeripheralTestCase(unittest.TestCase):
    def test_init(self):
        dut_1 = gpio.Peripheral(pin_count=4, addr_width=2, data_width=8)
        self.assertEqual(dut_1.pin_count, 4)
        self.assertEqual(dut_1.input_stages, 2)
        self.assertEqual(dut_1.bus.addr_width, 2)
        self.assertEqual(dut_1.bus.data_width, 8)
        dut_2 = gpio.Peripheral(pin_count=1, addr_width=8, data_width=16, input_stages=3)
        self.assertEqual(dut_2.pin_count, 1)
        self.assertEqual(dut_2.input_stages, 3)
        self.assertEqual(dut_2.bus.addr_width, 8)
        self.assertEqual(dut_2.bus.data_width, 16)

    def test_init_wrong_pin_count(self):
        with self.assertRaisesRegex(TypeError,
                r"Pin count must be a positive integer, not 'foo'"):
            gpio.Peripheral(pin_count="foo", addr_width=2, data_width=8)
        with self.assertRaisesRegex(TypeError,
                r"Pin count must be a positive integer, not 0"):
            gpio.Peripheral(pin_count=0, addr_width=2, data_width=8)

    def test_init_wrong_input_stages(self):
        with self.assertRaisesRegex(TypeError,
                r"Input stages must be a non-negative integer, not 'foo'"):
            gpio.Peripheral(pin_count=1, addr_width=2, data_width=8, input_stages="foo")
        with self.assertRaisesRegex(TypeError,
                r"Input stages must be a non-negative integer, not -1"):
            gpio.Peripheral(pin_count=1, addr_width=2, data_width=8, input_stages=-1)

    async def _csr_access(self, ctx, dut, addr, r_stb=0, w_stb=0, w_data=0, r_data=0):
        ctx.set(dut.bus.addr, addr)
        ctx.set(dut.bus.r_stb, r_stb)
        ctx.set(dut.bus.w_stb, w_stb)
        ctx.set(dut.bus.w_data, w_data)
        await ctx.tick()
        if r_stb:
            self.assertEqual(ctx.get(dut.bus.r_data), r_data)
        ctx.set(dut.bus.r_stb, 0)
        ctx.set(dut.bus.w_stb, 0)

    def test_sim(self):
        dut = gpio.Peripheral(pin_count=4, addr_width=2, data_width=8)

        mode_addr   = 0x0
        input_addr  = 0x1
        output_addr = 0x2
        setclr_addr = 0x3

        async def testbench(ctx):
            # INPUT_ONLY mode =====================================================================

            # - read Mode:
            await self._csr_access(ctx, dut, mode_addr, r_stb=1, r_data=0b00000000)
            for n in range(4):
                self.assertEqual(ctx.get(dut.alt_mode[n]), 0)
                self.assertEqual(ctx.get(dut.pins[n].oe), 0)
                self.assertEqual(ctx.get(dut.pins[n].o), 0)

            # - read Input:
            ctx.set(dut.pins[1].i, 1)
            ctx.set(dut.pins[3].i, 1)
            await self._csr_access(ctx, dut, input_addr, r_stb=1, r_data=0x0)
            ctx.set(dut.pins[1].i, 0)
            ctx.set(dut.pins[3].i, 0)
            await self._csr_access(ctx, dut, input_addr, r_stb=1, r_data=0x0)
            await self._csr_access(ctx, dut, input_addr, r_stb=1, r_data=0xa)
            await self._csr_access(ctx, dut, input_addr, r_stb=1, r_data=0x0)

            # - write 0xf to Output:
            await self._csr_access(ctx, dut, output_addr, r_stb=1, r_data=0x0, w_stb=1, w_data=0xf)
            await ctx.tick()
            for n in range(4):
                self.assertEqual(ctx.get(dut.pins[n].oe), 0)
                self.assertEqual(ctx.get(dut.pins[n].o), 1)

            # - write 0x22 to SetClr (clear pins[0] and pins[2]):
            await self._csr_access(ctx, dut, setclr_addr, w_stb=1, w_data=0x22)
            await ctx.tick()
            for n in range(4):
                self.assertEqual(ctx.get(dut.pins[n].oe), 0)
            self.assertEqual(ctx.get(dut.pins[0].o), 0)
            self.assertEqual(ctx.get(dut.pins[1].o), 1)
            self.assertEqual(ctx.get(dut.pins[2].o), 0)
            self.assertEqual(ctx.get(dut.pins[3].o), 1)

            # - write 0x0 to Output:
            await self._csr_access(ctx, dut, output_addr, r_stb=1, r_data=0xa, w_stb=1, w_data=0x0)
            await ctx.tick()
            for n in range(4):
                self.assertEqual(ctx.get(dut.pins[n].oe), 0)
                self.assertEqual(ctx.get(dut.pins[n].o), 0)

            # - write 0x44 to SetClr (set pins[1] and pins[3]):
            await self._csr_access(ctx, dut, setclr_addr, w_stb=1, w_data=0x44)
            await ctx.tick()
            for n in range(4):
                self.assertEqual(ctx.get(dut.pins[n].oe), 0)
            self.assertEqual(ctx.get(dut.pins[0].o), 0)
            self.assertEqual(ctx.get(dut.pins[1].o), 1)
            self.assertEqual(ctx.get(dut.pins[2].o), 0)
            self.assertEqual(ctx.get(dut.pins[3].o), 1)

            # - write 0x0 to Output:
            await self._csr_access(ctx, dut, output_addr, r_stb=1, r_data=0xa, w_stb=1, w_data=0x0)
            await ctx.tick()
            for n in range(4):
                self.assertEqual(ctx.get(dut.pins[n].oe), 0)
                self.assertEqual(ctx.get(dut.pins[n].o), 0)

            # - write 0xff to SetClr (no-op):
            await self._csr_access(ctx, dut, setclr_addr, w_stb=1, w_data=0xff)
            await ctx.tick()
            for n in range(4):
                self.assertEqual(ctx.get(dut.pins[n].oe), 0)
                self.assertEqual(ctx.get(dut.pins[n].o), 0)

            # PUSH_PULL mode ======================================================================

            # - write Mode:
            await self._csr_access(ctx, dut, mode_addr, w_stb=1, w_data=0b01010101)
            await ctx.tick()
            for n in range(4):
                self.assertEqual(ctx.get(dut.alt_mode[n]), 0)
                self.assertEqual(ctx.get(dut.pins[n].oe), 1)
                self.assertEqual(ctx.get(dut.pins[n].o), 0)

            # - read Input:
            ctx.set(dut.pins[1].i, 1)
            ctx.set(dut.pins[3].i, 1)
            await self._csr_access(ctx, dut, input_addr, r_stb=1, r_data=0x0)
            ctx.set(dut.pins[1].i, 0)
            ctx.set(dut.pins[3].i, 0)
            await self._csr_access(ctx, dut, input_addr, r_stb=1, r_data=0x0)
            await self._csr_access(ctx, dut, input_addr, r_stb=1, r_data=0xa)
            await self._csr_access(ctx, dut, input_addr, r_stb=1, r_data=0x0)

            # - write 0xf to Output:
            await self._csr_access(ctx, dut, output_addr, r_stb=1, r_data=0x0, w_stb=1, w_data=0xf)
            await ctx.tick()
            for n in range(4):
                self.assertEqual(ctx.get(dut.pins[n].oe), 1)
                self.assertEqual(ctx.get(dut.pins[n].o), 1)

            # - write 0x22 to SetClr (clear pins[0] and pins[2]):
            await self._csr_access(ctx, dut, setclr_addr, w_stb=1, w_data=0x22)
            await ctx.tick()
            for n in range(4):
                self.assertEqual(ctx.get(dut.pins[n].oe), 1)
            self.assertEqual(ctx.get(dut.pins[0].o), 0)
            self.assertEqual(ctx.get(dut.pins[1].o), 1)
            self.assertEqual(ctx.get(dut.pins[2].o), 0)
            self.assertEqual(ctx.get(dut.pins[3].o), 1)

            # - write 0x0 to Output:
            await self._csr_access(ctx, dut, output_addr, r_stb=1, r_data=0xa, w_stb=1, w_data=0x0)
            await ctx.tick()
            for n in range(4):
                self.assertEqual(ctx.get(dut.pins[n].oe), 1)
                self.assertEqual(ctx.get(dut.pins[n].o), 0)

            # - write 0x44 to SetClr (set pins[1] and pins[3]):
            await self._csr_access(ctx, dut, setclr_addr, w_stb=1, w_data=0x44)
            await ctx.tick()
            for n in range(4):
                self.assertEqual(ctx.get(dut.pins[n].oe), 1)
            self.assertEqual(ctx.get(dut.pins[0].o), 0)
            self.assertEqual(ctx.get(dut.pins[1].o), 1)
            self.assertEqual(ctx.get(dut.pins[2].o), 0)
            self.assertEqual(ctx.get(dut.pins[3].o), 1)

            # - write 0x0 to Output:
            await self._csr_access(ctx, dut, output_addr, r_stb=1, r_data=0xa, w_stb=1, w_data=0x0)
            await ctx.tick()
            for n in range(4):
                self.assertEqual(ctx.get(dut.pins[n].oe), 1)
                self.assertEqual(ctx.get(dut.pins[n].o), 0)

            # - write 0xff to SetClr (no-op):
            await self._csr_access(ctx, dut, setclr_addr, w_stb=1, w_data=0xff)
            await ctx.tick()
            for n in range(4):
                self.assertEqual(ctx.get(dut.pins[n].oe), 1)
                self.assertEqual(ctx.get(dut.pins[n].o), 0)

            # OPEN_DRAIN mode =====================================================================

            # - write Mode:
            await self._csr_access(ctx, dut, mode_addr, w_stb=1, w_data=0b10101010)
            await ctx.tick()
            for n in range(4):
                self.assertEqual(ctx.get(dut.alt_mode[n]), 0)
                self.assertEqual(ctx.get(dut.pins[n].oe), 1)
                self.assertEqual(ctx.get(dut.pins[n].o), 0)

            # - read Input:
            ctx.set(dut.pins[1].i, 1)
            ctx.set(dut.pins[3].i, 1)
            await self._csr_access(ctx, dut, input_addr, r_stb=1, r_data=0x0)
            ctx.set(dut.pins[1].i, 0)
            ctx.set(dut.pins[3].i, 0)
            await self._csr_access(ctx, dut, input_addr, r_stb=1, r_data=0x0)
            await self._csr_access(ctx, dut, input_addr, r_stb=1, r_data=0xa)
            await self._csr_access(ctx, dut, input_addr, r_stb=1, r_data=0x0)

            # - write 0xf to Output:
            await self._csr_access(ctx, dut, output_addr, r_stb=1, r_data=0x0, w_stb=1, w_data=0xf)
            await ctx.tick()
            for n in range(4):
                self.assertEqual(ctx.get(dut.pins[n].oe), 0)
                self.assertEqual(ctx.get(dut.pins[n].o), 0)

            # - write 0x22 to SetClr (clear pins[0] and pins[2]):
            await self._csr_access(ctx, dut, setclr_addr, w_stb=1, w_data=0x22)
            await ctx.tick()
            self.assertEqual(ctx.get(dut.pins[0].oe), 1)
            self.assertEqual(ctx.get(dut.pins[1].oe), 0)
            self.assertEqual(ctx.get(dut.pins[2].oe), 1)
            self.assertEqual(ctx.get(dut.pins[3].oe), 0)
            for n in range(4):
                self.assertEqual(ctx.get(dut.pins[n].o), 0)

            # - write 0x0 to Output:
            await self._csr_access(ctx, dut, output_addr, r_stb=1, r_data=0xa, w_stb=1, w_data=0x0)
            await ctx.tick()
            for n in range(4):
                self.assertEqual(ctx.get(dut.pins[n].oe), 1)
                self.assertEqual(ctx.get(dut.pins[n].o), 0)

            # - write 0x44 to SetClr (set pins[1] and pins[3]):
            await self._csr_access(ctx, dut, setclr_addr, w_stb=1, w_data=0x44)
            await ctx.tick()
            self.assertEqual(ctx.get(dut.pins[0].oe), 1)
            self.assertEqual(ctx.get(dut.pins[1].oe), 0)
            self.assertEqual(ctx.get(dut.pins[2].oe), 1)
            self.assertEqual(ctx.get(dut.pins[3].oe), 0)
            for n in range(4):
                self.assertEqual(ctx.get(dut.pins[n].o), 0)

            # - write 0x0 to Output:
            await self._csr_access(ctx, dut, output_addr, r_stb=1, r_data=0xa, w_stb=1, w_data=0x0)
            await ctx.tick()
            for n in range(4):
                self.assertEqual(ctx.get(dut.pins[n].oe), 1)
                self.assertEqual(ctx.get(dut.pins[n].o), 0)

            # - write 0xff to SetClr (no-op):
            await self._csr_access(ctx, dut, setclr_addr, w_stb=1, w_data=0xff)
            await ctx.tick()
            for n in range(4):
                self.assertEqual(ctx.get(dut.pins[n].oe), 1)
                self.assertEqual(ctx.get(dut.pins[n].o), 0)

            # ALTERNATE mode ======================================================================

            # - write Mode:
            await self._csr_access(ctx, dut, mode_addr, w_stb=1, w_data=0b11111111)
            await ctx.tick()
            for n in range(4):
                self.assertEqual(ctx.get(dut.alt_mode[n]), 1)
                self.assertEqual(ctx.get(dut.pins[n].oe), 0)
                self.assertEqual(ctx.get(dut.pins[n].o), 0)

            # - read Input:
            ctx.set(dut.pins[1].i, 1)
            ctx.set(dut.pins[3].i, 1)
            await self._csr_access(ctx, dut, input_addr, r_stb=1, r_data=0x0)
            ctx.set(dut.pins[1].i, 0)
            ctx.set(dut.pins[3].i, 0)
            await self._csr_access(ctx, dut, input_addr, r_stb=1, r_data=0x0)
            await self._csr_access(ctx, dut, input_addr, r_stb=1, r_data=0xa)
            await self._csr_access(ctx, dut, input_addr, r_stb=1, r_data=0x0)

            # - write 0xf to Output:
            await self._csr_access(ctx, dut, output_addr, r_stb=1, r_data=0x0, w_stb=1, w_data=0xf)
            await ctx.tick()
            for n in range(4):
                self.assertEqual(ctx.get(dut.pins[n].oe), 0)
                self.assertEqual(ctx.get(dut.pins[n].o), 1)

            # - write 0x22 to SetClr (clear pins[0] and pins[2]):
            await self._csr_access(ctx, dut, setclr_addr, w_stb=1, w_data=0x22)
            await ctx.tick()
            for n in range(4):
                self.assertEqual(ctx.get(dut.pins[n].oe), 0)
            self.assertEqual(ctx.get(dut.pins[0].o), 0)
            self.assertEqual(ctx.get(dut.pins[1].o), 1)
            self.assertEqual(ctx.get(dut.pins[2].o), 0)
            self.assertEqual(ctx.get(dut.pins[3].o), 1)

            # - write 0x0 to Output:
            await self._csr_access(ctx, dut, output_addr, r_stb=1, r_data=0xa, w_stb=1, w_data=0x0)
            await ctx.tick()
            for n in range(4):
                self.assertEqual(ctx.get(dut.pins[n].oe), 0)
                self.assertEqual(ctx.get(dut.pins[n].o), 0)

            # - write 0x44 to SetClr (set pins[1] and pins[3]):
            await self._csr_access(ctx, dut, setclr_addr, w_stb=1, w_data=0x44)
            await ctx.tick()
            for n in range(4):
                self.assertEqual(ctx.get(dut.pins[n].oe), 0)
            self.assertEqual(ctx.get(dut.pins[0].o), 0)
            self.assertEqual(ctx.get(dut.pins[1].o), 1)
            self.assertEqual(ctx.get(dut.pins[2].o), 0)
            self.assertEqual(ctx.get(dut.pins[3].o), 1)

            # - write 0x0 to Output:
            await self._csr_access(ctx, dut, output_addr, r_stb=1, r_data=0xa, w_stb=1, w_data=0x0)
            await ctx.tick()
            for n in range(4):
                self.assertEqual(ctx.get(dut.pins[n].oe), 0)
                self.assertEqual(ctx.get(dut.pins[n].o), 0)

            # - write 0xff to SetClr (no-op):
            await self._csr_access(ctx, dut, setclr_addr, w_stb=1, w_data=0xff)
            await ctx.tick()
            for n in range(4):
                self.assertEqual(ctx.get(dut.pins[n].oe), 0)
                self.assertEqual(ctx.get(dut.pins[n].o), 0)

        sim = Simulator(dut)
        sim.add_clock(1e-6)
        sim.add_testbench(testbench)
        with sim.write_vcd(vcd_file="test.vcd"):
            sim.run()

    def test_sim_without_input_sync(self):
        dut = gpio.Peripheral(pin_count=4, addr_width=2, data_width=8, input_stages=0)
        input_addr = 0x1

        async def testbench(ctx):
            await self._csr_access(ctx, dut, input_addr, r_stb=1, r_data=0x0)
            ctx.set(dut.pins[1].i, 1)
            ctx.set(dut.pins[3].i, 1)
            await self._csr_access(ctx, dut, input_addr, r_stb=1, r_data=0xa)
            ctx.set(dut.pins[1].i, 0)
            ctx.set(dut.pins[3].i, 0)
            await self._csr_access(ctx, dut, input_addr, r_stb=1, r_data=0x0)

        sim = Simulator(dut)
        sim.add_clock(1e-6)
        sim.add_testbench(testbench)
        with sim.write_vcd(vcd_file="test.vcd"):
            sim.run()


class PeripheralDebounceTestCase(unittest.TestCase):
    mode_addr     = 0x0
    input_addr    = 0x1
    debounce_addr = 0x4
    change_addr   = 0x5

    def _dut(self, *, input_stages=0, debounce_width=8):
        return gpio.Peripheral(pin_count=4, addr_width=3, data_width=32,
                               input_stages=input_stages, debounce_width=debounce_width)

    async def _csr_write(self, ctx, dut, addr, data):
        ctx.set(dut.bus.addr, addr)
        ctx.set(dut.bus.w_stb, 1)
        ctx.set(dut.bus.w_data, data)
        await ctx.tick()
        ctx.set(dut.bus.w_stb, 0)
        await ctx.tick()

    async def _csr_read(self, ctx, dut, addr):
        ctx.set(dut.bus.addr, addr)
        ctx.set(dut.bus.r_stb, 1)
        await ctx.tick()
        data = ctx.get(dut.bus.r_data)
        ctx.set(dut.bus.r_stb, 0)
        await ctx.tick()
        return data

    def test_init_debounce_widths(self):
        dut = gpio.Peripheral(pin_count=3, addr_width=4, data_width=8,
                              debounce_width=(3, 8, 2))
        self.assertEqual(dut.debounce_widths, (3, 8, 2))
        self.assertEqual(dut.debounce_width, (3, 8, 2))

        dut = gpio.Peripheral(pin_count=3, addr_width=4, data_width=8,
                              debounce_width=4)
        self.assertEqual(dut.debounce_widths, (4, 4, 4))
        self.assertEqual(dut.debounce_width, 4)

        with self.assertRaisesRegex(TypeError,
                r"Debounce widths must contain one width for each pin"):
            gpio.Peripheral(pin_count=3, addr_width=4, data_width=8,
                            debounce_width=(3, 8))

    def test_waveform_glitch_and_bypass(self):
        dut = self._dut()

        async def testbench(ctx):
            # pins[0] needs 3 samples, pins[1] needs 4 samples, and pins[2] is not debounced.
            await self._csr_write(ctx, dut, self.debounce_addr, 0x00000403)
            self.assertEqual(await self._csr_read(ctx, dut, self.debounce_addr), 0x00000403)

            for _ in range(2):
                ctx.set(dut.pins[0].i, 1)
                ctx.set(dut.pins[1].i, 1)
                await ctx.tick()

            # pins[0] has just reached its stable duration, while pins[1] is one sample short.
            await ctx.tick()
            self.assertEqual(ctx.get(dut._input.f.pin[0].r_data), 1)
            self.assertEqual(ctx.get(dut._input.f.pin[1].r_data), 0)
            self.assertEqual(ctx.get(dut._change.f.pin[0].data), 1)
            self.assertEqual(ctx.get(dut._change.f.pin[1].data), 0)

            ctx.set(dut.pins[1].i, 0)
            await ctx.tick()
            self.assertEqual(ctx.get(dut._input.f.pin[1].r_data), 0)
            self.assertEqual(ctx.get(dut._change.f.pin[1].data), 0)

            self.assertEqual(await self._csr_read(ctx, dut, self.input_addr),  0b0001)
            self.assertEqual(await self._csr_read(ctx, dut, self.change_addr), 0b0001)

            # A confirmed high value must survive a one-cycle low glitch.
            ctx.set(dut.pins[0].i, 0)
            await ctx.tick()
            self.assertEqual(ctx.get(dut._input.f.pin[0].r_data), 1)
            self.assertEqual(ctx.get(dut._change.f.pin[0].data), 1)
            ctx.set(dut.pins[0].i, 1)
            await ctx.tick()
            self.assertEqual(ctx.get(dut._input.f.pin[0].r_data), 1)
            self.assertEqual(ctx.get(dut._change.f.pin[0].data), 1)

            # pins[1] now stays high for its full four-sample duration.
            ctx.set(dut.pins[1].i, 1)
            for _ in range(4):
                await ctx.tick()
            self.assertEqual(ctx.get(dut._input.f.pin[0].r_data), 1)
            self.assertEqual(ctx.get(dut._input.f.pin[1].r_data), 1)
            self.assertEqual(ctx.get(dut._change.f.pin[0].data), 1)
            self.assertEqual(ctx.get(dut._change.f.pin[1].data), 1)

            # pins[2] bypasses debouncing, so every one-cycle change is visible immediately.
            for level in (1, 0, 1, 0):
                ctx.set(dut.pins[2].i, level)
                await ctx.tick()
                self.assertEqual(ctx.get(dut._input.f.pin[2].r_data), level)

        sim = Simulator(dut)
        sim.add_clock(1e-6)
        sim.add_testbench(testbench)
        with sim.write_vcd(vcd_file="test.vcd"):
            sim.run()

    def test_config_isolation_and_output_flush(self):
        dut = self._dut()

        async def testbench(ctx):
            await self._csr_write(ctx, dut, self.debounce_addr, 0x00000303)
            ctx.set(dut.pins[0].i, 1)
            ctx.set(dut.pins[1].i, 1)
            await ctx.tick()
            await ctx.tick()

            # Changing pins[1] resets only pins[1]. pins[0] still reaches its three-sample
            # duration on this write cycle.
            await self._csr_write(ctx, dut, self.debounce_addr, 0x00000503)
            self.assertEqual(ctx.get(dut._input.f.pin[0].r_data), 1)
            self.assertEqual(ctx.get(dut._input.f.pin[1].r_data), 0)
            self.assertEqual(ctx.get(dut._change.f.pin[0].data), 1)
            self.assertEqual(ctx.get(dut._change.f.pin[1].data), 0)

            for _ in range(5):
                await ctx.tick()
            self.assertEqual(ctx.get(dut._input.f.pin[1].r_data), 1)
            self.assertEqual(ctx.get(dut._change.f.pin[1].data), 1)

            # Switching to output flushes any partial input count. During output, the stable
            # value is held, and returning to input starts a fresh debounce period.
            await self._csr_write(ctx, dut, self.mode_addr, 0b00000001)
            self.assertEqual(ctx.get(dut.pins[0].oe), 1)
            ctx.set(dut.pins[0].i, 0)
            for _ in range(6):
                await ctx.tick()
            self.assertEqual(ctx.get(dut._input.f.pin[0].r_data), 1)

            await self._csr_write(ctx, dut, self.mode_addr, 0b00000000)
            self.assertEqual(ctx.get(dut.pins[0].oe), 0)
            self.assertEqual(ctx.get(dut._input.f.pin[0].r_data), 1)
            await ctx.tick()
            await ctx.tick()
            self.assertEqual(ctx.get(dut._input.f.pin[0].r_data), 1)
            await ctx.tick()
            self.assertEqual(ctx.get(dut._input.f.pin[0].r_data), 0)

        sim = Simulator(dut)
        sim.add_clock(1e-6)
        sim.add_testbench(testbench)
        with sim.write_vcd(vcd_file="test.vcd"):
            sim.run()
