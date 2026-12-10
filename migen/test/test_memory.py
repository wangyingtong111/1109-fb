import unittest

from migen import *
from migen.fhdl import verilog
from migen.fhdl.specials import READ_FIRST, WRITE_FIRST, NO_CHANGE

from migen.test.support import SimCase


class ByteEnableMemory(SimCase, unittest.TestCase):
    """One write-first port with byte write enables and one independent
    read port, both clocked from the same domain."""
    class TestBench(Module):
        def __init__(self, width=32, granularity=8, depth=16):
            self.clock_domains.cd_sys = ClockDomain()
            self.clock_domains.cd_rd = ClockDomain()
            self.specials.mem = Memory(width, depth,
                init=[0x11111111 * i & 0xFFFFFFFF for i in range(depth)])
            self.rw = self.mem.get_port(write_capable=True,
                we_granularity=granularity, mode=WRITE_FIRST)
            self.rd = self.mem.get_port(mode=WRITE_FIRST,
                                        clock_domain="rd")
            self.ios = {self.rw.adr, self.rw.dat_r, self.rw.we,
                self.rw.dat_w, self.rd.adr, self.rd.dat_r}

    def test_to_verilog(self):
        verilog.convert(self.tb, self.tb.ios)

    def test_partial_write_collision(self):
        rw, rd, mem = self.tb.rw, self.tb.rd, self.tb.mem
        target = 3
        old = (0x11111111 * target) & 0xFFFFFFFF
        merged = (old & 0xFFFFFF00) | 0xDD

        def gen():
            # Drive a low-byte-only write to `target` while reading it back
            # through the very same (write-first) port in the same cycle.
            yield rw.adr.eq(target)
            yield rw.dat_w.eq(0xAABBCCDD)
            yield rw.we.eq(0b0001)
            yield rd.adr.eq(target + 1)
            yield
            yield
            # The write-first read returns the merged word at the fixed
            # one-cycle latency: new low byte, untouched upper bytes.
            self.assertEqual((yield rw.dat_r), merged)
            # The stored word changed in the enabled lane only.
            self.assertEqual((yield mem[target]), merged)

            # A later, clean read returns the real committed word.
            yield rw.we.eq(0)
            yield rw.adr.eq(target)
            yield
            yield
            self.assertEqual((yield rw.dat_r), merged)
        self.run_with(gen())

    def test_neighbouring_address_is_independent(self):
        rw, rd, mem = self.tb.rw, self.tb.rd, self.tb.mem

        def gen():
            # Write only the high byte of word 2; simultaneously read word 5.
            yield rw.adr.eq(2)
            yield rw.dat_w.eq(0x99000000)
            yield rw.we.eq(0b1000)
            yield rd.adr.eq(5)
            yield
            yield
            # The neighbouring read never sees the other address's write.
            self.assertEqual((yield rd.dat_r), (0x11111111 * 5) & 0xFFFFFFFF)
            # And the write itself did not leak into other bytes of word 2.
            self.assertEqual((yield mem[2]), 0x99222222)
        run_simulation(self.tb, {"sys": gen()},
                       clocks={"sys": 10, "rd": 10})

    def test_zero_strobe_is_a_plain_read(self):
        rw, mem = self.tb.rw, self.tb.mem
        target = 4

        def gen():
            yield rw.adr.eq(target)
            yield rw.dat_w.eq(0xDEADBEEF)
            yield rw.we.eq(0)
            yield
            yield
            # Nothing is committed...
            self.assertEqual((yield mem[target]),
                             (0x11111111 * target) & 0xFFFFFFFF)
            # ...and the read returns the unmodified stored word.
            self.assertEqual((yield rw.dat_r),
                             (0x11111111 * target) & 0xFFFFFFFF)
        self.run_with(gen())

    def test_single_lane_and_full_write(self):
        rw, mem = self.tb.rw, self.tb.mem
        target = 6
        old = (0x11111111 * target) & 0xFFFFFFFF

        def gen():
            # Single middle lane.
            yield rw.adr.eq(target)
            yield rw.dat_w.eq(0x00EE0000)
            yield rw.we.eq(0b0100)
            yield
            yield
            self.assertEqual((yield rw.dat_r),
                             (old & 0xFF00FFFF) | 0xEE0000)
            # Full strobe commits the whole word.
            yield rw.dat_w.eq(0x01020304)
            yield rw.we.eq(0b1111)
            yield
            yield
            self.assertEqual((yield rw.dat_r), 0x01020304)
            self.assertEqual((yield mem[target]), 0x01020304)
        self.run_with(gen())

    def test_read_first_and_no_change_modes(self):
        width, gran, depth = 32, 8, 16

        class TB(Module):
            def __init__(self):
                self.specials.mem = Memory(width, depth,
                    init=[0xAABBCCDD] * depth)
                self.rf = self.mem.get_port(write_capable=True,
                    we_granularity=gran, mode=READ_FIRST)
                self.nc = self.mem.get_port(write_capable=True,
                    we_granularity=gran, mode=NO_CHANGE)

        tb = TB()

        def gen():
            # READ_FIRST: collision returns the previous value.
            yield tb.rf.adr.eq(1)
            yield tb.rf.dat_w.eq(0x00000011)
            yield tb.rf.we.eq(0b0001)
            yield
            yield
            self.assertEqual((yield tb.rf.dat_r), 0xAABBCCDD)
            # NO_CHANGE: output keeps its prior value during the write.
            yield tb.nc.adr.eq(2)
            yield tb.nc.we.eq(0)
            yield
            yield
            before = yield tb.nc.dat_r
            yield tb.nc.dat_w.eq(0x22)
            yield tb.nc.we.eq(0b0001)
            yield
            self.assertEqual((yield tb.nc.dat_r), before)
        run_simulation(tb, gen())

    def test_read_enable_holds_then_captures(self):
        width, gran, depth = 32, 8, 16

        class TB(Module):
            def __init__(self):
                self.clock_domains.cd_sys = ClockDomain()
                self.specials.mem = Memory(width, depth,
                    init=[(0x01010101 * i) & 0xFFFFFFFF for i in range(depth)])
                self.rw = self.mem.get_port(write_capable=True,
                    we_granularity=gran, mode=WRITE_FIRST, has_re=True)

        tb = TB()

        def gen():
            p = tb.rw
            # With re low the output register keeps its value.
            yield p.re.eq(0)
            yield p.adr.eq(3)
            yield
            yield
            held = yield p.dat_r
            yield p.adr.eq(7)
            yield p.dat_w.eq(0xCAFEBABE)
            yield p.we.eq(0b1111)
            yield
            yield
            self.assertEqual((yield p.dat_r), held)
            # Re-asserting re captures the write-first word.
            yield p.re.eq(1)
            yield p.adr.eq(7)
            yield p.we.eq(0b1111)
            yield p.dat_w.eq(0xCAFEBABE)
            yield
            yield
            self.assertEqual((yield p.dat_r), 0xCAFEBABE)
        run_simulation(tb, gen())


class CrossPortForwarding(SimCase, unittest.TestCase):
    """A write-only byte-enable port and an independent write-first read
    port, both in the same clock domain."""
    class TestBench(Module):
        def __init__(self, depth=16):
            self.clock_domains.cd_sys = ClockDomain()
            self.clock_domains.cd_rd = ClockDomain()
            self.specials.mem = Memory(32, depth,
                init=[(0x01010101 * i) & 0xFFFFFFFF for i in range(depth)])
            self.wr = self.mem.get_port(write_capable=True,
                read_capable=False, we_granularity=8)
            self.rd = self.mem.get_port(mode=WRITE_FIRST)

    def test_to_verilog(self):
        verilog.convert(self.tb, {
            self.tb.wr.adr, self.tb.wr.we, self.tb.wr.dat_w,
            self.tb.rd.adr, self.tb.rd.dat_r,
        })

    def test_same_word_forwards_enabled_lanes(self):
        wr, rd, mem = self.tb.wr, self.tb.rd, self.tb.mem

        def gen():
            # Partial write to word 4 while the read port addresses it.
            yield wr.adr.eq(4)
            yield wr.dat_w.eq(0x11223344)
            yield wr.we.eq(0b0010)  # byte 1 only
            yield rd.adr.eq(4)
            yield
            yield
            # Only byte 1 changes; the rest of the word is preserved.
            self.assertEqual((yield rd.dat_r), 0x04043304)

            # A different read address must not see that write.
            yield wr.we.eq(0)
            yield rd.adr.eq(9)
            yield
            yield
            self.assertEqual((yield rd.dat_r),
                             (0x01010101 * 9) & 0xFFFFFFFF)
        self.run_with(gen())


class GranularityRange(unittest.TestCase):
    def _run(self, width, granularity, lanes):
        class TB(Module):
            def __init__(self):
                self.specials.mem = Memory(width, 8, init=[0] * 8)
                self.rw = self.mem.get_port(write_capable=True,
                    we_granularity=granularity, mode=WRITE_FIRST)
        tb = TB()

        def gen():
            yield tb.rw.adr.eq(0)
            yield tb.rw.we.eq((1 << lanes) - 1)
            yield tb.rw.dat_w.eq((1 << width) - 1)
            yield
            yield
            self.assertEqual((yield tb.rw.dat_r), (1 << width) - 1)
        run_simulation(tb, gen())

    def test_two_lanes(self):
        self._run(16, 8, 2)

    def test_three_lanes(self):
        self._run(24, 8, 3)

    def test_four_lanes(self):
        self._run(32, 8, 4)
