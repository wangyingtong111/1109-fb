#
# This file is part of LiteHyperBus
#
# SPDX-License-Identifier: BSD-2-Clause

import unittest

from migen import *

from litehyperbus.core.hyperbus import HyperRAM


class Pads: pass


class HyperRamPads:
    def __init__(self, dw=8):
        self.clk  = Signal()
        self.cs_n = Signal()
        self.dq   = Record([("oe", 1), ("o", dw),    ("i", dw)])
        self.rwds = Record([("oe", 1), ("o", dw//8), ("i", dw//8)])


class TurnaroundModel:
    """External-side model + recorder shared by the turnaround regression tests."""
    def __init__(self, dut, drive_value):
        self.dut = dut
        self.drive_value = drive_value
        self.log = []

    def drive(self, cycles):
        # The external side only drives DQ once the FPGA has released the bus. It presents a
        # constant pattern that may be identical to previously written data, so ownership change
        # cannot be inferred from the bit values themselves.
        dut = self.dut
        for _ in range(cycles):
            if (yield dut.pads.dq.oe) == 0:
                yield dut.pads.dq.i.eq(self.drive_value)
            yield

    def record(self, cycles):
        dut = self.dut
        for _ in range(cycles):
            self.log.append((
                (yield dut.pads.cs_n),
                (yield dut.pads.dq.oe),
                (yield dut.pads.rwds.oe),
                (yield dut.bus.ack),
                (yield dut.bus.we),
            ))
            yield


def _drive_request(dut, we, adr, data=0):
    yield dut.bus.cyc.eq(1)
    yield dut.bus.stb.eq(1)
    yield dut.bus.we.eq(we)
    yield dut.bus.adr.eq(adr)
    yield dut.bus.dat_w.eq(data)
    yield dut.bus.sel.eq(0b1111)
    yield dut.bus.cti.eq(0)


def _wait_ack(dut, read=False, timeout=400):
    waited = 0
    while not (yield dut.bus.ack):
        yield
        waited += 1
        if waited > timeout:
            raise TimeoutError("wishbone request was never acknowledged")
    data = (yield dut.bus.dat_r) if read else None
    yield
    return data


def _release_gaps(log):
    """Return every CSn-high released interval as (start_index, length) in sys_clk cycles."""
    gaps = []
    length = 0
    start = 0
    for index, (cs_n, _, _, _, _) in enumerate(log):
        if cs_n:
            if length == 0:
                start = index
            length += 1
        elif length:
            gaps.append((start, length))
            length = 0
    if length:
        gaps.append((start, length))
    return gaps


class TestTurnaround(unittest.TestCase):
    SIM_CYCLES = 320

    def _dut(self):
        return HyperRAM(HyperRamPads())

    def _gens(self, dut, model, master, checker=None):
        gens = [master(dut), model.drive(self.SIM_CYCLES),
                model.record(self.SIM_CYCLES)]
        if checker is not None:
            gens.append(checker(dut, self.SIM_CYCLES))
        return gens

    def test_write_then_read_no_deadlock(self):
        """A read presented immediately after a write ack must be served, not deadlock the FSM."""
        dut = self._dut()
        model = TurnaroundModel(dut, drive_value=0xAB)

        def fpga_gen(dut):
            yield from _drive_request(dut, 1, 0x10, 0x11223344)
            yield from _wait_ack(dut)
            yield from _drive_request(dut, 0, 0x11)
            data = yield from _wait_ack(dut, read=True)
            self.assertEqual(data, 0xABABABAB)
            yield dut.bus.cyc.eq(0)
            yield dut.bus.stb.eq(0)
            for _ in range(8):
                yield

        run_simulation(dut, self._gens(dut, model, fpga_gen))

    def test_turnaround_release_order_and_window(self):
        """On a R/W switch: dq.oe is released before the new command, CSn stays high for the
        device boundary (8 sys_clk) and at most one extra sys_clk cycle before re-assertion."""
        dut = self._dut()
        model = TurnaroundModel(dut, drive_value=0xAB)

        def fpga_gen(dut):
            yield from _drive_request(dut, 1, 0x10, 0x11223344)
            yield from _wait_ack(dut)
            yield from _drive_request(dut, 0, 0x11)
            yield from _wait_ack(dut, read=True)
            yield dut.bus.cyc.eq(0)
            yield dut.bus.stb.eq(0)
            for _ in range(8):
                yield

        run_simulation(dut, self._gens(dut, model, fpga_gen))

        gaps = _release_gaps(model.log)
        # The first CSn-high interval precedes the initial command; the turnaround is the next
        # one, i.e. the release between the finished write and the new read command.
        self.assertGreaterEqual(len(gaps), 2)
        turnaround_start, turnaround = gaps[1]
        # The pads must be released for at least the device t_CSH/t_RWDS_H boundary (8 sys_clk).
        self.assertGreaterEqual(turnaround, 8)
        # The phase-aligned acceptance bounds the extra wait to one RAM period (4 sys_clk) beyond
        # the boundary, i.e. the turnaround never grows unboundedly.
        self.assertLessEqual(turnaround, 12)

        # While CSn is high during the turnaround, the data pads must stay released; dq.oe may
        # only go high again together with (or after) CSn going low for the new command.
        in_gap = False
        for index, (cs_n, dq_oe, rwds_oe, _, _) in enumerate(model.log):
            if cs_n:
                in_gap = True
                self.assertEqual(dq_oe, 0)
                self.assertEqual(rwds_oe, 0)
            elif in_gap and index > turnaround_start:
                in_gap = False

    def test_same_direction_has_no_extra_idle(self):
        """Two consecutive reads keep CSn asserted across the boundary (no turnaround gap)."""
        dut = self._dut()
        model = TurnaroundModel(dut, drive_value=0xCD)

        def fpga_gen(dut):
            yield from _drive_request(dut, 0, 0x10)
            first = yield from _wait_ack(dut, read=True)
            self.assertEqual(first, 0xCDCDCDCD)
            yield from _drive_request(dut, 0, 0x11)
            second = yield from _wait_ack(dut, read=True)
            self.assertEqual(second, 0xCDCDCDCD)
            yield dut.bus.cyc.eq(0)
            yield dut.bus.stb.eq(0)
            for _ in range(8):
                yield

        run_simulation(dut, self._gens(dut, model, fpga_gen))

        # Between the two reads CSn must not be deasserted: only the initial and final gaps exist,
        # i.e. there is no inter-transaction turnaround gap.
        gaps = _release_gaps(model.log)
        self.assertEqual(len(gaps), 2)

    def test_no_false_ack_with_same_external_data(self):
        """Even if the external pattern equals the previously written word, a read is only
        acknowledged after the bus has been released and the external side actually drives it."""
        pattern = 0x11
        dut = self._dut()
        model = TurnaroundModel(dut, drive_value=pattern)
        seen = {"ack_while_driving": 0, "ack_while_released": 0}

        def fpga_gen(dut):
            yield from _drive_request(dut, 1, 0x10, 0x11111111)
            yield from _wait_ack(dut)
            yield from _drive_request(dut, 0, 0x11)
            data = yield from _wait_ack(dut, read=True)
            self.assertEqual(data, 0x11111111)
            yield dut.bus.cyc.eq(0)
            yield dut.bus.stb.eq(0)
            for _ in range(8):
                yield

        def checker(dut, cycles):
            for _ in range(cycles):
                if (yield dut.bus.ack) and not (yield dut.bus.we):
                    if (yield dut.pads.dq.oe):
                        seen["ack_while_driving"] += 1
                    else:
                        seen["ack_while_released"] += 1
                yield

        run_simulation(dut, self._gens(dut, model, fpga_gen, checker))
        self.assertEqual(seen["ack_while_driving"], 0)
        self.assertGreaterEqual(seen["ack_while_released"], 1)


if __name__ == "__main__":
    unittest.main()
