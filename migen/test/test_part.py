import unittest

from migen import *
from migen.fhdl import verilog
from migen.fhdl.tools import list_targets, list_signals
from migen.sim import run_simulation


class TwoEntryDUT(Module):
    """Status word with two input-positioned part-select write ports."""
    def __init__(self, width=8, w=2, reset=0b10101010):
        self.clock_domains.sys = ClockDomain("sys")
        self.status = Signal(width, reset=reset & (2**width - 1))
        self.off_a = Signal(max=width)
        self.off_b = Signal(max=width)
        self.en_a = Signal()
        self.en_b = Signal()
        self.da = Signal(w)
        self.db = Signal(w)
        self.readback = Signal(width)
        self.sync += [
            If(self.en_a, self.status.part(self.off_a, w).eq(self.da)),
            If(self.en_b, self.status.part(self.off_b, w).eq(self.db)),
            self.readback.eq(self.status),
        ]


def write_once(dut, off_a, da, off_b, db):
    yield dut.off_a.eq(off_a)
    yield dut.da.eq(da)
    yield dut.off_b.eq(off_b)
    yield dut.db.eq(db)
    yield dut.en_a.eq(1)
    yield dut.en_b.eq(1)
    yield
    yield dut.en_a.eq(0)
    yield dut.en_b.eq(0)
    yield
    yield


class PartCase(unittest.TestCase):
    def test_list_targets_signals(self):
        dut = TwoEntryDUT()
        f = dut.get_fragment()
        self.assertIn(dut.status, list_targets(f.sync))
        self.assertNotIn(dut.off_a, list_targets(f.sync))
        self.assertNotIn(dut.off_b, list_targets(f.sync))
        self.assertIn(dut.status, list_signals(f))
        self.assertIn(dut.off_a, list_signals(f))

    def test_to_verilog_two_entries(self):
        # two independent entries that may be valid in the same cycle
        # must not prevent circuit generation
        src = verilog.convert(TwoEntryDUT(), ios=set()).main_source
        self.assertIn("status[off_a+:2] <= da;", src)
        self.assertIn("status[off_b+:2] <= db;", src)
        # reset of the status register must be generated
        self.assertIn("status <= ", src)

    def test_to_verilog_constant_offset(self):
        s = Signal(8)
        d = Signal(2)
        m = Module()
        m.sync += s.part(4, 2).eq(d)
        src = verilog.convert(m, ios={d}).main_source
        self.assertIn("s[3'd4+:2] <= d;", src)

    def test_to_verilog_expression_offset(self):
        s = Signal(8)
        o = Signal(max=8)
        d = Signal(2)
        m = Module()
        m.sync += s.part(o + 1, 2).eq(d)
        src = verilog.convert(m, ios={o, d}).main_source
        self.assertIn("+:", src)

    def test_to_verilog_wide(self):
        # physical register bits match declared capacity
        src = verilog.convert(TwoEntryDUT(width=64, w=4, reset=0),
                              ios=set()).main_source
        self.assertIn("reg [63:0] status", src)
        self.assertIn("status[off_a+:4] <= da;", src)

    def test_comb_no_latch(self):
        s = Signal(8, reset=0xaa)
        o = Signal(max=8)
        d = Signal(2)
        m = Module()
        m.comb += s.part(o, 2).eq(d)
        src = verilog.convert(m, ios={o, d}).main_source
        # default assignment must be present so no latch is inferred
        self.assertIn("s <= ", src)

    def test_disjoint_writes(self):
        dut = TwoEntryDUT()
        def gen():
            yield from write_once(dut, 0, 0b11, 4, 0b01)
            self.assertEqual((yield dut.status), 0b10011011)
        run_simulation(dut, gen())

    def test_overlapping_writes(self):
        # later statement wins on the overlap, other bits keep old values
        dut = TwoEntryDUT()
        def gen():
            yield from write_once(dut, 1, 0b00, 2, 0b11)
            self.assertEqual((yield dut.status), 0b10101100)
        run_simulation(dut, gen())

    def test_one_path_paused(self):
        dut = TwoEntryDUT()
        def gen():
            yield dut.off_a.eq(0)
            yield dut.da.eq(0b00)
            yield dut.off_b.eq(4)
            yield dut.db.eq(0b01)
            yield dut.en_a.eq(0)
            yield dut.en_b.eq(1)
            yield
            yield dut.en_b.eq(0)
            yield
            yield
            self.assertEqual((yield dut.status), 0b10011010)
        run_simulation(dut, gen())

    def test_out_of_range_window(self):
        # only the in-range bits of the window are accepted
        dut = TwoEntryDUT()
        def gen():
            yield dut.off_a.eq(7)
            yield dut.da.eq(0b11)
            yield dut.en_a.eq(1)
            yield
            yield dut.en_a.eq(0)
            yield
            yield
            self.assertEqual((yield dut.status), 0b10101010 | (1 << 7))
        run_simulation(dut, gen())

    def test_readback_old_value(self):
        # a synchronous reader still sees the complete old word
        dut = TwoEntryDUT()
        def gen():
            yield dut.off_a.eq(0)
            yield dut.da.eq(0b11)
            yield dut.en_a.eq(1)
            yield
            self.assertEqual((yield dut.readback), 0b10101010)
            yield dut.en_a.eq(0)
            yield
            yield
            self.assertEqual((yield dut.readback), 0b10101011)
        run_simulation(dut, gen())

    def test_reset_no_extra_write(self):
        # while reset is asserted, requested writes are not accepted
        dut = TwoEntryDUT()
        def gen():
            yield from write_once(dut, 0, 0b11, 4, 0b01)
            self.assertEqual((yield dut.status), 0b10011011)
            yield dut.off_a.eq(0)
            yield dut.da.eq(0b00)
            yield dut.en_a.eq(1)
            yield dut.en_b.eq(1)
            yield dut.sys.rst.eq(1)
            yield
            yield
            self.assertEqual((yield dut.status), 0b10101010)
        run_simulation(dut, gen())

    def test_wide_simulation(self):
        dut = TwoEntryDUT(width=64, w=4, reset=0)
        def gen():
            yield from write_once(dut, 60, 0b1010, 0, 0b0101)
            self.assertEqual((yield dut.status), (0b1010 << 60) | 0b0101)
        run_simulation(dut, gen())
