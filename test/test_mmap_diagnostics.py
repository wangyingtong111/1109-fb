#
# This file is part of LiteSPI
#
# SPDX-License-Identifier: BSD-2-Clause

import unittest

from migen import *

from litex.soc.interconnect import wishbone

from litespi.core.mmap import LiteSPIMMAP
from litespi.core.diagnostics import (
    LiteSPIMMAPDiagnostics,
    DIAG_STATUS_DONE,
    DIAG_STATUS_CANCELLED,
)
from litespi.opcodes import SpiNorFlashOpCodes as Codes
from test.test_spi_mmap import TestSPIMMAP


class TestSPIMMAPDiagnostics(unittest.TestCase):
    DummyChip = TestSPIMMAP.DummyChip

    @staticmethod
    def _phy_server(dut, accept_delay=0, response_delay=0, cycles=4096):
        # Emulates a PHY: accepts each transfer accept_delay cycles after valid and returns the
        # response word response_delay cycles after the acceptance.
        yield dut.sink.valid.eq(0)
        yield dut.source.ready.eq(0)
        for _ in range(cycles):
            if (yield dut.source.valid):
                for _ in range(accept_delay):
                    yield
                yield dut.source.ready.eq(1)
                yield
                yield dut.source.ready.eq(0)
                for _ in range(response_delay):
                    yield
                yield dut.sink.valid.eq(1)
                yield
                yield dut.sink.valid.eq(0)
            else:
                yield

    @staticmethod
    def _read_records(dut, n, records):
        # Reads back n records; sequence after the transactions (yield from at the end of the
        # bus generator).
        for i in range(n):
            yield dut.diagnostics.index.storage.eq(i)
            yield
            records.append({
                "address"  : (yield dut.diagnostics.entry_address.status),
                "wait"     : (yield dut.diagnostics.entry_wait.status),
                "response" : (yield dut.diagnostics.entry_response.status),
                "complete" : (yield dut.diagnostics.entry_complete.status),
                "status"   : (yield dut.diagnostics.entry_status.status),
            })

    def test_diagnostics_syntax(self):
        for with_write in [False, True, "csr"]:
            with self.subTest(with_write=with_write):
                LiteSPIMMAP(
                    flash            = self.DummyChip(Codes.READ_1_1_1, [], program_cmd=Codes.PP_1_1_1),
                    with_write       = with_write,
                    with_diagnostics = True,
                )

    def test_diagnostics_records_read_phases(self):
        dut = LiteSPIMMAP(flash=self.DummyChip(Codes.READ_1_1_1, []), with_diagnostics=True)
        records = []
        status  = {}

        def wb_gen():
            yield dut.diagnostics.control.fields.enable.eq(1)
            yield
            yield from dut.bus.read(0xcafe)
            yield from dut.bus.read(0xcaff) # Continues the burst of the first read.
            for _ in range(8):
                yield
            status["count"]    = (yield dut.diagnostics.count.status)
            status["lost"]     = (yield dut.diagnostics.lost.status)
            status["overflow"] = (yield dut.diagnostics.overflow.status)
            yield from self._read_records(dut, 2, records)

        run_simulation(dut, [
            wb_gen(),
            self._phy_server(dut, accept_delay=3, response_delay=5),
        ])

        self.assertEqual(status, {"count" : 2, "lost" : 0, "overflow" : 0})
        # New burst: wait covers the delayed command acceptance, response the whole serial phase.
        self.assertEqual(records[0], {
            "address"  : 0xcafe,
            "wait"     : 5,
            "response" : 27,
            "complete" : 0,
            "status"   : DIAG_STATUS_DONE,
        })
        # Continued burst: own record, no new command/address/dummy phases on the serial side.
        self.assertEqual(records[1], {
            "address"  : 0xcaff,
            "wait"     : 5,
            "response" : 5,
            "complete" : 0,
            "status"   : DIAG_STATUS_DONE,
        })

    def test_diagnostics_disabled_records_nothing(self):
        dut = LiteSPIMMAP(flash=self.DummyChip(Codes.READ_1_1_1, []), with_diagnostics=True)
        status = {}

        def wb_gen():
            # enable left at 0.
            yield from dut.bus.read(0xcafe)
            for _ in range(8):
                yield
            status["count"] = (yield dut.diagnostics.count.status)
            status["lost"]  = (yield dut.diagnostics.lost.status)

        run_simulation(dut, [wb_gen(), self._phy_server(dut)])

        self.assertEqual(status, {"count" : 0, "lost" : 0})

    def test_diagnostics_full_table_reports_loss(self):
        dut = LiteSPIMMAP(flash=self.DummyChip(Codes.READ_1_1_1, []), with_diagnostics=True)
        records = []
        status  = {}

        def wb_gen():
            yield dut.diagnostics.control.fields.enable.eq(1)
            yield
            for i in range(10): # 8 fit the table, 2 are dropped.
                yield from dut.bus.read(0x100 + i)
            for _ in range(8):
                yield
            status["count"]        = (yield dut.diagnostics.count.status)
            status["lost"]         = (yield dut.diagnostics.lost.status)
            status["overflow"]     = (yield dut.diagnostics.overflow.status)
            status["lost_address"] = (yield dut.diagnostics.lost_address.status)
            yield from self._read_records(dut, 8, records)
            # Clear, then one more read must be recorded again.
            yield dut.diagnostics.control.fields.clear.eq(1)
            yield
            yield dut.diagnostics.control.fields.clear.eq(0)
            yield
            status["count_cleared"] = (yield dut.diagnostics.count.status)
            status["lost_cleared"]  = (yield dut.diagnostics.lost.status)
            yield from dut.bus.read(0x200)
            for _ in range(8):
                yield
            status["count_after"] = (yield dut.diagnostics.count.status)

        run_simulation(dut, [wb_gen(), self._phy_server(dut)])

        self.assertEqual(status, {
            "count"         : 8,
            "lost"          : 2,
            "overflow"      : 1,
            "lost_address"  : 0x109, # Last dropped record.
            "count_cleared" : 0,
            "lost_cleared"  : 0,
            "count_after"   : 1,
        })
        self.assertEqual([r["address"] for r in records], [0x100 + i for i in range(8)])
        self.assertEqual([r["status"] for r in records], [DIAG_STATUS_DONE]*8)

    def test_diagnostics_cancelled_read(self):
        dut = LiteSPIMMAP(flash=self.DummyChip(Codes.READ_1_1_1, []), with_diagnostics=True)
        records = []
        status  = {}

        def wb_gen():
            yield dut.diagnostics.control.fields.enable.eq(1)
            yield
            # Start a read and withdraw it while the serial transaction is in flight.
            yield dut.bus.adr.eq(0x200)
            yield dut.bus.cyc.eq(1)
            yield dut.bus.stb.eq(1)
            for _ in range(8):
                yield
            yield dut.bus.cyc.eq(0)
            yield dut.bus.stb.eq(0)
            # The MMAP still finishes the orphaned serial transaction; its late response and
            # completion must not be attributed to the next address.
            for _ in range(64):
                yield
            yield from dut.bus.read(0x210)
            for _ in range(8):
                yield
            status["count"] = (yield dut.diagnostics.count.status)
            yield from self._read_records(dut, 2, records)

        run_simulation(dut, [
            wb_gen(),
            self._phy_server(dut, accept_delay=2, response_delay=2),
        ])

        self.assertEqual(status["count"], 2)
        self.assertEqual(records[0]["address"], 0x200)
        self.assertEqual(records[0]["status"], DIAG_STATUS_CANCELLED)
        self.assertEqual(records[1]["address"], 0x210)
        self.assertEqual(records[1]["status"], DIAG_STATUS_DONE)

    def test_diagnostics_does_not_change_transfer_timing(self):
        def measure(with_diagnostics):
            dut = LiteSPIMMAP(
                flash            = self.DummyChip(Codes.READ_1_1_1, []),
                with_diagnostics = with_diagnostics,
            )
            ack_cycle = []

            def wb_gen():
                if with_diagnostics:
                    yield dut.diagnostics.control.fields.enable.eq(1)
                    yield
                yield dut.bus.adr.eq(0xcafe)
                yield dut.bus.cyc.eq(1)
                yield dut.bus.stb.eq(1)
                for i in range(256):
                    if (yield dut.bus.ack):
                        ack_cycle.append(i)
                        break
                    yield
                yield dut.bus.cyc.eq(0)
                yield dut.bus.stb.eq(0)

            run_simulation(dut, [
                wb_gen(),
                self._phy_server(dut, accept_delay=3, response_delay=5),
            ])
            self.assertEqual(len(ack_cycle), 1)
            return ack_cycle[0]

        self.assertEqual(measure(with_diagnostics=False), measure(with_diagnostics=True))

    def test_diagnostics_counters_saturate(self):
        bus                                   = wishbone.Interface()
        start, command, response, complete    = Signal(), Signal(), Signal(), Signal()
        dut = LiteSPIMMAPDiagnostics(bus, start, command, response, complete,
            depth=8, counter_bits=4)
        records = []
        status  = {}

        def drive_record(adr, wait=1, rsp=1, done=1, cancel=False):
            yield bus.adr.eq(adr)
            yield bus.cyc.eq(1)
            yield bus.stb.eq(1)
            yield start.eq(1)
            yield
            yield start.eq(0)
            for _ in range(wait):
                yield
            yield command.eq(1)
            yield
            yield command.eq(0)
            for _ in range(rsp):
                yield
            yield response.eq(1)
            yield
            yield response.eq(0)
            for _ in range(done):
                yield
            if cancel:
                yield bus.cyc.eq(0)
                yield bus.stb.eq(0)
            else:
                yield complete.eq(1)
                yield
                yield complete.eq(0)
                yield bus.cyc.eq(0)
                yield bus.stb.eq(0)
            yield

        def gen():
            yield dut.control.fields.enable.eq(1)
            yield
            # Phase counters saturate at 2**4 - 1 instead of wrapping.
            yield from drive_record(0x111, wait=1,  rsp=2, done=3)
            yield from drive_record(0x222, wait=40, rsp=1, done=1)
            yield from drive_record(0x333, cancel=True)
            # Fill the table (8 records), then drop enough to saturate the lost counter.
            for i in range(8 + 20):
                yield from drive_record(0x1000 + i)
            for i in range(3):
                yield dut.index.storage.eq(i)
                yield
                records.append({
                    "address"  : (yield dut.entry_address.status),
                    "wait"     : (yield dut.entry_wait.status),
                    "response" : (yield dut.entry_response.status),
                    "complete" : (yield dut.entry_complete.status),
                    "status"   : (yield dut.entry_status.status),
                })
            status["count"]        = (yield dut.count.status)
            status["lost"]         = (yield dut.lost.status)
            status["overflow"]     = (yield dut.overflow.status)
            status["lost_address"] = (yield dut.lost_address.status)

        run_simulation(dut, gen())

        self.assertEqual(records[0], {
            "address"  : 0x111,
            "wait"     : 2,
            "response" : 3,
            "complete" : 3,
            "status"   : DIAG_STATUS_DONE,
        })
        self.assertEqual(records[1]["wait"], 2**4 - 1) # Saturated, not wrapped.
        self.assertEqual(records[2]["status"], DIAG_STATUS_CANCELLED)
        self.assertEqual(status, {
            "count"        : 8,
            "lost"         : 2**4 - 1, # Saturated, not 20.
            "overflow"     : 1,
            "lost_address" : 0x1000 + 27, # Last dropped record.
        })

    def test_diagnostics_verilog(self):
        from migen.fhdl import verilog
        for with_write in [False, "csr"]:
            with self.subTest(with_write=with_write):
                dut = LiteSPIMMAP(
                    flash            = self.DummyChip(Codes.READ_1_1_1, [], program_cmd=Codes.PP_1_1_1),
                    with_write       = with_write,
                    with_diagnostics = True,
                )
                verilog.convert(dut, ios=set())
