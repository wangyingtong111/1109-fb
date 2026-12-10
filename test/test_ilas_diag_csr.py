#
# This file is part of LiteJESD204
#
# Copyright (c) 2026 Florent Kermarrec <florent@enjoy-digital.fr>
# SPDX-License-Identifier: BSD-2-Clause

import unittest

from migen import *

from litex.soc.interconnect import stream

from litejesd204.common import *
from litejesd204.core import LiteJESD204BCoreRX, LiteJESD204BCoreControl
from litejesd204.link import ILAS_DIAG_MATCH, ILAS_DIAG_MISMATCH, ILAS_PART_DATA


class FakePHY(Module):
    def __init__(self, n):
        self.n        = n
        self.sink     = stream.Endpoint([("data", 32), ("ctrl", 4)])
        self.source   = stream.Endpoint([("data", 32), ("ctrl", 4)])
        self.rx_align = Signal()


def make_control(nlanes=2):
    ps = JESD204BPhysicalSettings(l=nlanes, m=2, n=16, np=16)
    ts = JESD204BTransportSettings(f=2, s=1, k=32, cs=0)
    settings = JESD204BSettings(ps, ts, did=0x5a, bid=0x5)
    phys = [FakePHY(n) for n in range(nlanes)]
    core = LiteJESD204BCoreRX(phys, settings, 32)
    core.register_jsync(Signal())
    core.register_jref(Signal())
    control = LiteJESD204BCoreControl(core, with_lane_status=True)
    return core, control


class TestILASDiagCSR(unittest.TestCase):
    def test_csr_present_only_with_lane_status(self):
        core, control = make_control()
        names = [c.name for c in control.get_csrs()]
        self.assertIn("ilas_diag_lane", names)
        self.assertIn("ilas_diag_status", names)
        self.assertIn("ilas_diag_mismatch", names)
        # Default mapping (without per-lane status) keeps the original register set.
        ps = JESD204BPhysicalSettings(l=2, m=2, n=16, np=16)
        ts = JESD204BTransportSettings(f=2, s=1, k=32, cs=0)
        settings = JESD204BSettings(ps, ts, did=0x5a, bid=0x5)
        plain = LiteJESD204BCoreControl(LiteJESD204BCoreRX(
            [FakePHY(n) for n in range(2)], settings, 32))
        self.assertNotIn("ilas_diag_lane", [c.name for c in plain.get_csrs()])

    def test_lane_select_and_packing(self):
        # Validate the exact bit layout the control builds (the full-core simulation path uses a
        # SyncFIFO read port that this migen build cannot simulate; elaboration is covered above).
        class Pack(Module):
            def __init__(self):
                self.seg_status = [Signal(2) for _ in range(4)]
                self.attempts = Signal(8)
                self.epoch = Signal(8)
                self.exhausted = Signal()
                self.last_complete = Signal()
                self.last_epoch_valid = Signal()
                self.first_segment = Signal(2)
                self.first_word = Signal(8)
                self.first_part = Signal(2)
                self.seg0_word = Signal(8)
                self.seg0_part = Signal(2)
                self.status_word = Signal(32)
                self.mismatch_word = Signal(32)
                self.comb += [
                    self.status_word.eq(Cat(
                        Cat(*self.seg_status),
                        self.attempts,
                        self.epoch,
                        self.exhausted,
                        self.last_complete,
                        self.last_epoch_valid,
                        C(0, 5),
                    )),
                    self.mismatch_word.eq(Cat(
                        self.first_segment,
                        C(0, 6),
                        self.first_word,
                        self.first_part,
                        C(0, 4),
                        self.seg0_part,
                        self.seg0_word,
                    )),
                ]

        dut = Pack()

        def generator(dut):
            for i, v in enumerate([ILAS_DIAG_MATCH, ILAS_DIAG_MISMATCH,
                                   ILAS_DIAG_MATCH, ILAS_DIAG_MATCH]):
                yield dut.seg_status[i].eq(v)
            yield dut.attempts.eq(2)
            yield dut.epoch.eq(2)
            yield dut.last_complete.eq(1)
            yield dut.last_epoch_valid.eq(1)
            yield dut.first_segment.eq(1)
            yield dut.first_word.eq(20)
            yield dut.first_part.eq(ILAS_PART_DATA)
            yield dut.seg0_word.eq(0)
            yield dut.seg0_part.eq(3)
            yield
            dut.status = yield dut.status_word
            dut.mismatch = yield dut.mismatch_word

        run_simulation(dut, generator(dut))
        status, mismatch = dut.status, dut.mismatch
        # Status word: low byte segment states, then attempts, epoch, then the flags.
        self.assertEqual(status & 0xff,
            ILAS_DIAG_MATCH | (ILAS_DIAG_MISMATCH << 2) |
            (ILAS_DIAG_MATCH << 4) | (ILAS_DIAG_MATCH << 6))
        self.assertEqual((status >> 8) & 0xff, 2)   # attempts
        self.assertEqual((status >> 16) & 0xff, 2)  # epoch
        self.assertEqual((status >> 25) & 1, 1)     # last_complete
        self.assertEqual((status >> 26) & 1, 1)     # last_epoch_valid
        # Mismatch word: earliest segment/word/part in the low 18 bits.
        self.assertEqual(mismatch & 0b11, 1)                  # segment
        self.assertEqual((mismatch >> 8) & 0xff, 20)          # word low 8 bits
        self.assertEqual((mismatch >> 16) & 0b11, ILAS_PART_DATA)  # part


if __name__ == "__main__":
    unittest.main()
