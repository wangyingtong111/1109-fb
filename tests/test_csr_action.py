import unittest
from functools import reduce
from operator import or_

from amaranth import *
from amaranth.sim import Simulator

from minerva.csr.action import WARL, WLRL, WPRI
from minerva.csr.reg import Register, Field
from minerva.units.exception import MCAUSE


def _simulate(elaboratable, testbench):
    sim = Simulator(elaboratable)
    sim.add_clock(1e-6)
    sim.add_testbench(testbench)
    sim.run()


class _FieldHarness(Elaboratable):
    """Owns a single field action so it is fully elaborated and connected."""
    def __init__(self, field):
        self.field = field

    def elaborate(self, platform):
        m = Module()
        m.submodules.field = self.field
        return m


def _drive(field, ctx, *, hw_en=0, hw_data=0, sw_en=0, sw_data=0, legal=None):
    ctx.set(field.w_en, hw_en)
    ctx.set(field.w_data, hw_data)
    if hasattr(field, "w_legal"):
        ctx.set(field.w_legal, 1 if legal is None else legal)
    ctx.set(field.port.w_wp_en, sw_en)
    ctx.set(field.port.w_wp_data, sw_data)


class FieldActionArbitrationTestCase(unittest.TestCase):
    def test_hardware_wins_on_simultaneous_write(self):
        # The small example from the issue: hardware offers 2, software offers 14.
        dut = WARL(4, init=0)

        async def testbench(ctx):
            _drive(dut, ctx, hw_en=1, hw_data=2, sw_en=1, sw_data=14)
            # The execution report, sampled in the conflict cycle, must name the hardware value.
            self.assertEqual(ctx.get(dut.w_rvfi_wdata), 2)
            self.assertEqual(ctx.get(dut.w_rvfi_wmask), 0b1111)
            await ctx.tick()
            _drive(dut, ctx)
            # The next storage read must equal exactly what the report described.
            self.assertEqual(ctx.get(dut.x_data), 2)
            self.assertEqual(ctx.get(dut.port.x_rp_data), 2)

        _simulate(_FieldHarness(dut), testbench)

    def test_software_write_alone(self):
        dut = WARL(4, init=0)

        async def testbench(ctx):
            _drive(dut, ctx, sw_en=1, sw_data=14)
            self.assertEqual(ctx.get(dut.w_rvfi_wdata), 14)
            self.assertEqual(ctx.get(dut.w_rvfi_wmask), 0b1111)
            await ctx.tick()
            _drive(dut, ctx)
            self.assertEqual(ctx.get(dut.x_data), 14)

        _simulate(_FieldHarness(dut), testbench)

    def test_hardware_write_alone(self):
        dut = WARL(4, init=0)

        async def testbench(ctx):
            _drive(dut, ctx, hw_en=1, hw_data=2)
            self.assertEqual(ctx.get(dut.w_rvfi_wdata), 2)
            self.assertEqual(ctx.get(dut.w_rvfi_wmask), 0b1111)
            await ctx.tick()
            _drive(dut, ctx)
            self.assertEqual(ctx.get(dut.x_data), 2)

        _simulate(_FieldHarness(dut), testbench)

    def test_no_write_keeps_storage_and_clears_mask(self):
        dut = WARL(4, init=0)

        async def testbench(ctx):
            _drive(dut, ctx, sw_en=1, sw_data=9)
            await ctx.tick()
            _drive(dut, ctx)
            await ctx.tick()
            self.assertEqual(ctx.get(dut.x_data), 9)
            # No request means no write-completion evidence.
            self.assertEqual(ctx.get(dut.w_rvfi_wmask), 0)
            for _ in range(3):
                await ctx.tick()
            self.assertEqual(ctx.get(dut.x_data), 9)
            self.assertEqual(ctx.get(dut.w_rvfi_wmask), 0)

        _simulate(_FieldHarness(dut), testbench)

    def test_write_equal_to_old_value_is_still_reported(self):
        # Re-writing the current value must remain an observable, committed write: the mask is
        # set even though the stored number does not change.
        dut = WARL(4, init=0)

        async def testbench(ctx):
            _drive(dut, ctx, sw_en=1, sw_data=5)
            await ctx.tick()
            _drive(dut, ctx)
            self.assertEqual(ctx.get(dut.x_data), 5)
            # Re-write the identical value and inspect the report before the edge.
            _drive(dut, ctx, sw_en=1, sw_data=5)
            self.assertEqual(ctx.get(dut.w_rvfi_wmask), 0b1111)
            self.assertEqual(ctx.get(dut.w_rvfi_wdata), 5)
            await ctx.tick()
            _drive(dut, ctx)
            self.assertEqual(ctx.get(dut.x_data), 5)

        _simulate(_FieldHarness(dut), testbench)

    def test_repeated_equal_writes_and_waits_keep_state_stable(self):
        # Arbitration is purely combinational: many identical writes then a long idle wait keep
        # the single storage element stable and never raise a mask while idle.
        dut = WARL(4, init=0)

        async def testbench(ctx):
            for _ in range(8):
                _drive(dut, ctx, hw_en=1, hw_data=7, sw_en=1, sw_data=7)
                await ctx.tick()
            self.assertEqual(ctx.get(dut.x_data), 7)
            _drive(dut, ctx)
            for _ in range(16):
                await ctx.tick()
            self.assertEqual(ctx.get(dut.x_data), 7)
            self.assertEqual(ctx.get(dut.w_rvfi_wmask), 0)

        _simulate(_FieldHarness(dut), testbench)

    def test_reset_restores_init(self):
        # The storage's reset value is its ``init``: a freshly elaborated field reads ``init``
        # before any write, and a write then takes effect deterministically (no half-applied
        # update survives the reset that produced the init value).
        dut = WARL(4, init=10)

        async def reads_init(ctx):
            self.assertEqual(ctx.get(dut.x_data), 10)

        _simulate(_FieldHarness(dut), reads_init)

        async def write_then_check(ctx):
            _drive(dut, ctx, hw_en=1, hw_data=3)
            await ctx.tick()
            _drive(dut, ctx)
            await ctx.tick()
            self.assertEqual(ctx.get(dut.x_data), 3)

        _simulate(_FieldHarness(dut), write_then_check)


class WLRLegalityTestCase(unittest.TestCase):
    def test_supported_encoding_is_accepted(self):
        dut = WLRL(4, init=1)

        async def testbench(ctx):
            _drive(dut, ctx, sw_en=1, sw_data=5, legal=1)
            self.assertEqual(ctx.get(dut.port.m_wp_rdy), 1)
            self.assertEqual(ctx.get(dut.w_rvfi_wmask), 0b1111)
            await ctx.tick()
            _drive(dut, ctx)
            self.assertEqual(ctx.get(dut.x_data), 5)

        _simulate(_FieldHarness(dut), testbench)

    def test_unsupported_encoding_is_rejected_consistently(self):
        # A reserved / unsupported encoding must leave the storage untouched, raise no write
        # completion evidence and report not-ready (surfaced as m_wp_err by the register bank).
        dut = WLRL(4, init=1)

        async def testbench(ctx):
            _drive(dut, ctx, sw_en=1, sw_data=12, legal=0)
            self.assertEqual(ctx.get(dut.port.m_wp_rdy), 0)
            self.assertEqual(ctx.get(dut.w_rvfi_wmask), 0)
            await ctx.tick()
            _drive(dut, ctx, legal=0)
            self.assertEqual(ctx.get(dut.x_data), 1)
            self.assertEqual(ctx.get(dut.w_rvfi_wmask), 0)

        _simulate(_FieldHarness(dut), testbench)

    def test_hardware_update_bypasses_legality_gate(self):
        # The legality gate only constrains software writes; a hardware update is always taken.
        dut = WLRL(4, init=1)

        async def testbench(ctx):
            _drive(dut, ctx, hw_en=1, hw_data=6, sw_en=1, sw_data=12, legal=0)
            self.assertEqual(ctx.get(dut.w_rvfi_wdata), 6)
            self.assertEqual(ctx.get(dut.w_rvfi_wmask), 0b1111)
            await ctx.tick()
            _drive(dut, ctx, legal=0)
            self.assertEqual(ctx.get(dut.x_data), 6)

        _simulate(_FieldHarness(dut), testbench)


class _AdjacentRegister(Register):
    """Two adjacent WARL fields (4 bits + 28 bits)."""
    def __init__(self):
        super().__init__({
            "lo": Field(WARL, 4),
            "hi": Field(WARL, 28),
        })


class AdjacentFieldsTestCase(unittest.TestCase):
    def test_fields_keep_independent_masks_and_data(self):
        dut = _AdjacentRegister()

        async def testbench(ctx):
            ctx.set(dut.w_wp_en, 1)
            ctx.set(dut.w_wp_data, (0xA << 0) | (0x123 << 4))
            ctx.set(dut.m_wp_data, 0)
            # The register-level report concatenates each field's data and mask by slice.
            self.assertEqual(ctx.get(dut.w_rvfi_wmask), 0xFFFFFFFF)
            self.assertEqual(ctx.get(dut.w_rvfi_wdata),
                             (0xA << 0) | (0x123 << 4))
            await ctx.tick()
            ctx.set(dut.w_wp_en, 0)
            rdata = ctx.get(dut.x_rp_data)
            self.assertEqual(rdata & 0xF, 0xA)
            self.assertEqual((rdata >> 4) & 0xFFFFFFF, 0x123)

        _simulate(dut, testbench)

    def test_one_field_hardware_other_software(self):
        # Adjacent fields arbitrate independently: lo takes a hardware value while hi takes a
        # software value on the same edge, and each reports its own slice of data/mask.
        dut = _AdjacentRegister()
        lo = dut.f.lo

        async def testbench(ctx):
            ctx.set(lo.w_en, 1)
            ctx.set(lo.w_data, 0b1010)
            ctx.set(dut.w_wp_en, 1)
            ctx.set(dut.w_wp_data, (0b1100 << 0) | (0x42 << 4))
            ctx.set(dut.m_wp_data, 0)
            wdata = ctx.get(dut.w_rvfi_wdata)
            self.assertEqual(wdata & 0xF, 0b1010)            # lo: hardware wins
            self.assertEqual((wdata >> 4) & 0xFFFFFFF, 0x42) # hi: software
            self.assertEqual(ctx.get(dut.w_rvfi_wmask), 0xFFFFFFFF)
            await ctx.tick()
            ctx.set(lo.w_en, 0)
            ctx.set(dut.w_wp_en, 0)
            rdata = ctx.get(dut.x_rp_data)
            self.assertEqual(rdata & 0xF, 0b1010)
            self.assertEqual((rdata >> 4) & 0xFFFFFFF, 0x42)

        _simulate(dut, testbench)


class _MixedRegister(Register):
    """A 1-bit WARL field next to a 31-bit WPRI field, mirroring a typical status register."""
    def __init__(self):
        super().__init__({
            "live": Field(WARL, 1),
            "_reserved": Field(WPRI, 31),
        })


class WPriTestCase(unittest.TestCase):
    def test_wpri_is_not_connected_and_keeps_read_data_zero(self):
        # Inside a register a WPRI field is never wired to the software write port and never
        # drives read data, so writes into reserved bits have neither effect nor an owner.
        dut = _MixedRegister()

        async def testbench(ctx):
            ctx.set(dut.w_wp_en, 1)
            ctx.set(dut.w_wp_data, 0xFFFFFFFF)  # attempt to write reserved bits too
            ctx.set(dut.m_wp_data, 0)
            # The WPRI slice of the report carries no write mask; only the live bit does.
            wmask = ctx.get(dut.w_rvfi_wmask)
            self.assertEqual(wmask & 0xFFFFFFFE, 0)
            self.assertEqual(wmask & 0b1, 0b1)
            await ctx.tick()
            ctx.set(dut.w_wp_en, 0)
            rdata = ctx.get(dut.x_rp_data)
            # Only the live WARL bit (bit 0) is readable; the WPRI bits read back as zero.
            self.assertEqual(rdata, 0b1)

        _simulate(dut, testbench)


class _McauseHarness(Elaboratable):
    """Drives the real MCAUSE WLRL register with the exact legality term used by the
    ExceptionUnit, reproducing how the register bank connects a single-field register."""
    def __init__(self):
        self.reg = MCAUSE()

    def elaborate(self, platform):
        m = Module()
        m.submodules.reg = reg = self.reg
        field = reg.f
        # Identical legality expression to ExceptionUnit.elaborate.
        legal = reduce(or_, (field.port.m_wp_data == code for code in MCAUSE.Code))
        m.d.comb += field.w_legal.eq(legal)
        # Single-field register bank wiring (see Register.elaborate).
        m.d.comb += [
            field.port.m_wp_data.eq(reg.m_wp_data),
            field.port.w_wp_data.eq(reg.w_wp_data),
            field.port.w_wp_en  .eq(reg.w_wp_en),
            field.m_rdy         .eq(0),  # mcause is read-only from the m_wp_rdy perspective
        ]
        return m


class McauseIntegrationTestCase(unittest.TestCase):
    def test_supported_cause_is_written(self):
        dut = _McauseHarness()
        reg = dut.reg
        legal_code = int(MCAUSE.Code.ILLEGAL_INSTRUCTION)

        async def testbench(ctx):
            ctx.set(reg.m_wp_data, legal_code)
            ctx.set(reg.w_wp_data, legal_code)
            ctx.set(reg.w_wp_en, 1)
            await ctx.tick()
            ctx.set(reg.w_wp_en, 0)
            self.assertEqual(ctx.get(reg.x_rp_data), legal_code)

        _simulate(dut, testbench)

    def test_reserved_cause_is_rejected_and_flagged(self):
        dut = _McauseHarness()
        reg = dut.reg
        reserved = 0xDEADBEEF

        async def testbench(ctx):
            # Establish a known, legal baseline first.
            ctx.set(reg.m_wp_data, int(MCAUSE.Code.BREAKPOINT))
            ctx.set(reg.w_wp_data, int(MCAUSE.Code.BREAKPOINT))
            ctx.set(reg.w_wp_en, 1)
            await ctx.tick()
            baseline = ctx.get(reg.x_rp_data)
            # Now attempt a reserved encoding on the same path.
            ctx.set(reg.m_wp_data, reserved)
            ctx.set(reg.w_wp_data, reserved)
            # The bank-level error line must be asserted and the report mask clear.
            self.assertEqual(ctx.get(reg.m_wp_err), 1)
            self.assertEqual(ctx.get(reg.m_wp_rdy), 0)
            self.assertEqual(ctx.get(reg.w_rvfi_wmask), 0)
            await ctx.tick()
            ctx.set(reg.w_wp_en, 0)
            # Storage keeps the previous, legal value.
            self.assertEqual(ctx.get(reg.x_rp_data), baseline)

        _simulate(dut, testbench)


if __name__ == "__main__":
    unittest.main()
