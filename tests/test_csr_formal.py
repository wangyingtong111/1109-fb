import unittest
import warnings

from amaranth import *
from amaranth.hdl import Assert, Cover
from amaranth.back import rtlil

from minerva.csr.action import WARL, WLRL


class WxRLArbitrationSpec(Elaboratable):
    """Formal specification of the hardware/software write arbitration of a storage field.

    The central invariant is that the storage, the visible write mask and the reported write
    data always describe one and the same update: whichever value the field is about to take on
    the next clock edge is exactly the value named by the execution report.
    """
    def __init__(self, legal_port=False):
        self.legal_port = legal_port
        cls = WLRL if legal_port else WARL
        self.dut = cls(4, init=1)

    def elaborate(self, platform):
        m = Module()
        m.submodules.dut = dut = self.dut

        storage = dut._storage
        # Amaranth 0.5 has no ``Past``; keep an explicit one-cycle-delayed copy of the storage.
        prev_storage = Signal.like(storage)
        m.d.sync += prev_storage.eq(storage)

        # Re-derive the expected, arbitrated update exactly as the action does, so the assertion
        # ties the observable report back to a single source of truth.
        sw_we = dut.port.w_wp_en
        if self.legal_port:
            sw_we = sw_we & dut.w_legal
        write_en   = dut.w_en | sw_we
        write_data = Mux(dut.w_en, dut.w_data, dut.port.w_wp_data)

        # Invariant 1: the reported write enable/mask is the single arbitrated enable.
        m.d.comb += Assert(dut._write_en == write_en)
        m.d.comb += Assert(dut.w_rvfi_wmask == write_en.replicate(4))
        # Invariant 2: the reported write data is the arbitrated data.
        m.d.comb += Assert(dut.w_rvfi_wdata == write_data)

        # Invariant 3: next-cycle storage follows precisely the arbitrated update.
        with m.If(write_en):
            m.d.sync += Assert(storage == write_data)
        with m.Else():
            m.d.sync += Assert(storage == prev_storage)

        # Invariant 4 (WLRL only): an unsupported, committed software write never reaches the
        # storage and produces no write-completion evidence, while a hardware update still does.
        if self.legal_port:
            illegal_sw = dut.port.w_wp_en & ~dut.w_legal
            m.d.comb += Assert(~(illegal_sw & ~dut.w_en & dut._write_en))
            m.d.comb += Assert(dut.port.m_wp_rdy == (dut.m_rdy & dut.w_legal))

        # Coverage: the exact conflict from the issue (hw and sw together, distinct values).
        m.d.comb += Cover(dut.w_en & dut.port.w_wp_en &
                          (dut.w_data != dut.port.w_wp_data))
        # Coverage: a write whose value equals the current storage.
        m.d.comb += Cover(dut.port.w_wp_en &
                          (dut.port.w_wp_data == storage))
        return m


class WxRLFormalSpecTestCase(unittest.TestCase):
    def _assert_emits(self, spec):
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            text = rtlil.convert(Fragment.get(spec, platform="formal"), ports=())
        # The invariants must actually be present in the generated design.
        self.assertIn("assert", text)
        self.assertIn("cover", text)

    def test_warl_spec_emits_invariants(self):
        self._assert_emits(WxRLArbitrationSpec(legal_port=False))

    def test_wlrl_spec_emits_invariants(self):
        self._assert_emits(WxRLArbitrationSpec(legal_port=True))


if __name__ == "__main__":
    unittest.main()
