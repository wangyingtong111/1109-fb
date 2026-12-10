#
# This file is part of LiteI2C.
#
# Copyright (c) 2026 Florent Kermarrec <florent@enjoy-digital.fr>
# SPDX-License-Identifier: BSD-2-Clause

import unittest

from migen import *

from litei2c import LiteI2C
from litei2c.phy.generic import LiteI2CPHYCore

from i2c_target import I2CPads, I2CTarget, phy_transfer, master_transfer

# Transfers with a simulated I2C target ------------------------------------------------------------

class TestLiteI2CTarget(unittest.TestCase):
    sys_clk_freq = 4e6 # 10 sys clock cycles per quarter SCL period at 100 kHz.

    def run_phy(self, elements, stretch=0, speed_mode=0):
        pads     = I2CPads()
        dut      = LiteI2CPHYCore(pads, clock_domain="sys", sys_clk_freq=self.sys_clk_freq)
        target   = I2CTarget(pads, stretch=stretch)
        statuses = []
        run_simulation(dut, [phy_transfer(dut, elements, statuses, speed_mode=speed_mode), target.generator()])
        return target, statuses

    def check_status(self, status, data=0, nack=0, bus_error=0, unfinished_tx=0, unfinished_rx=0):
        self.assertEqual(status, dict(data=data, nack=nack, bus_error=bus_error,
            unfinished_tx=unfinished_tx, unfinished_rx=unfinished_rx))

    def test_address_probe(self):
        target, statuses = self.run_phy([dict(addr=0x50)])
        self.assertEqual(target.event_names(), ["START", "ADDR 0x50 W", "STOP"])
        self.check_status(statuses[0])

    def test_address_nack(self):
        target, statuses = self.run_phy([dict(addr=0x51, data=0x01, len_tx=1)])
        self.assertEqual(target.event_names(), ["START", "ADDR 0x51 W", "STOP"])
        self.check_status(statuses[0], nack=1)

    def test_write(self):
        target, statuses = self.run_phy([dict(addr=0x50, data=0x021122, len_tx=3)])
        self.assertEqual(target.event_names(), ["START", "ADDR 0x50 W", "WR 0x02", "WR 0x11", "WR 0x22", "STOP"])
        self.assertEqual(target.mem[2:4], [0x11, 0x22])
        self.check_status(statuses[0])

    def test_read(self):
        # Read without a register write: from the target pointer (0).
        target, statuses = self.run_phy([dict(addr=0x50, len_rx=2)])
        self.assertEqual(target.event_names(), ["START", "ADDR 0x50 R", "RD 0xa1 ACK", "RD 0xb2 NACK", "STOP"])
        self.check_status(statuses[0], data=0xa1b2)

    def test_write_then_read_with_repeated_start(self):
        target, statuses = self.run_phy([dict(addr=0x50, data=0x02, len_tx=1, len_rx=3)])
        self.assertEqual(target.event_names(), [
            "START", "ADDR 0x50 W", "WR 0x02",
            "START", "ADDR 0x50 R", "RD 0xc3 ACK", "RD 0xd4 ACK", "RD 0xe5 NACK",
            "STOP"])
        self.check_status(statuses[0], data=0xc3d4e5)

    def test_write_over_4_bytes(self):
        # 6 bytes in one transaction: len_tx > 4 sends 4 bytes and holds SCL low for the next element.
        target, statuses = self.run_phy([
            dict(addr=0x50, data=0x00010203, len_tx=5),
            dict(addr=0x50, data=0x0405,     len_tx=2),
        ])
        self.assertEqual(target.event_names(), ["START", "ADDR 0x50 W"] + ["WR 0x%02x" % i for i in range(6)] + ["STOP"])
        self.assertEqual(target.mem[0:5], [0x01, 0x02, 0x03, 0x04, 0x05])
        self.check_status(statuses[0], unfinished_tx=1)
        self.check_status(statuses[1])

    def test_read_over_4_bytes(self):
        # 6 bytes in one transaction: len_rx > 4 returns 4 bytes and holds SCL low for the next element.
        target, statuses = self.run_phy([
            dict(addr=0x50, data=0x01, len_tx=1, len_rx=5),
            dict(addr=0x50, len_rx=2),
        ])
        self.assertEqual(target.event_names(), [
            "START", "ADDR 0x50 W", "WR 0x01", "START", "ADDR 0x50 R",
            "RD 0xb2 ACK", "RD 0xc3 ACK", "RD 0xd4 ACK", "RD 0xe5 ACK", "RD 0xf6 ACK", "RD 0x07 NACK",
            "STOP"])
        self.check_status(statuses[0], data=0xb2c3d4e5, unfinished_rx=1)
        self.check_status(statuses[1], data=0xf607)

    def test_read_with_clock_stretching(self):
        target, statuses = self.run_phy([dict(addr=0x50, data=0x01, len_tx=1, len_rx=2)], stretch=80)
        self.assertEqual(target.event_names(), [
            "START", "ADDR 0x50 W", "WR 0x01", "START", "ADDR 0x50 R", "RD 0xb2 ACK", "RD 0xc3 NACK", "STOP"])
        self.check_status(statuses[0], data=0xb2c3)

    def test_master_registers_write_then_read(self):
        # Same transfers through LiteI2C (crossbar + LiteI2CMaster registers).
        pads     = I2CPads()
        dut      = LiteI2C(self.sys_clk_freq, pads=pads)
        target   = I2CTarget(pads)
        statuses = []
        elements = [
            dict(addr=0x50, data=0x00010203, len_tx=5),
            dict(addr=0x50, data=0x0405,     len_tx=2),
            dict(addr=0x50, data=0x01,       len_tx=1, len_rx=5),
            dict(addr=0x50,                  len_rx=2),
        ]
        run_simulation(dut, [master_transfer(dut.master, elements, statuses), target.generator()])
        self.assertEqual(target.mem[0:5], [0x01, 0x02, 0x03, 0x04, 0x05])
        self.check_status(statuses[0], unfinished_tx=1)
        self.check_status(statuses[1])
        self.check_status(statuses[2], data=0x02030405, unfinished_rx=1)
        self.check_status(statuses[3], data=0xf607)


def scl_rising_edges(target):
    """Number of SCL rising edges of the bus trace (one per bit, ACK bits included)."""
    return sum(1 for (_, scl, _), (_, pscl, _) in zip(target.trace[1:], target.trace)
        if scl and not pscl)


# Transfers with simulated 10-bit I2C targets ------------------------------------------------------

class TestLiteI2CTarget10Bit(unittest.TestCase):
    sys_clk_freq = 4e6 # 10 sys clock cycles per quarter SCL period at 100 kHz.

    def run_phy(self, elements, target):
        pads     = target.pads
        dut      = LiteI2CPHYCore(pads, clock_domain="sys", sys_clk_freq=self.sys_clk_freq)
        statuses = []
        run_simulation(dut, [phy_transfer(dut, elements, statuses), target.generator()])
        return target, statuses

    def run_phy_10bit(self, elements, addr=0x150, peers=None):
        # 0x150: header byte 0xf2 (0b11110_01_0), low address byte 0x50.
        pads   = I2CPads()
        target = I2CTarget(pads, addr=addr, addr10=True, peers=peers)
        return self.run_phy(elements, target)

    def check_status(self, status, data=0, nack=0, bus_error=0, unfinished_tx=0, unfinished_rx=0):
        self.assertEqual(status, dict(data=data, nack=nack, bus_error=bus_error,
            unfinished_tx=unfinished_tx, unfinished_rx=unfinished_rx))

    def test_10bit_address_probe(self):
        target, statuses = self.run_phy_10bit([dict(addr=0x150, addr10=1)])
        self.assertEqual(target.event_names(), ["START", "ADDR 0x79 W", "ADDR2 0x50", "STOP"])
        self.check_status(statuses[0])

    def test_10bit_write(self):
        target, statuses = self.run_phy_10bit([dict(addr=0x150, addr10=1, data=0x021122, len_tx=3)])
        self.assertEqual(target.event_names(), [
            "START", "ADDR 0x79 W", "ADDR2 0x50", "WR 0x02", "WR 0x11", "WR 0x22", "STOP"])
        self.assertEqual(target.mem[2:4], [0x11, 0x22])
        self.check_status(statuses[0])

    def test_10bit_read(self):
        # Read: write preamble (header + low address byte), repeated START, read header.
        target, statuses = self.run_phy_10bit([dict(addr=0x150, addr10=1, len_rx=2)])
        self.assertEqual(target.event_names(), [
            "START", "ADDR 0x79 W", "ADDR2 0x50", "START", "ADDR 0x79 R",
            "RD 0xa1 ACK", "RD 0xb2 NACK", "STOP"])
        self.check_status(statuses[0], data=0xa1b2)

    def test_10bit_write_then_read_with_repeated_start(self):
        target, statuses = self.run_phy_10bit([dict(addr=0x150, addr10=1, data=0x02, len_tx=1, len_rx=2)])
        self.assertEqual(target.event_names(), [
            "START", "ADDR 0x79 W", "ADDR2 0x50", "WR 0x02",
            "START", "ADDR 0x79 R", "RD 0xc3 ACK", "RD 0xd4 NACK",
            "STOP"])
        self.check_status(statuses[0], data=0xc3d4)

    def test_10bit_header_nack(self):
        # Wrong address MSBs (0x250: header 0xf4): rejected on the first address byte.
        target, statuses = self.run_phy_10bit([dict(addr=0x250, addr10=1, data=0x01, len_tx=1)])
        self.assertEqual(target.event_names(), ["START", "ADDR 0x7a W", "STOP"])
        self.check_status(statuses[0], nack=1)

    def test_10bit_addr2_nack(self):
        # Same header as 0x150 but a different low address byte: rejected on the second address
        # byte, one byte later than a header rejection.
        target, statuses = self.run_phy_10bit([dict(addr=0x151, addr10=1, data=0x01, len_tx=1)])
        self.assertEqual(target.event_names(), ["START", "ADDR 0x79 W", "ADDR2 0x51", "STOP"])
        self.check_status(statuses[0], nack=1)

    def test_10bit_addr2_mismatch_leaves_no_stale_state(self):
        # A rejected low address byte must not select the target: the next transfers, a 7-bit one
        # to a peer and a 10-bit read, see no leftover accepted state.
        pads = I2CPads()
        t7   = I2CTarget(pads, addr=0x51)
        t10  = I2CTarget(pads, addr=0x150, addr10=True, peers=[t7])
        target, statuses = self.run_phy([
            dict(addr=0x151, addr10=1, data=0x02,   len_tx=1),             # NACK on ADDR2.
            dict(addr=0x51,            data=0x0255, len_tx=2),             # 7-bit write to the peer.
            dict(addr=0x150, addr10=1, data=0x04,   len_tx=1, len_rx=1),   # 10-bit write-then-read.
        ], t10)
        self.assertEqual(t10.event_names(), [
            "START", "ADDR 0x79 W", "ADDR2 0x51", "STOP",
            "START", "ADDR 0x51 W", "STOP",
            "START", "ADDR 0x79 W", "ADDR2 0x50", "WR 0x04",
            "START", "ADDR 0x79 R", "RD 0xe5 NACK", "STOP"])
        self.assertEqual(t7.event_names(), [
            "START", "ADDR 0x79 W", "STOP",
            "START", "ADDR 0x51 W", "WR 0x02", "WR 0x55", "STOP",
            "START", "ADDR 0x79 W", "START", "ADDR 0x79 R", "STOP"])
        self.assertEqual(t7.mem[2], 0x55)
        self.assertEqual(t10.mem[2], 0xc3) # Untouched: the rejected transfer wrote nothing.
        self.check_status(statuses[0], nack=1)
        self.check_status(statuses[1])
        self.check_status(statuses[2], data=0xe5)

    def test_7bit_and_10bit_targets_coexist(self):
        # Both address classes on the same bus: only a full address match attributes the data.
        pads = I2CPads()
        t7   = I2CTarget(pads, addr=0x51)
        t10  = I2CTarget(pads, addr=0x150, addr10=True, peers=[t7])
        target, statuses = self.run_phy([
            dict(addr=0x51,            data=0x0211, len_tx=2),
            dict(addr=0x150, addr10=1, data=0x0222, len_tx=2),
            dict(addr=0x51,            data=0x02,   len_tx=1, len_rx=1),
            dict(addr=0x150, addr10=1, data=0x02,   len_tx=1, len_rx=1),
        ], t10)
        self.assertEqual(t7.mem[2],  0x11)
        self.assertEqual(t10.mem[2], 0x22)
        self.check_status(statuses[0])
        self.check_status(statuses[1])
        self.check_status(statuses[2], data=0x11)
        self.check_status(statuses[3], data=0x22)

    def test_10bit_same_header_two_targets(self):
        # Two 10-bit targets share the header byte (same address MSBs) and differ in the low
        # address byte: each transfer is attributed to the full match only.
        pads  = I2CPads()
        t10b  = I2CTarget(pads, addr=0x151, addr10=True)
        t10a  = I2CTarget(pads, addr=0x150, addr10=True, peers=[t10b])
        target, statuses = self.run_phy([
            dict(addr=0x150, addr10=1, data=0x02aa, len_tx=2),
            dict(addr=0x151, addr10=1, data=0x02bb, len_tx=2),
            dict(addr=0x150, addr10=1, data=0x02,   len_tx=1, len_rx=1),
            dict(addr=0x151, addr10=1, data=0x02,   len_tx=1, len_rx=1),
        ], t10a)
        self.assertEqual(t10a.mem[2], 0xaa)
        self.assertEqual(t10b.mem[2], 0xbb)
        self.assertEqual(t10a.event_names(), [
            "START", "ADDR 0x79 W", "ADDR2 0x50", "WR 0x02", "WR 0xaa", "STOP",
            "START", "ADDR 0x79 W", "ADDR2 0x51", "STOP",
            "START", "ADDR 0x79 W", "ADDR2 0x50", "WR 0x02", "START", "ADDR 0x79 R", "RD 0xaa NACK", "STOP",
            "START", "ADDR 0x79 W", "ADDR2 0x51", "START", "ADDR 0x79 R", "STOP"])
        self.check_status(statuses[0])
        self.check_status(statuses[1])
        self.check_status(statuses[2], data=0xaa)
        self.check_status(statuses[3], data=0xbb)

    def test_10bit_extra_serial_time_is_one_byte_per_address_byte(self):
        # The 10-bit addressing overhead on the bus is exactly the extra address bytes of the
        # specification: one byte (9 SCL cycles) for a write, two for a read (write preamble and
        # read header). The 7-bit transfers keep their exact SCL cycle count (the count includes
        # the SCL high time of a repeated START and of the STOP condition, one extra rising edge
        # each).
        s7_w,  _ = self.run_phy_7bit([dict(addr=0x50, data=0x02, len_tx=1)])
        s10_w, _ = self.run_phy_10bit([dict(addr=0x150, addr10=1, data=0x02, len_tx=1)])
        s7_r,  _ = self.run_phy_7bit([dict(addr=0x50, len_rx=1)])
        s7_wr, _ = self.run_phy_7bit([dict(addr=0x50, data=0x02, len_tx=1, len_rx=1)])
        s10_r, _ = self.run_phy_10bit([dict(addr=0x150, addr10=1, len_rx=1)])
        self.assertEqual(scl_rising_edges(s7_w),  19) # Address + 1 data byte + STOP.
        self.assertEqual(scl_rising_edges(s7_r),  19)
        self.assertEqual(scl_rising_edges(s7_wr), 38) # Repeated START: one more SCL high time.
        self.assertEqual(scl_rising_edges(s10_w), 28) # One extra address byte.
        self.assertEqual(scl_rising_edges(s10_r), 38) # Write preamble + read header, as a 1-byte
        # write-then-read: the 10-bit read takes exactly its specification occupancy.

    def run_phy_7bit(self, elements, addr=0x50):
        pads   = I2CPads()
        target = I2CTarget(pads, addr=addr)
        return self.run_phy(elements, target)

    def test_10bit_recovery_releases_bus(self):
        # A bus recovery between transfers leaves no target driving SDA: the next transfer
        # decodes cleanly.
        target, statuses = self.run_phy_10bit([
            dict(addr=0x150, addr10=1, data=0x02, len_tx=1, len_rx=1),
            dict(recover=1),
            dict(addr=0x150, addr10=1, len_rx=1),
        ])
        self.assertEqual(statuses[0]["data"], 0xc3)
        for status in statuses:
            self.assertEqual((status["nack"], status["bus_error"]), (0, 0))
        self.assertEqual(target.event_names()[-6:], [
            "ADDR 0x79 W", "ADDR2 0x50", "START", "ADDR 0x79 R", "RD 0xd4 NACK", "STOP"])
        # The bus is free at the end (no target holds SDA or SCL low).
        self.assertEqual(target.trace[-1][1:], (1, 1))

    def test_10bit_master_registers_write_then_read(self):
        # A 10-bit write-then-read through LiteI2C (crossbar + LiteI2CMaster registers).
        pads     = I2CPads()
        dut      = LiteI2C(self.sys_clk_freq, pads=pads)
        target   = I2CTarget(pads, addr=0x150, addr10=True)
        statuses = []
        elements = [
            dict(addr=0x150, addr10=1, data=0x02, len_tx=1, len_rx=2),
        ]
        run_simulation(dut, [master_transfer(dut.master, elements, statuses), target.generator()])
        self.assertEqual(target.event_names(), [
            "START", "ADDR 0x79 W", "ADDR2 0x50", "WR 0x02",
            "START", "ADDR 0x79 R", "RD 0xc3 ACK", "RD 0xd4 NACK", "STOP"])
        self.check_status(statuses[0], data=0xc3d4)


if __name__ == "__main__":
    unittest.main()
