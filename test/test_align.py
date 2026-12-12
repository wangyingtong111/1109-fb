#
# This file is part of LiteJESD204
#
# Copyright (c) 2016-2019 Florent Kermarrec <florent@enjoy-digital.fr>
# SPDX-License-Identifier: BSD-2-Clause

import unittest

from migen import *

from litejesd204.common import *
from litejesd204.link import Aligner

def aligner_datas_input():
    return [
        0x0302011c, 0x07060504, 0x0b0a0908, 0x0f0e0d0c,
        0x02011c07, 0x0605040b, 0x0a09080f, 0x0e0d0c13,
        0x9c1c1f01, 0x0300202f, 0x8d03a500, 0x00005352,
        0x1c878685, 0x848b8a89, 0x888f8e8d, 0x8c929190,
    ]

def aligner_ctrls_input():
    return [
        0x1, 0x0, 0x0, 0x0,
        0x2, 0x0, 0x0, 0x0,
        0x4, 0x0, 0x0, 0x0,
        0x8, 0x0, 0x0, 0x0,
    ]

def aligner_datas_reference():
    return [
        0x0302011c, 0x07060504, 0x0b0a0908, 0x0f0e0d0c,
        0x0b02011c, 0x0f060504, 0x130a0908, 0x010e0d0c,
        0x202f9c1c, 0xa5000300, 0x53528d03, 0x86850000,
        0x8b8a891c, 0x8f8e8d84, 0x92919088, 0x9291908c,
    ]

def aligner_ctrls_reference():
    return [
        0x1, 0x0, 0x0, 0x0,
        0x1, 0x0, 0x0, 0x0,
        0x1, 0x0, 0x0, 0x0,
        0x1, 0x0, 0x0, 0x0,
    ]

class TestAlign(unittest.TestCase):
    def test_aligner(self):
        dut = Aligner(32)
        dut.errors = 0

        def generator(dut):
            for data, ctrl in zip(aligner_datas_input(), aligner_ctrls_input()):
                yield dut.sink.data.eq(data)
                yield dut.sink.ctrl.eq(ctrl)
                yield

        def checker(dut):
            yield
            yield
            for data, ctrl in zip(aligner_datas_reference(), aligner_ctrls_reference()):
                if (yield dut.source.data) != data:
                    dut.errors += 1
                if (yield dut.source.ctrl) != ctrl:
                    dut.errors += 1
                yield

        run_simulation(dut, [generator(dut), checker(dut)])
        self.assertEqual(dut.errors, 0)

    def test_aligner_candidates_and_conflict(self):
        dut = Aligner(32)
        marker = control_characters["R"]
        seen = {}

        def generator(dut):
            # Two qualified markers in the same beat: neither position is selected.
            yield dut.sink.ctrl.eq(0b1010)
            yield dut.sink.data.eq((marker << 8) | (marker << 24))
            yield
            yield
            seen["conflict"] = (
                (yield dut.alignment),
                (yield dut.candidates),
                (yield dut.status),
            )

            # The same payload bitmaps without ctrl bits are ordinary data.
            yield dut.sink.ctrl.eq(0)
            yield dut.sink.data.eq((marker << 8) | (marker << 24))
            yield
            yield
            seen["ordinary"] = (
                (yield dut.alignment),
                (yield dut.candidates),
                (yield dut.status),
            )

            # A real control marker next to an identical ordinary octet still selects its
            # ctrl-qualified position only.
            yield dut.sink.ctrl.eq(0b0100)
            yield dut.sink.data.eq((marker << 16) | (marker << 24))
            yield
            yield
            seen["candidate"] = (
                (yield dut.alignment),
                (yield dut.candidates),
                (yield dut.status),
            )

            yield dut.sink.ctrl.eq(0)
            yield dut.sink.data.eq(0x44332211)
            yield
            yield
            seen["locked"] = (
                (yield dut.alignment),
                (yield dut.candidates),
                (yield dut.status),
            )

        run_simulation(dut, generator(dut))

        self.assertEqual(seen["conflict"], (0, 0b1010, dut.S_CONFLICT))
        self.assertEqual(seen["ordinary"], (0, 0b0000, dut.S_HUNT))
        self.assertEqual(seen["candidate"], (2, 0b0100, dut.S_CANDIDATE))
        self.assertEqual(seen["locked"],   (2, 0b0000, dut.S_LOCKED))

    def test_aligner_holds_output_and_boundary(self):
        dut = Aligner(32)
        marker = control_characters["R"]
        seen = {}

        def generator(dut):
            # Establish and confirm a non-zero byte boundary.
            yield dut.sink.ctrl.eq(0b0010)
            yield dut.sink.data.eq(marker << 8)
            yield
            yield
            yield dut.sink.ctrl.eq(0)
            yield dut.sink.data.eq(0x44332211)
            yield
            yield

            # Stop the downstream.  The visible beat and its boundary must stay together.
            yield dut.ready.eq(0)
            yield
            yield
            seen["held"] = (
                (yield dut.source.data),
                (yield dut.source.boundary),
                (yield dut.source.status),
                (yield dut.sink.ready),
            )
            yield dut.sink.data.eq(0x88776655)
            yield
            yield
            seen["still_held"] = (
                (yield dut.source.data),
                (yield dut.source.boundary),
                (yield dut.source.status),
                (yield dut.sink.ready),
            )

            yield dut.ready.eq(1)
            yield
            yield
            seen["resumed"] = (
                (yield dut.source.valid),
                (yield dut.source.boundary),
                (yield dut.sink.ready),
            )

        run_simulation(dut, generator(dut))

        self.assertEqual(seen["held"], seen["still_held"])
        self.assertEqual(seen["held"][1], 1)
        self.assertEqual(seen["held"][3], 0)
        self.assertEqual(seen["resumed"], (1, 1, 1))

    def test_aligner_realign_does_not_overlap_retired_bytes(self):
        dut = Aligner(32)
        marker = control_characters["R"]
        beats = [
            (0b1000, [0x10, 0x11, 0x12, marker]),
            (0b0010, [0x20, marker, 0x22, 0x23]),
            (0b0000, [0x30, 0x31, 0x32, 0x33]),
            (0b0000, [0x40, 0x41, 0x42, 0x43]),
        ]
        outputs = []

        def pack(octets):
            return sum(octet << (8*i) for i, octet in enumerate(octets))

        def generator(dut):
            for ctrl, octets in beats:
                yield dut.sink.ctrl.eq(ctrl)
                yield dut.sink.data.eq(pack(octets))
                yield
                outputs.append((
                    (yield dut.source.valid),
                    (yield dut.source.data),
                    (yield dut.source.boundary),
                ))
            for _ in range(2):
                yield dut.sink.ctrl.eq(0)
                yield dut.sink.data.eq(0)
                yield
                outputs.append((
                    (yield dut.source.valid),
                    (yield dut.source.data),
                    (yield dut.source.boundary),
                ))

        run_simulation(dut, generator(dut))

        # The move from octet 3 to octet 1 must not complete a new word from the already
        # retired old beat.  One invalid beat is inserted, then the next new-boundary word is
        # the first one wholly beyond the old output.
        self.assertEqual(outputs[2][0], 0)
        self.assertEqual(outputs[2][2], 1)
        valid_new = [(data, boundary) for valid, data, boundary in outputs[3:] if valid]
        self.assertGreaterEqual(len(valid_new), 1)
        self.assertEqual(valid_new[0], (pack([0x31, 0x32, 0x33, 0x40]), 1))

