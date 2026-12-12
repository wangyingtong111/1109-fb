#
# This file is part of LiteSATA.
#
# Copyright (c) 2026 Florent Kermarrec <florent@enjoy-digital.fr>
# SPDX-License-Identifier: BSD-2-Clause

import unittest

from migen import *

from litex.soc.interconnect import stream

from litesata.common import *
from litesata.core.transport import LiteSATATransportRX


# PIO Setup D2H FIS: status 0x88, count 1, E_Status 0x50, transfer_count 0x200.
PIO_FULL = [0x0088605f, 0x00123456, 0x00abcdef, 0x50000001, 0x00000200]
# Register D2H FIS: status 0x50, count 7.
REG_FULL = [0x00504034, 0x00aabbcc, 0x00112233, 0x00000007, 0x00000000]


class TestTransportRXQualification(unittest.TestCase):
    def setup_dut(self, header_depth=1):
        link        = Module()
        link.source = stream.Endpoint(link_description(32))
        dut         = LiteSATATransportRX(link, header_depth=header_depth)
        return link, dut

    def send_frame(self, link, frame, bubbles=()):
        for i, dword in enumerate(frame):
            if i in bubbles:
                yield link.source.valid.eq(0)
                yield link.source.data.eq(0xdeadbeef)
                yield
            yield link.source.valid.eq(1)
            yield link.source.last.eq(i == len(frame) - 1)
            yield link.source.data.eq(dword)
            yield
            while not (yield link.source.ready):
                yield
        yield link.source.valid.eq(0)
        yield link.source.last.eq(0)
        yield
        yield

    def run_events(self, dut, generators):
        events = []

        @passive
        def monitor():
            last_truncated = 0
            last_taken     = 0
            while True:
                truncated = yield dut.truncated
                if truncated and not last_truncated:
                    events.append(("truncated", (yield dut.truncated_len)))
                last_truncated = truncated

                taken = (yield dut.source.valid) and (yield dut.source.ready)
                if taken and not last_taken:
                    events.append(("report", (
                        (yield dut.source.type),
                        (yield dut.source.status),
                        (yield dut.source.count),
                        (yield dut.source.transfer_count),
                        (yield dut.source.lba),
                    )))
                last_taken = taken
                yield

        run_simulation(dut, generators + [monitor()])
        return events

    def test_truncated_header_does_not_hide_next_report(self):
        link, dut = self.setup_dut()

        def generator():
            yield dut.source.ready.eq(1)
            yield
            yield from self.send_frame(link, PIO_FULL)
            yield from self.send_frame(link, PIO_FULL[:2])
            yield from self.send_frame(link, PIO_FULL[:-1] + [7])
            for _ in range(8):
                yield

        events = self.run_events(dut, [generator()])
        self.assertEqual(events, [
            ("report",   (fis_types["PIO_SETUP_D2H"], 0x88, 1, 512, 0xabcdef123456)),
            ("truncated", 2),
            ("report",   (fis_types["PIO_SETUP_D2H"], 0x88, 1, 7,   0xabcdef123456)),
        ])

    def test_truncation_lengths_and_overflow(self):
        for length in (1, 2, 3, 4):
            link, dut = self.setup_dut()

            def generator(length=length):
                yield dut.source.ready.eq(1)
                yield
                yield from self.send_frame(link, PIO_FULL[:length])
                yield from self.send_frame(link, REG_FULL)
                for _ in range(8):
                    yield

            events = self.run_events(dut, [generator()])
            self.assertIn(("truncated", length), events)
            self.assertEqual([e for e in events if e[0] == "report"], [
                ("report", (fis_types["REG_D2H"], 0x50, 7, 0, 0x112233aabbcc)),
            ])

        link, dut = self.setup_dut()

        def generator():
            yield dut.source.ready.eq(1)
            yield
            yield from self.send_frame(link, PIO_FULL + [0xaabbccdd, 0x11223344])
            yield from self.send_frame(link, REG_FULL)
            for _ in range(8):
                yield

        events = self.run_events(dut, [generator()])
        self.assertEqual([e for e in events if e[0] == "truncated"], [("truncated", 7)])
        self.assertEqual([e for e in events if e[0] == "report"], [
            ("report", (fis_types["REG_D2H"], 0x50, 7, 0, 0x112233aabbcc)),
        ])

    def test_empty_data_is_independent_of_truncation(self):
        link, dut = self.setup_dut()
        empty_states = []

        def generator():
            yield dut.source.ready.eq(1)
            yield
            yield from self.send_frame(link, [fis_types["DATA"]])
            for _ in range(6):
                empty_states.append(((yield dut.empty_data), (yield dut.truncated)))
                yield
            yield from self.send_frame(link, REG_FULL)
            for _ in range(8):
                yield

        events = self.run_events(dut, [generator()])
        self.assertTrue(any(empty for empty, _ in empty_states))
        self.assertTrue(all(not truncated for _, truncated in empty_states))
        self.assertEqual([e for e in events if e[0] == "truncated"], [])
        self.assertEqual([e for e in events if e[0] == "report"], [
            ("report", (fis_types["REG_D2H"], 0x50, 7, 0, 0x112233aabbcc)),
        ])

    def test_backpressure_holds_complete_snapshot(self):
        link, dut = self.setup_dut()
        stable = []

        def generator():
            yield dut.source.ready.eq(0)
            yield
            yield from self.send_frame(link, PIO_FULL)
            for _ in range(6):
                self.assertEqual((yield dut.header_pending), 1)
                stable.append((
                    (yield dut.source.type),
                    (yield dut.source.status),
                    (yield dut.source.count),
                    (yield dut.source.transfer_count),
                    (yield dut.source.lba),
                ))
                yield
            yield dut.source.ready.eq(1)
            yield
            yield from self.send_frame(link, PIO_FULL)
            for _ in range(8):
                yield

        events = self.run_events(dut, [generator()])
        report = (fis_types["PIO_SETUP_D2H"], 0x88, 1, 512, 0xabcdef123456)
        self.assertTrue(all(s == report for s in stable))
        self.assertEqual([e for e in events if e[0] == "report"], [
            ("report", report),
            ("report", report),
        ])

    def test_header_depth_and_bubbles(self):
        link, dut = self.setup_dut(header_depth=2)
        reports = []

        def read_one():
            while not (yield dut.source.valid):
                yield
            reports.append((
                (yield dut.source.type),
                (yield dut.source.status),
                (yield dut.source.transfer_count),
            ))
            yield dut.source.ready.eq(1)
            yield
            yield dut.source.ready.eq(0)
            yield

        def generator():
            yield dut.source.ready.eq(0)
            yield
            yield from self.send_frame(link, REG_FULL, bubbles=(1, 2, 3, 4))
            yield from self.send_frame(link, PIO_FULL, bubbles=(1, 2, 3, 4))
            yield from read_one()
            yield from read_one()
            for _ in range(8):
                yield

        run_simulation(dut, generator())
        self.assertEqual(reports, [
            (fis_types["REG_D2H"],       0x50, 0),
            (fis_types["PIO_SETUP_D2H"], 0x88, 512),
        ])


if __name__ == "__main__":
    unittest.main()
