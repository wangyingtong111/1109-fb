#
# This file is part of LiteJESD204
#
# Copyright (c) 2026 Florent Kermarrec <florent@enjoy-digital.fr>
# SPDX-License-Identifier: BSD-2-Clause

import unittest

from migen import *

from litejesd204.common import *
from litejesd204.link import (ILASDiagnostics,
    ILAS_DIAG_MATCH, ILAS_DIAG_MISMATCH, ILAS_DIAG_DATA,
    ILAS_PART_DATA, ILAS_PART_CTRL, ILAS_PART_START, ILAS_PART_NONE)
from litejesd204.link import LiteJESD204BLinkTX, LiteJESD204BLinkRX

from test.test_ilas import ilas_datas_reference, ilas_ctrls_reference


def make_dut(l=4, m=4, n=14, np=16, f=2, s=1, k=32, cs=2, lid=0, max_attempts=255):
    ps = JESD204BPhysicalSettings(l=l, m=m, n=n, np=np)
    ts = JESD204BTransportSettings(f=f, s=s, k=k, cs=cs)
    settings = JESD204BSettings(ps, ts, did=0x55, bid=0xa)
    return ResetInserter()(ILASDiagnostics(32, f, k,
        settings.get_configuration_data(lid), max_attempts=max_attempts))


def _read_state(dut):
    status = []
    part = []
    word = []
    for sig in dut.segment_status:
        status.append((yield sig))
    for sig in dut.mismatch_part:
        part.append((yield sig))
    for sig in dut.mismatch_word:
        word.append((yield sig))
    return {
        "status":    status,
        "part":      part,
        "word":      word,
        "fseg":      (yield dut.first_mismatch_segment),
        "fword":     (yield dut.first_mismatch_word),
        "fpart":     (yield dut.first_mismatch_part),
        "epoch":     (yield dut.epoch),
        "attempts":  (yield dut.attempts),
        "complete":  (yield dut.last_complete),
        "valid":     (yield dut.last_epoch_valid),
        "exhausted": (yield dut.exhausted),
    }


class TestILASDiagnostics(unittest.TestCase):
    def drive(self, dut, datas, ctrls, active_cycles=None, tail=3):
        """Drive one ILAS attempt (active high while the words are presented) and return state."""
        active_cycles = len(datas) if active_cycles is None else active_cycles

        def generator(dut):
            yield dut.reset.eq(1)
            yield dut.active.eq(0)
            yield
            yield dut.reset.eq(0)
            yield
            for i, (data, ctrl) in enumerate(zip(datas, ctrls)):
                yield dut.sink.data.eq(data)
                yield dut.sink.ctrl.eq(ctrl)
                yield dut.active.eq(int(i < active_cycles))
                yield
            yield dut.active.eq(0)
            for _ in range(tail):
                yield
            dut.state = yield from _read_state(dut)

        run_simulation(dut, generator(dut))
        return dut.state

    def test_clean_sequence_matches(self):
        last = self.drive(make_dut(), ilas_datas_reference(), ilas_ctrls_reference())
        self.assertEqual(last["status"], [ILAS_DIAG_MATCH]*4)
        self.assertEqual(last["part"], [ILAS_PART_NONE]*4)
        self.assertEqual(last["fpart"], ILAS_PART_NONE)
        self.assertEqual(last["complete"], 1)
        self.assertEqual(last["valid"], 1)
        self.assertEqual(last["epoch"], 1)
        self.assertEqual(last["attempts"], 1)
        self.assertEqual(last["exhausted"], 0)

    def test_data_mismatch_location(self):
        # Flip a data octet inside segment 2 (multiframe index 1), word 18.
        datas = ilas_datas_reference()
        ctrls = ilas_ctrls_reference()
        bad_word = 18
        datas[bad_word] ^= 0x00001000
        last = self.drive(make_dut(), datas, ctrls)
        self.assertEqual(last["status"][1], ILAS_DIAG_MISMATCH)
        self.assertEqual([last["status"][i] for i in (0, 2, 3)], [ILAS_DIAG_MATCH]*3)
        self.assertEqual(last["word"][1], bad_word)
        self.assertEqual(last["part"][1], ILAS_PART_DATA)
        # Earliest difference points at the same word/segment/part.
        self.assertEqual((last["fseg"], last["fword"], last["fpart"]),
                         (1, bad_word, ILAS_PART_DATA))
        self.assertEqual(last["complete"], 0)
        self.assertEqual(last["valid"], 0)

    def test_ctrl_mismatch_location(self):
        # Flip a control flag in segment 0, word 3.
        datas = ilas_datas_reference()
        ctrls = ilas_ctrls_reference()
        bad_word = 3
        ctrls[bad_word] ^= 0x1
        last = self.drive(make_dut(), datas, ctrls)
        self.assertEqual(last["status"][0], ILAS_DIAG_MISMATCH)
        self.assertEqual(last["word"][0], bad_word)
        self.assertEqual(last["part"][0], ILAS_PART_CTRL)
        self.assertEqual((last["fseg"], last["fword"], last["fpart"]),
                         (0, bad_word, ILAS_PART_CTRL))

    def test_start_marker_mismatch(self):
        # Break the /R/ start marker of segment 3 (word 32, first word of that multiframe).
        datas = ilas_datas_reference()
        ctrls = ilas_ctrls_reference()
        bad_word = 32
        ctrls[bad_word] = 0x0  # Drop the K flag on /R/.
        last = self.drive(make_dut(), datas, ctrls)
        self.assertEqual(last["status"][2], ILAS_DIAG_MISMATCH)
        self.assertEqual(last["word"][2], bad_word)
        self.assertEqual(last["part"][2], ILAS_PART_START)

    def test_earliest_mismatch_wins(self):
        # Two errors in the same segment: only the earliest word is kept.
        datas = ilas_datas_reference()
        ctrls = ilas_ctrls_reference()
        first_bad, second_bad = 5, 9
        datas[first_bad]  ^= 1
        datas[second_bad] ^= 1
        last = self.drive(make_dut(), datas, ctrls)
        self.assertEqual(last["word"][0], first_bad)
        self.assertEqual(last["part"][0], ILAS_PART_DATA)
        self.assertEqual(last["fword"], first_bad)

    def test_paused_segment_is_missing(self):
        # active drops after segment 0: the unobserved segments must read DATA (ordinary data
        # seen / never completed), distinct from the checked MATCH alignment.
        datas = ilas_datas_reference()
        ctrls = ilas_ctrls_reference()
        words_per_segment = len(datas)//4
        last = self.drive(make_dut(), datas, ctrls, active_cycles=words_per_segment)
        self.assertEqual(last["status"][0], ILAS_DIAG_MATCH)
        self.assertEqual(last["status"][1:], [ILAS_DIAG_DATA]*3)
        self.assertEqual(last["complete"], 0)
        self.assertEqual(last["valid"], 0)

    def test_retrain_does_not_carry_old_report(self):
        # First attempt fails in segment 1; a clean retrain must clear the old report and succeed.
        datas = ilas_datas_reference()
        ctrls = ilas_ctrls_reference()
        bad_datas = list(datas)
        bad_datas[20] ^= 1
        dut = make_dut()

        def generator(dut):
            yield dut.reset.eq(1)
            yield dut.active.eq(0)
            yield
            yield dut.reset.eq(0)
            yield
            # Attempt 1: corrupted.
            for data, ctrl in zip(bad_datas, ctrls):
                yield dut.sink.data.eq(data)
                yield dut.sink.ctrl.eq(ctrl)
                yield dut.active.eq(1)
                yield
            yield dut.active.eq(0)
            for _ in range(3):
                yield
            # Attempt 2: clean.
            for data, ctrl in zip(datas, ctrls):
                yield dut.sink.data.eq(data)
                yield dut.sink.ctrl.eq(ctrl)
                yield dut.active.eq(1)
                yield
            yield dut.active.eq(0)
            for _ in range(3):
                yield
            dut.state = yield from _read_state(dut)

        run_simulation(dut, generator(dut))
        last = dut.state
        self.assertEqual(last["attempts"], 2)
        self.assertEqual(last["epoch"], 2)
        self.assertEqual(last["fpart"], ILAS_PART_NONE)  # Old mismatch not attributed to retrain.
        self.assertEqual(last["complete"], 1)
        self.assertEqual(last["valid"], 1)
        self.assertEqual(last["status"], [ILAS_DIAG_MATCH]*4)

    def test_first_mismatch_known_within_two_cycles(self):
        # The earliest difference is registered the cycle the offending word is sampled: two cycles
        # later the diagnostic already carries the correct segment/word/part.
        datas = ilas_datas_reference()
        ctrls = ilas_ctrls_reference()
        bad_word = 7
        datas[bad_word] ^= 1
        dut = make_dut()
        probes = {}

        def generator(dut):
            yield dut.reset.eq(1)
            yield dut.active.eq(0)
            yield
            yield dut.reset.eq(0)
            yield
            for i, (data, ctrl) in enumerate(zip(datas, ctrls)):
                yield dut.sink.data.eq(data)
                yield dut.sink.ctrl.eq(ctrl)
                yield dut.active.eq(1)
                yield  # Word i sampled this edge; registers update.
                probes[i] = ((yield dut.first_mismatch_segment),
                             (yield dut.first_mismatch_word),
                             (yield dut.first_mismatch_part))
            yield dut.active.eq(0)

        run_simulation(dut, generator(dut))
        # One cycle after the bad word the location is latched; require it at bad_word+2 at latest.
        seg, word, part = probes[bad_word + 1]
        self.assertEqual((seg, word, part), (0, bad_word, ILAS_PART_DATA))

    def test_attempt_capacity_exhausts(self):
        dut = make_dut(max_attempts=2)

        def generator(dut):
            yield dut.reset.eq(1)
            yield
            yield dut.reset.eq(0)
            yield
            for _ in range(4):
                yield dut.active.eq(1)
                yield
                yield dut.active.eq(0)
                for _ in range(2):
                    yield
            dut.state = yield from _read_state(dut)

        run_simulation(dut, generator(dut))
        self.assertEqual(dut.state["attempts"], 2)   # Saturates at the capacity.
        self.assertEqual(dut.state["exhausted"], 1)  # Reviewable conclusion once capacity is used.

    def test_user_data_after_ilas_ignored(self):
        # active stays high past the ILAS: the words after the sequence are user data and must not
        # be compared with the lookup table (the window is exactly one ILAS long).
        datas = ilas_datas_reference()
        ctrls = ilas_ctrls_reference()
        dut = make_dut()

        def generator(dut):
            yield dut.reset.eq(1)
            yield dut.active.eq(0)
            yield
            yield dut.reset.eq(0)
            yield
            for data, ctrl in zip(datas, ctrls):
                yield dut.sink.data.eq(data)
                yield dut.sink.ctrl.eq(ctrl)
                yield dut.active.eq(1)
                yield
            # Extra active cycles carrying unrelated user data.
            for _ in range(8):
                yield dut.sink.data.eq(0x55555555)
                yield dut.sink.ctrl.eq(0)
                yield dut.active.eq(1)
                yield
            yield dut.active.eq(0)
            for _ in range(3):
                yield
            dut.state = yield from _read_state(dut)

        run_simulation(dut, generator(dut))
        self.assertEqual(dut.state["status"], [ILAS_DIAG_MATCH]*4)
        self.assertEqual(dut.state["fpart"], ILAS_PART_NONE)
        self.assertEqual(dut.state["complete"], 1)

    def test_link_loopback_diagnostics(self):
        # End-to-end CGS -> ILAS -> DATA loopback: the diagnostics ride along the real RX FSM and
        # must report every segment matched without changing the link bring-up or the data path.
        ps = JESD204BPhysicalSettings(l=1, m=1, n=16, np=16)
        ts = JESD204BTransportSettings(f=2, s=1, k=16, cs=0)
        settings = JESD204BSettings(ps, ts, did=0x5a, bid=0x5, scrambling=False)
        lmfc = settings.lmfc_cycles

        class Loopback(Module):
            def __init__(self):
                self.submodules.tx = LiteJESD204BLinkTX(32, settings)
                self.submodules.rx = LiteJESD204BLinkRX(32, settings)
                self.comb += [
                    self.tx.datapath.scrambler.enable.eq(0),
                    self.rx.datapath.descrambler.enable.eq(0),
                    self.rx.sink.eq(self.tx.source),
                    self.tx.jsync.eq(self.rx.jsync),
                    self.tx.sink.data.eq(0x55555555),
                ]

        dut = Loopback()
        ready_cycle = None
        diag = dut.rx.ilas_diag

        def generator(dut):
            nonlocal ready_cycle
            total = 40*lmfc
            for cycle in range(total):
                yield dut.tx.lmfc_zero.eq(int(cycle % lmfc == 0))
                yield dut.rx.lmfc_zero.eq(int(cycle % lmfc == 0))
                yield
                if (yield dut.rx.ready) and ready_cycle is None:
                    ready_cycle = cycle
            # The link may resync a few times before a clean ILAS; after it stays ready the last
            # successful attempt leaves the diagnostics at all-segments-matched.
            for _ in range(2*lmfc):
                yield
            # Snapshot diagnostics after the link reached DATA.
            status = []
            for sig in diag.segment_status:
                status.append((yield sig))
            dut.final_status = status
            dut.final_complete = yield diag.last_complete
            dut.final_valid = yield diag.last_epoch_valid
            dut.final_attempts = yield diag.attempts

        run_simulation(dut, generator(dut))
        self.assertIsNotNone(ready_cycle)
        self.assertEqual(dut.final_status, [ILAS_DIAG_MATCH]*4)
        self.assertEqual(dut.final_complete, 1)
        self.assertEqual(dut.final_valid, 1)
        self.assertGreaterEqual(dut.final_attempts, 1)


if __name__ == "__main__":
    unittest.main()
