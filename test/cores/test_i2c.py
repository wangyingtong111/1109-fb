#!/usr/bin/env python3
#
# This file is part of MiSoC and has been adapted/modified for Litex.
#
# Copyright 2007-2023 / M-Labs Ltd
# Copyright 2012-2015 / Enjoy-Digital
# Copyright from Misoc LICENCE file added above
#
# Copyright 2023 Andrew Dennison <andrew@motec.com.au>
#
# SPDX-License-Identifier: BSD-2-Clause

import unittest

from migen import *
from migen.fhdl.specials import Tristate

from litex.soc.cores.i2c import *

from test.support.common import MockTristate


class _MockPads:
    def __init__(self):
        self.scl = Signal()
        self.sda = Signal()


class TestI2C(unittest.TestCase):
    def test_i2c(self):
        pads = _MockPads()
        dut = I2CMaster(pads)

        def check_trans(scl, sda, msg=""):
            scl, sda = int(scl), int(sda)
            scl_init, sda_init = (yield dut.scl_t.i), (yield dut.sda_t.i)
            timeout = 0
            while True:
                scl_now, sda_now = (yield dut.scl_t.i), (yield dut.sda_t.i)
                if scl_now == scl and sda_now == sda:
                    return
                timeout += 1
                self.assertLess(timeout, 20,
                    f"\n*** {msg} timeout. Waiting for: " +
                    f"scl:{scl_now} checking:{scl_init}=>{scl} " +
                    f"sda:{sda_now} checking:{sda_init}=>{sda} ***"
                )
                yield

        def wait_idle(do=lambda: ()):
            timeout = 0
            while True:
                timeout += 1
                self.assertLess(timeout, 20)
                idle = ((yield from dut.bus.read(I2C_XFER_ADDR)) & I2C_IDLE) != 0
                if idle:
                    return
                yield

        def write_bit(value):
            # print(f"write_bit:{value}")
            yield from check_trans(scl=False, sda=value)
            yield from check_trans(scl=True, sda=value)

        def write_ack(value):
            # print(f"write_ack:{value}")
            yield from check_trans(scl=False, sda=not value)
            yield from check_trans(scl=True, sda=not value)
            yield from wait_idle()

        def read_bit(value):
            print(f"read_bit:{value}")
            yield dut.sda_tristate.i_mock.eq(value)
            yield from check_trans(scl=True, sda=value)
            yield from check_trans(scl=False, sda=value)
            yield dut.sda_tristate.i_mock.eq(True)

        def read_ack(value):
            #print(f"read_ack:{value}")
            yield from check_trans(scl=False, sda=True)
            yield dut.sda_tristate.i_mock.eq(not value)
            yield from check_trans(scl=True,  sda=not value)
            yield from wait_idle()
            yield dut.sda_tristate.i_mock.eq(True)
            ack = ((yield from dut.bus.read(I2C_XFER_ADDR)) & I2C_ACK) != 0
            self.assertEqual(ack, value)

        def i2c_restart():
            yield from check_trans(scl=False, sda=True, msg="checking restart precondition")
            yield from dut.bus.write(I2C_XFER_ADDR, I2C_START)
            yield from check_trans(scl=False, sda=True, msg="checking restart0")
            yield from check_trans(scl=True, sda=True, msg="checking restart1")
            yield from check_trans(scl=True, sda=False, msg="checking start0")
            yield from wait_idle()

        def i2c_start():
            yield from check_trans(scl=True, sda=True, msg="checking start precondition")
            yield from dut.bus.write(I2C_XFER_ADDR, I2C_START)
            yield from check_trans(scl=True, sda=False, msg="checking start0")
            yield from wait_idle()

        def i2c_stop():
            yield from check_trans(scl=False, sda=True, msg="checking stop after read or write")
            yield from dut.bus.write(I2C_XFER_ADDR, I2C_STOP)
            yield from check_trans(scl=False, sda=False, msg="checking STOP0")
            yield from check_trans(scl=True, sda=False, msg="checking STOP1")
            yield from check_trans(scl=True, sda=True, msg="checking STOP2")
            yield from wait_idle()

        def i2c_write(value, ack=True):
            value = int(value)
            test_bin = "{0:08b}".format(value)
            # print(f"I2C_WRITE | {hex(value)}:0x{test_bin}")
            yield from dut.bus.write(I2C_XFER_ADDR, I2C_WRITE | value)
            for i in list(test_bin):
                yield from write_bit(int(i))
            yield from read_ack(True)

        def i2c_read(value, ack=True):
            value = int(value)
            test_bin = "{0:08b}".format(value)
            print(f"I2C_READ | {hex(value)}:0x{test_bin}")
            yield from dut.bus.write(I2C_XFER_ADDR, I2C_READ | (I2C_ACK if ack else 0))
            for i in list(test_bin):
                yield from read_bit(int(i))
            yield dut.sda_tristate.i_mock.eq(True)
            data = (yield from dut.bus.read(I2C_XFER_ADDR)) & 0xFF
            self.assertEqual(data, value)
            yield from write_ack(ack)

        def check():
            yield from dut.bus.write(I2C_CONFIG_ADDR, 4)
            data = (yield from dut.bus.read(I2C_CONFIG_ADDR)) & 0xFF
            self.assertEqual(data, 4)

            print("write 1 byte 0x18 to address 0x41")
            yield from i2c_start()
            yield from i2c_write(0x41 << 1 | 0)
            yield from i2c_write(0x18, ack=False)
            yield from i2c_stop()

            print("read 1 byte from address 0x41")
            yield from i2c_start()
            yield from i2c_write(0x41 << 1 | 1)
            yield from i2c_read(0x18, ack=False)

            print("write 2 bytes 0x10 0x00 to address 0x11")
            yield from i2c_restart()
            yield from i2c_write(0x11 << 1 | 0)
            yield from i2c_write(0x10, ack=True)
            yield from i2c_write(0x00, ack=False)
            yield from i2c_stop()

            print("read 1 byte from address 0x11")
            yield from i2c_start()
            yield from i2c_write(0x11 << 1 | 1)
            yield from i2c_read(0x81, ack=False)

            print("read 2 bytes from address 0x55")
            yield from i2c_restart()
            yield from i2c_write(0x55 << 1 | 1)
            yield from i2c_read(0xDE, ack=True)
            yield from i2c_read(0xAD, ack=False)
            yield from i2c_stop()

        clocks = {
            "sys": 10,
            "async": (10, 3),
        }
        generators = {
            "sys": [
                check(),
            ],
        }
        run_simulation(dut, generators, clocks, special_overrides={Tristate: MockTristate}, vcd_name="i2c.vcd")

    def test_i2c_clock_stretch(self):
        pads = _MockPads()
        dut = I2CMaster(pads)

        def check_trans(scl, sda, msg="", timeout=20):
            scl, sda = int(scl), int(sda)
            timeout_count = 0
            while True:
                scl_now, sda_now = (yield dut.scl_t.i), (yield dut.sda_t.i)
                if scl_now == scl and sda_now == sda:
                    return
                timeout_count += 1
                self.assertLess(timeout_count, timeout,
                    f"\n*** {msg} timeout. Waiting for: " +
                    f"scl:{scl_now} checking:=>{scl} " +
                    f"sda:{sda_now} checking:=>{sda} ***"
                )
                yield

        def wait_idle(do=lambda: ()):
            timeout = 0
            while True:
                timeout += 1
                self.assertLess(timeout, 20)
                idle = ((yield from dut.bus.read(I2C_XFER_ADDR)) & I2C_IDLE) != 0
                if idle:
                    return
                yield

        def write_bit(value):
            yield from check_trans(scl=False, sda=value)
            yield from check_trans(scl=True, sda=value)

        def write_ack(value):
            yield from check_trans(scl=False, sda=not value)
            yield from check_trans(scl=True, sda=not value)
            yield from wait_idle()

        def read_bit(value):
            yield dut.sda_tristate.i_mock.eq(value)
            yield from check_trans(scl=True, sda=value)
            yield from check_trans(scl=False, sda=value)
            yield dut.sda_tristate.i_mock.eq(True)

        def read_ack(value):
            yield from check_trans(scl=False, sda=True)
            yield dut.sda_tristate.i_mock.eq(not value)
            yield from check_trans(scl=True,  sda=not value)
            yield from wait_idle()
            yield dut.sda_tristate.i_mock.eq(True)
            ack = ((yield from dut.bus.read(I2C_XFER_ADDR)) & I2C_ACK) != 0
            self.assertEqual(ack, value)

        def i2c_start():
            yield from check_trans(scl=True, sda=True, msg="checking start precondition")
            yield from dut.bus.write(I2C_XFER_ADDR, I2C_START)
            yield from check_trans(scl=True, sda=False, msg="checking start0")
            yield from wait_idle()

        def i2c_stop():
            yield from check_trans(scl=False, sda=True, msg="checking stop after read or write")
            yield from dut.bus.write(I2C_XFER_ADDR, I2C_STOP)
            yield from check_trans(scl=False, sda=False, msg="checking STOP0")
            yield from check_trans(scl=True, sda=False, msg="checking STOP1")
            yield from check_trans(scl=True, sda=True, msg="checking STOP2")
            yield from wait_idle()

        def i2c_write(value, ack=True):
            value = int(value)
            test_bin = "{0:08b}".format(value)
            yield from dut.bus.write(I2C_XFER_ADDR, I2C_WRITE | value)
            for i in list(test_bin):
                yield from write_bit(int(i))
            yield from read_ack(ack)

        def i2c_read(value, ack=True):
            value = int(value)
            test_bin = "{0:08b}".format(value)
            yield from dut.bus.write(I2C_XFER_ADDR, I2C_READ | (I2C_ACK if ack else 0))
            for i in list(test_bin):
                yield from read_bit(int(i))
            yield dut.sda_tristate.i_mock.eq(True)
            data = (yield from dut.bus.read(I2C_XFER_ADDR)) & 0xFF
            self.assertEqual(data, value)
            yield from write_ack(ack)

        # Clock stretching helpers: the slave stretches SCL by holding the
        # line low while the master has released it.
        def scl_stretch():
            yield dut.scl_tristate.i_mock.eq(False)

        def scl_release():
            yield dut.scl_tristate.i_mock.eq(True)

        def wait_scl_released():
            # Wait until the master has released SCL (scl_o = 1).
            timeout = 0
            while not (yield dut.i2c.scl_o):
                timeout += 1
                self.assertLess(timeout, 40)
                yield

        def assert_stretched(sda, cycles):
            # While stretched the machine must hold: SCL stays low, SDA keeps
            # its value and idle never asserts (a spurious idle would let the
            # driver issue the next command early and desync the bus).
            for _ in range(cycles):
                self.assertEqual((yield dut.scl_t.i), 0, "SCL rose during stretch")
                self.assertEqual((yield dut.sda_t.i), int(sda), "SDA changed during stretch")
                self.assertEqual((yield dut.i2c.idle), 0, "idle asserted during stretch")
                yield
            # Repeated status reads are side-effect free and keep reporting busy.
            for _ in range(3):
                idle = ((yield from dut.bus.read(I2C_XFER_ADDR)) & I2C_IDLE)
                self.assertEqual(idle, 0)

        def stretched_restart(div):
            # Slave stretches the clock when the master schedules a repeated
            # start after the address ACK.
            yield from i2c_start()
            yield from i2c_write(0x41 << 1 | 0)
            yield from i2c_write(0x18)
            yield from scl_stretch()
            yield from dut.bus.write(I2C_XFER_ADDR, I2C_START)
            yield from wait_scl_released()
            # No START (SDA falling while SCL high) and no idle while stretched.
            yield from assert_stretched(sda=1, cycles=3 * (div + 1))
            yield from scl_release()
            # Bounded wait: the repeated start completes about one clk2x period later.
            yield from check_trans(scl=True, sda=True,  msg="scl rises after release", timeout=div + 6)
            yield from check_trans(scl=True, sda=False, msg="start0 after release",    timeout=div + 6)
            yield from wait_idle()
            # The transaction continues undisturbed.
            yield from i2c_write(0x41 << 1 | 1)
            yield from i2c_read(0x5A, ack=False)
            yield from i2c_stop()

        def stretched_write_bit(div):
            # Slave stretches a data bit during the address phase.
            yield from i2c_start()
            yield from dut.bus.write(I2C_XFER_ADDR, I2C_WRITE | (0x41 << 1))
            yield from write_bit(1)                     # first bit of 0x82
            yield from check_trans(scl=False, sda=0)    # second bit low phase
            yield from scl_stretch()                    # slave holds SCL low from now
            yield from wait_scl_released()              # master released SCL for the high phase
            yield from assert_stretched(sda=0, cycles=3 * (div + 1))
            yield from scl_release()
            yield from check_trans(scl=True,  sda=0)    # stretched high phase completes
            yield from check_trans(scl=False, sda=0)
            yield from write_bit(0)
            yield from write_bit(0)
            yield from write_bit(0)
            yield from write_bit(0)
            yield from write_bit(1)
            yield from write_bit(0)
            yield from read_ack(True)
            yield from i2c_stop()

        def stretched_read_bit(div):
            # Slave stretches the first data bit right after the read
            # direction switch: no extra START/STOP may appear.
            yield from i2c_start()
            yield from i2c_write(0x41 << 1 | 1)
            yield from scl_stretch()
            yield from dut.bus.write(I2C_XFER_ADDR, I2C_READ | I2C_ACK)
            yield from wait_scl_released()
            yield dut.sda_tristate.i_mock.eq(False) # slave: first bit of 0x35 is 0
            yield
            yield from assert_stretched(sda=0, cycles=3 * (div + 1))
            yield from scl_release()
            yield from check_trans(scl=True,  sda=False)
            yield from check_trans(scl=False, sda=False)
            for bit in [0, 1, 1, 0, 1, 0, 1]: # remaining bits of 0x35
                yield from read_bit(bit)
            yield dut.sda_tristate.i_mock.eq(True)
            data = (yield from dut.bus.read(I2C_XFER_ADDR)) & 0xFF
            self.assertEqual(data, 0x35)
            yield from write_ack(True)
            yield from i2c_stop()

        def stretched_ack(div):
            # Slave stretches the ACK phase: the ACK must still be sampled
            # and attributed to the byte it belongs to.
            yield from i2c_start()
            yield from i2c_write(0x11 << 1 | 0)
            yield from dut.bus.write(I2C_XFER_ADDR, I2C_WRITE | 0x10)
            for bit in "00010000":
                yield from write_bit(int(bit))
            yield from check_trans(scl=False, sda=True) # master releases SDA for ACK
            yield from scl_stretch()
            yield dut.sda_tristate.i_mock.eq(False)     # slave pulls SDA low: ACK
            yield from wait_scl_released()
            yield from assert_stretched(sda=0, cycles=3 * (div + 1))
            yield from scl_release()
            yield from check_trans(scl=True, sda=False) # ACK valid once SCL rises
            yield from wait_idle()
            yield dut.sda_tristate.i_mock.eq(True)
            ack = ((yield from dut.bus.read(I2C_XFER_ADDR)) & I2C_ACK) != 0
            self.assertEqual(ack, True)
            # Next byte is NACKed without stretch: no confusion between bytes.
            yield from i2c_write(0x00, ack=False)
            yield from i2c_stop()

        def check():
            for div in (4, 9): # the two commonly used speed grades
                yield from dut.bus.write(I2C_CONFIG_ADDR, div)
                for _ in range(4):
                    yield
                yield from stretched_restart(div)
                yield from stretched_write_bit(div)
                yield from stretched_read_bit(div)
                yield from stretched_ack(div)

        run_simulation(dut, check(), special_overrides={Tristate: MockTristate}, vcd_name="i2c_clock_stretch.vcd")

    def test_i2c_timing(self):
        # Without clock stretching the original timing must be preserved:
        # one clk2x half-period (div + 1 sys cycles) per FSM state.
        for div in (4, 9): # the two commonly used speed grades
            pads = _MockPads()
            dut = I2CMaster(pads)
            period = div + 1

            def measure(cmd):
                yield from dut.bus.write(I2C_XFER_ADDR, cmd)
                cycles = 0
                while not (yield dut.i2c.idle):
                    cycles += 1
                    yield
                for _ in range(4):
                    yield
                return cycles

            def check():
                yield from dut.bus.write(I2C_CONFIG_ADDR, div)
                for _ in range(4):
                    yield
                self.assertEqual((yield from measure(I2C_START)),            1 * period + 1)
                self.assertEqual((yield from measure(I2C_WRITE | 0x82)),    19 * period)
                self.assertEqual((yield from measure(I2C_READ | I2C_ACK)),  18 * period)
                self.assertEqual((yield from measure(I2C_STOP)),             3 * period)

            run_simulation(dut, check(), special_overrides={Tristate: MockTristate})

if __name__ == "__main__":
    unittest.main()
