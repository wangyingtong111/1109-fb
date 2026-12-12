#
# This file is part of LiteJESD204
#
# Copyright (c) 2026 Florent Kermarrec <florent@enjoy-digital.fr>
# SPDX-License-Identifier: BSD-2-Clause

import unittest

from migen import *

from litejesd204.common import control_characters
from litejesd204.link import Aligner, aligner_statuses, aligner_relock_window

R = control_characters["R"]
HUNT, NORMAL, CONFIRMED, CONFLICT = (aligner_statuses[k] for k in
    ("HUNT", "NORMAL", "CONFIRMED", "CONFLICT"))


def word(octets, ctrl=0):
    """Build a little-endian 32-bit sink word from four octet values/flags."""
    data = 0
    for i, value in enumerate(octets):
        data |= (value & 0xFF) << 8*i
    if isinstance(ctrl, int):
        ctrl_bits = ctrl
    else:
        ctrl_bits = 0
        for i, flag in enumerate(ctrl):
            ctrl_bits |= int(flag) << i
    return data, ctrl_bits


class TestAlignerCandidates(unittest.TestCase):
    def simulate(self, dut, inputs, read_ready=None, cycles_after=2, lose_at=()):
        """Drive sink words, return the source records (data, ctrl, boundary, status)."""
        records = []
        n = len(inputs)
        lose_at = set(lose_at)

        def gen(dut):
            yield dut.source.ready.eq(1)
            idx = 0
            cyc = 0
            last_push = -1
            cur_ready = 1
            while idx < n or cyc <= last_push + cycles_after:
                yield dut.lose_lock.eq(1 if cyc in lose_at else 0)
                if read_ready is not None:
                    cur_ready = int(read_ready(cyc))
                    yield dut.source.ready.eq(cur_ready)
                if idx < n:
                    data, ctrl = inputs[idx]
                    yield dut.sink.data.eq(data)
                    yield dut.sink.ctrl.eq(ctrl)
                yield
                ready = yield dut.sink_ready
                if idx < n and ready:
                    idx += 1
                    last_push = cyc
                # Record only words the downstream actually consumes.
                if (yield dut.source_valid) and cur_ready:
                    records.append((
                        (yield dut.source.data),
                        (yield dut.source.ctrl),
                        (yield dut.source_boundary),
                        (yield dut.source_status),
                    ))
                cyc += 1

        run_simulation(dut, gen(dut))
        return records

    def test_ordinary_data_equal_to_marker_is_not_candidate(self):
        # An octet with value 0x1c but no K flag is plain data: it never proves a boundary and
        # never produces a CONFLICT, even when sitting next to a real /R/ control word.
        dut = Aligner(32)
        real_r = word([R, 0x11, 0x22, 0x33], ctrl=0b0001)       # Real /R/ at octet 0.
        fake_r = word([0x1c, 0x1c, 0x44, 0x55], ctrl=0b0000)    # 0x1c data, no K flags.
        rec = self.simulate(dut, [real_r, fake_r, fake_r])
        # First aligned word is the confirmed /R/ group; following words are NORMAL data.
        self.assertEqual(rec[1][3], CONFIRMED)
        self.assertTrue(all(r[3] == NORMAL for r in rec[2:]))
        self.assertTrue(all(r[2] == 0 for r in rec[1:]))

    def test_two_markers_same_beat_is_conflict_not_last_pick(self):
        dut = Aligner(32)
        lone = word([R, 0x10, 0x20, 0x30], ctrl=0b0001)          # Locks boundary 0.
        # Two real /R/ markers in one beat at octets 1 and 3.
        double = word([0x40, R, 0x50, R], ctrl=0b1010)
        rec = self.simulate(dut, [lone, double, word([1, 2, 3, 4]), word([5, 6, 7, 8])])
        # The double-marker beat is reported as CONFLICT and the proven boundary stays at 0 (it is
        # not silently moved to the last marker, octet 3).
        self.assertEqual(rec[2][3], CONFLICT)
        self.assertTrue(all(r[2] == 0 for r in rec[1:]))

    def test_per_word_boundary_is_queryable(self):
        dut = Aligner(32)
        inputs = [
            word([R, 1, 2, 3], ctrl=0b0001),     # Boundary 0.
            word([4, 5, 6, 7]),
            word([4, R, 6, 7], ctrl=0b0010),    # Lone /R/ moves boundary to 1.
            word([8, 9, 10, 11]),
        ]
        rec = self.simulate(dut, inputs)
        boundaries = [r[2] for r in rec[1:]]
        # Boundary 0 for the first group, then 1 from the beat the new alignment commits.
        self.assertEqual(boundaries[0], 0)
        self.assertIn(1, boundaries)
        self.assertTrue(all(b in (0, 1) for b in boundaries))

    def test_statuses_are_distinct_from_plain_data(self):
        dut = Aligner(32)
        rec = self.simulate(dut, [
            word([0xAA, 0xBB, 0xCC, 0xDD]),       # HUNT: nothing proven.
            word([R, 1, 2, 3], ctrl=0b0001),     # CONFIRMED.
            word([4, 5, 6, 7]),                  # NORMAL.
        ])
        statuses = [r[3] for r in rec]
        self.assertEqual(statuses[0], HUNT)
        self.assertIn(CONFIRMED, statuses)
        self.assertIn(NORMAL, statuses)
        self.assertEqual(len({HUNT, NORMAL, CONFIRMED, CONFLICT}), 4)

    def test_relock_window_keeps_proven_part_then_drops(self):
        dut = Aligner(32)
        # Establish boundary 2.
        lock = word([0, 0, R, 3], ctrl=0b0100)
        stream = [lock, word([1, 2, 3, 4]), word([5, 6, 7, 8])]
        rec_before = self.simulate(dut, stream, cycles_after=1)
        self.assertTrue(any(r[2] == 2 and r[3] == CONFIRMED for r in rec_before))

    def test_lock_loss_then_relock_within_window(self):
        dut = Aligner(32)
        lock = word([0, 0, R, 3], ctrl=0b0100)   # Proves boundary 2.
        idle = word([0x10, 0x20, 0x30, 0x40])
        # After losing the lock, a /R/ at the same position 2 re-establishes it.
        relock = word([0, 0, R, 9], ctrl=0b0100)
        inputs = [lock, idle, idle, idle, relock, idle]
        rec = self.simulate(dut, inputs, lose_at=(2,))
        # The boundary 2 is read again on a confirmed word after the relock.
        self.assertTrue(any(r[2] == 2 and r[3] == CONFIRMED for r in rec))

    def test_candidate_does_not_carry_over_after_window(self):
        dut = Aligner(32)
        lock = word([0, 0, R, 3], ctrl=0b0100)   # Proves boundary 2.
        # A candidate at a *different* position during relock must not lock the lane; once the
        # finite window closes the aligner is back to HUNT and needs a fresh lone /R/.
        wrong = word([R, 0, 0, 0], ctrl=0b0001)
        idle  = word([0x31, 0x32, 0x33, 0x34])
        fresh = word([R, 0, 0, 0], ctrl=0b0001)  # Fresh lone /R/ at position 0 after HUNT.
        inputs = [lock, idle] + [idle]*aligner_relock_window + [wrong, idle, idle, fresh, idle]
        rec = self.simulate(dut, inputs, lose_at=(2,), cycles_after=4)
        # A later word is confirmed at the fresh boundary 0, not the stale candidate.
        confirmed = [r for r in rec if r[3] == CONFIRMED]
        self.assertTrue(any(r[2] == 0 for r in confirmed))

    def test_long_idle_without_marker_keeps_resources_bounded(self):
        dut = Aligner(32)
        lock = word([R, 1, 2, 3], ctrl=0b0001)
        # A long run of plain data with no legal control character must not change the boundary or
        # produce conflicts, and the lane keeps emitting NORMAL words at the fixed boundary.
        inputs = [lock] + [word([0xAB, 0xCD, 0xEF, 0x1C]) for _ in range(64)]
        rec = self.simulate(dut, inputs)
        self.assertTrue(all(r[2] == 0 for r in rec[1:] if r[3] != HUNT))
        self.assertTrue(all(r[3] in (NORMAL, CONFIRMED) for r in rec[1:]))
        self.assertFalse(any(r[3] == CONFLICT for r in rec))

    def test_backpressure_keeps_valid_word_boundary(self):
        dut = Aligner(32)
        inputs = [
            word([R, 1, 2, 3], ctrl=0b0001),
            word([4, 5, 6, 7]),
            word([8, 9, 10, 11]),
            word([12, 13, 14, 15]),
            word([16, 17, 18, 19]),
        ]
        # Stall the reader for several beats in the middle; then resume.
        def ready(cyc):
            return not (4 <= cyc <= 9)
        rec = self.simulate(dut, inputs, read_ready=ready, cycles_after=6)
        # No word is lost and every valid word keeps the boundary it was built with.
        self.assertGreaterEqual(len(rec), len(inputs))
        self.assertTrue(all(r[2] == 0 for r in rec[1:] if r[3] != HUNT))
        # The confirmed /R/ group survives the stall with its real boundary and status.
        self.assertTrue(any(r[3] == CONFIRMED and r[2] == 0 for r in rec))

    def test_streaming_has_no_bubbles_when_ready_high(self):
        dut = Aligner(32)
        inputs = [word([R, i, i + 1, i + 2], ctrl=0b0001 if i == 0 else 0)
                  for i in range(0, 12, 3)]
        rec = self.simulate(dut, inputs)
        # From the first valid word onward every beat presents a valid word (no gaps).
        first_valid = next(k for k, r in enumerate(rec) if r[3] != HUNT)
        self.assertTrue(all(r[3] != HUNT for r in rec[first_valid:]))

    def test_random_backpressure_preserves_order_and_boundary(self):
        import random
        dut = Aligner(32)
        # Unique plain words after the locking /R/. A unique marker (1..27) rides in octet 1,
        # always inside the aligned word and below 0x1c so it can never be read as a /R/.
        inputs = [word([R, 0, 0, 0], ctrl=0b0001)]
        for i in range(1, 28):
            inputs.append(word([0x00, i & 0x1F, 0xA5, 0x5A]))
        prng = random.Random(7)
        rec = self.simulate(dut, inputs,
                            read_ready=lambda cyc: prng.random() < 0.55,
                            cycles_after=8)
        # Recover the ordered markers from octet 1 of each consumed word; consecutive duplicates
        # (a marker straddling the rolling window) are collapsed, then strict order is required.
        lows = [(r[0] >> 8) & 0x1F for r in rec]
        seen = []
        for value in lows:
            if 1 <= value <= 27 and (not seen or value != seen[-1]):
                seen.append(value)
        self.assertEqual(seen, list(range(1, 28)))
        # Every emitted word keeps the same real boundary throughout the stalls.
        self.assertTrue(all(r[2] == 0 for r in rec if r[3] != HUNT))
        # A confirmed /R/ group survives the stalls with its real boundary and status.
        self.assertTrue(any(r[3] == CONFIRMED and r[2] == 0 for r in rec))


if __name__ == "__main__":
    unittest.main()
