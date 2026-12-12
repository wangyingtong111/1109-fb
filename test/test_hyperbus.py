#
# This file is part of LiteHyperBus
#
# Copyright (c) 2019 Florent Kermarrec <florent@enjoy-digital.fr>
# SPDX-License-Identifier: BSD-2-Clause

import unittest

from migen import *

from litehyperbus.core.hyperbus import HyperRAM

def c2bool(c):
    return {"-": 1, "_": 0}[c]


class Pads: pass


class HyperRamPads:
    def __init__(self, dw=8):
        self.clk  = Signal()
        self.cs_n = Signal()
        self.dq   = Record([("oe", 1), ("o", dw),     ("i", dw)])
        self.rwds = Record([("oe", 1), ("o", dw//8),  ("i", dw//8)])


class TestHyperBus(unittest.TestCase):
    def test_hyperram_syntax(self):
        pads = Record([("clk", 1), ("cs_n", 1), ("dq", 8), ("rwds", 1)])
        hyperram = HyperRAM(pads)

        pads = Record([("clk_p", 1), ("clk_n", 1), ("cs_n", 1), ("dq", 8), ("rwds", 1)])
        hyperram = HyperRAM(pads)

    def test_hyperram_write(self):
        def fpga_gen(dut):
            yield from dut.bus.write(0x1234, 0xdeadbeef, sel=0b1001)
            yield

        def hyperram_gen(dut):
            clk     = "___--__--__--__--__--__--__--__--__--__--__--__--__--__--__--__--_______"
            cs_n    = "--________________________________________________________________------"
            dq_oe   = "__------------____________________________________________--------______"
            dq_o    = "002000048d000000000000000000000000000000000000000000000000deadbeef000000"
            rwds_oe = "__________________________________________________________--------______"
            rwds_o  = "____________________________________________________________----________"
            for i in range(3):
                yield
            for i in range(len(clk)):
                self.assertEqual(c2bool(clk[i]), (yield dut.pads.clk))
                self.assertEqual(c2bool(cs_n[i]), (yield dut.pads.cs_n))
                self.assertEqual(c2bool(dq_oe[i]), (yield dut.pads.dq.oe))
                self.assertEqual(int(dq_o[2*(i//2):2*(i//2)+2], 16), (yield dut.pads.dq.o))
                self.assertEqual(c2bool(rwds_oe[i]), (yield dut.pads.rwds.oe))
                self.assertEqual(c2bool(rwds_o[i]), (yield dut.pads.rwds.o))
                yield

        dut = HyperRAM(HyperRamPads())
        run_simulation(dut, [fpga_gen(dut), hyperram_gen(dut)], vcd_name="sim.vcd")

    def test_hyperram_read(self):
        def fpga_gen(dut):
            dat = yield from dut.bus.read(0x1234)
            self.assertEqual(dat, 0xdeadbeef)
            dat = yield from dut.bus.read(0x1235)
            self.assertEqual(dat, 0xcafefade)

        def hyperram_gen(dut):
            clk     = "___--__--__--__--__--__--__--__--__--__--__--__--__--__--__--__--__--__--__--__--_"
            cs_n    = "--________________________________________________________________________________"
            dq_oe   = "__------------____________________________________________________________________"
            dq_o    = "00a000048d000000000000000000000000000000000000000000000000000000000000000000000000"
            dq_i    = "0000000000000000000000000000000000000000000000000000000000deadbeefcafefade00000000"
            rwds_oe = "__________________________________________________________________________________"
            for i in range(3):
                yield
            for i in range(len(clk)):
                yield dut.pads.dq.i.eq(int(dq_i[2*(i//2):2*(i//2)+2], 16))
                self.assertEqual(c2bool(clk[i]), (yield dut.pads.clk))
                self.assertEqual(c2bool(cs_n[i]), (yield dut.pads.cs_n))
                self.assertEqual(c2bool(dq_oe[i]), (yield dut.pads.dq.oe))
                self.assertEqual(int(dq_o[2*(i//2):2*(i//2)+2], 16), (yield dut.pads.dq.o))
                self.assertEqual(c2bool(rwds_oe[i]), (yield dut.pads.rwds.oe))
                yield

        dut = HyperRAM(HyperRamPads())
        run_simulation(dut, [fpga_gen(dut), hyperram_gen(dut)], vcd_name="sim.vcd")


class TestHyperBusQuietClockGate(unittest.TestCase):
    """Idle clock/readback isolation and recovery continuity."""

    @staticmethod
    def _idle_value(dw, cycle):
        return (0x25 if cycle % 4 < 2 else 0x71) & ((1 << dw) - 1)

    @staticmethod
    def _read_wave(dw, cycle):
        # Cycle-calibrated two-edge samples for the fixed-latency sequencer.
        if dw == 16:
            if 62 <= cycle < 100:
                return ((cycle // 2) & 1, 0x1234 if cycle < 64 else 0x5678)
        else:
            if 62 <= cycle < 70:
                return ((cycle // 2) & 1, (0xDE, 0xAD, 0xBE, 0xEF)[(cycle - 62) // 2])
            if 70 <= cycle < 100:
                return ((cycle // 2) & 1, 0xEF)
        return None

    def test_idle_input_switching_does_not_change_public_readback(self):
        for dw in (8, 16):
            with self.subTest(dw=dw):
                pads = HyperRamPads(dw=dw)
                dut  = HyperRAM(pads)
                samples = []

                def stimulus():
                    for cycle in range(32):
                        yield pads.dq.i.eq(self._idle_value(dw, cycle))
                        yield
                        cs_n = yield pads.cs_n
                        clk  = yield pads.clk
                        ack  = yield dut.bus.ack
                        dat  = yield dut.bus.dat_r
                        samples.append((cs_n, clk, ack, dat))

                run_simulation(dut, stimulus())

                # CSn is released, the gated physical clock is low, no read is
                # accepted, and the never-confirmed readback is the explicit 0.
                self.assertEqual({row[0] for row in samples}, {1}, samples)
                self.assertEqual({row[1] for row in samples}, {0}, samples)
                self.assertEqual({row[2] for row in samples}, {0}, samples)
                self.assertEqual({row[3] for row in samples}, {0}, samples)
                self.assertEqual(dut.read_valid.reset.value, 0)

    def test_idle_recovery_first_word_and_two_edge_order(self):
        cases = [
            (8, 12, 0xDEADBEEF, 69),
            (8, 120, 0xDEADBEEF, 69),
            (16, 12, 0x12345678, 65),
            (16, 120, 0x12345678, 65),
        ]
        for dw, idle_cycles, expected, ack_cycle in cases:
            with self.subTest(dw=dw, idle_cycles=idle_cycles):
                pads = HyperRamPads(dw=dw)
                dut  = HyperRAM(pads)
                result = {"pre": [], "post": [], "bad_clock_edges": []}

                def stimulus():
                    previous_clk = 0
                    for cycle in range(idle_cycles):
                        yield pads.dq.i.eq(self._idle_value(dw, cycle))
                        yield
                        cs_n = yield pads.cs_n
                        clk  = yield pads.clk
                        dat  = yield dut.bus.dat_r
                        result["pre"].append((cs_n, clk, dat))
                        if clk and not previous_clk and cs_n:
                            result["bad_clock_edges"].append(("idle", cycle))
                        previous_clk = clk

                    yield dut.bus.adr.eq(0x1234)
                    yield dut.bus.we.eq(0)
                    yield dut.bus.cyc.eq(1)
                    yield dut.bus.stb.eq(1)

                    for cycle in range(140):
                        wave = self._read_wave(dw, cycle)
                        if wave is not None:
                            rwds, dq = wave
                            yield pads.rwds.i.eq(rwds)
                            yield pads.dq.i.eq(dq)
                        yield
                        if (yield dut.bus.ack):
                            result["ack_cycle"] = cycle
                            result["ack_data"]   = yield dut.bus.dat_r
                            yield dut.bus.cyc.eq(0)
                            yield dut.bus.stb.eq(0)
                            yield
                            result["valid_after_ack"] = yield dut.read_valid
                            result["held_after_ack"]  = yield dut.bus.dat_r
                            # Let the already-accepted data phase finish its
                            # remaining DDR beats and return the sequencer to
                            # IDLE before observing the long quiet window.
                            for _ in range(16):
                                yield
                            break

                    for cycle in range(32):
                        yield pads.dq.i.eq((0xA5 if cycle % 2 == 0 else 0x5A) & ((1 << dw) - 1))
                        yield
                        cs_n = yield pads.cs_n
                        clk  = yield pads.clk
                        dat  = yield dut.bus.dat_r
                        result["post"].append((cs_n, clk, dat))
                        if clk and not previous_clk and cs_n:
                            result["bad_clock_edges"].append(("post", cycle))
                        previous_clk = clk

                run_simulation(dut, stimulus())

                self.assertEqual({row[2] for row in result["pre"]}, {0}, result["pre"])
                self.assertEqual(result["ack_cycle"], ack_cycle, result)
                self.assertEqual(result["ack_data"], expected, result)
                self.assertEqual(result["valid_after_ack"], 1, result)
                self.assertEqual(result["held_after_ack"], expected, result)
                self.assertEqual({row[2] for row in result["post"]}, {expected}, result["post"])
                self.assertTrue(all(row[0] == 1 and row[1] == 0 for row in result["post"]), result["post"])
                self.assertEqual(result["bad_clock_edges"], [], result["bad_clock_edges"])

    def test_continuous_burst_preserves_original_beat(self):
        cases = [
            (16, [0x00001000, 0x00001111, 0x00001222, 0x00001333], 4),
            (8,  [0x10000000, 0x10111111, 0x10222222, 0x10333333], 8),
        ]
        for dw, expected, cadence in cases:
            with self.subTest(dw=dw):
                pads = HyperRamPads(dw=dw)
                dut  = HyperRAM(pads)
                acks = []
                samples_per_word = 32 // dw

                def stimulus():
                    yield dut.bus.we.eq(0)
                    yield dut.bus.adr.eq(8)
                    yield dut.bus.cyc.eq(1)
                    yield dut.bus.stb.eq(1)
                    last_cycle = 62 + 4 * samples_per_word * 2 + 30
                    for cycle in range(last_cycle):
                        word_cadence = samples_per_word * 2
                        address = 8 + max(0, (cycle - 63) // word_cadence)
                        if cycle >= 62:
                            beat = (cycle - 62) // 2
                            yield pads.rwds.i.eq((cycle // 2) & 1)
                            if dw == 16:
                                word_index, half = divmod(beat, 2)
                                word = 0x1000 + word_index * 0x111
                                data = (word >> 16) & 0xFFFF if half == 0 else word & 0xFFFF
                            else:
                                word_index, byte_index = divmod(beat, 4)
                                word = 0x10000000 + word_index * 0x111111
                                data = (word >> (8 * (3 - byte_index))) & 0xFF
                            yield pads.dq.i.eq(data)
                        yield dut.bus.adr.eq(address)
                        yield
                        if (yield dut.bus.ack):
                            acks.append((cycle, (yield dut.bus.dat_r), (yield dut.bus.err)))
                            if len(acks) == 4:
                                yield dut.bus.stb.eq(0)
                                yield dut.bus.cyc.eq(0)
                                return

                run_simulation(dut, stimulus())
                self.assertEqual([row[1] for row in acks], expected, acks)
                self.assertTrue(all(row[2] == 0 for row in acks), acks)
                cycles = [row[0] for row in acks]
                self.assertEqual([cycles[i + 1] - cycles[i] for i in range(3)],
                                 [cadence] * 3, cycles)
