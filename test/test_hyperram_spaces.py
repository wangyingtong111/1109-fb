#
# This file is part of LiteHyperBus
#
# SPDX-License-Identifier: BSD-2-Clause

import unittest

from migen import *

from litehyperbus.core.hyperbus import HyperRAM


class HyperRamPads:
    def __init__(self, dw=8):
        self.clk  = Signal()
        self.cs_n = Signal()
        self.dq   = Record([("oe", 1), ("o", dw),     ("i", dw)])
        self.rwds = Record([("oe", 1), ("o", dw//8),  ("i", dw//8)])


# HyperRAM device model for the 4:1 (sys_clk/4) portable core.
# - Captures the 48-bit Command/Address while CS is low and DQ is driven by the core.
# - Decodes memory vs register space from CA bit 46 and direction from bit 47.
# - On a register read, shifts the selected 16-bit register back during the data phases.
# - Records every physical command so tests can assert which space each one entered.
class HyperRamModel:
    def __init__(self, dut, regs=None):
        self.dut      = dut
        self.regs     = regs or {0: 0x0e76, 1: 0x0009, 2: 0x8f2f, 3: 0xffc1}
        self.commands = []  # (is_register, is_read, address_field)
        self.mem_writes = []
        self._last_read_index = 0

    _REG_ADDR_TO_INDEX = {
        0x00_00_00_00_00: 0,
        0x00_00_00_00_01: 1,
        0x00_01_00_00_00: 2,
        0x00_01_00_00_01: 3,
    }

    @passive
    def generator(self):
        # Capture commands. Mirrors a minimal single-purpose monitor: state 2 is the
        # command/address phase, and the CA is decoded once when that phase ends.
        dut = self.dut
        ca_bytes = []
        command_tick = 0
        prev_state = -1
        while True:
            state = yield dut.fsm.state

            if state == 2:
                if command_tick % 2 == 0:
                    ca_bytes.append((yield dut.pads.dq.o))
                command_tick += 1
            elif prev_state == 2:
                ca = 0
                for b in ca_bytes[:6]:
                    ca = (ca << 8) | b
                is_reg = (ca >> 46) & 1
                is_read = (ca >> 47) & 1
                addr = ca & (2**40 - 1)
                self.commands.append((is_reg, is_read, addr))
                if is_reg and is_read:
                    self._last_read_index = self._REG_ADDR_TO_INDEX[addr]
                ca_bytes = []
                command_tick = 0
            prev_state = state
            yield

    @passive
    def read_driver(self):
        # Drive register read data. Only writes dq.i (never reads multiple signals per cycle).
        dut = self.dut
        while True:
            state = yield dut.fsm.state
            if self._is_reg_read(state):
                idx = state - self._first_reg_read_state()
                word = self.regs[self._last_reg_index()]
                value = (word >> (8 * (3 - idx))) & 0xff if len(dut.pads.dq.o) == 8 else word
                yield dut.pads.dq.i.eq(value)
            else:
                yield dut.pads.dq.i.eq(0)

    def _reg_read_states(self):
        dw = len(self.dut.pads.dq.o)
        states = 4 if dw == 8 else 2
        # State order: IDLE, REG-ILLEGAL, SEND-COMMAND-ADDRESS, WAIT-LATENCY,
        # REG-WRITE-DATA*, REG-READ-DATA*, READ-WRITE-DATA*.
        first = 4 + states
        return list(range(first, first + states))

    def _first_reg_read_state(self):
        return self._reg_read_states()[0]

    def _is_reg_read(self, state):
        return state in self._reg_read_states()

    def _last_reg_index(self):
        return self._last_read_index


def reg_request(dut, we, adr, dat_w=0, model=None):
    yield dut.reg.stb.eq(1)
    yield dut.reg.we.eq(we)
    yield dut.reg.adr.eq(adr)
    yield dut.reg.dat_w.eq(dat_w)
    yield
    read_states = model._reg_read_states() if model is not None else None
    word = model.regs[adr] if model is not None else 0
    dw = len(dut.pads.dq.o)
    ack = 0
    # Wait until this new transaction is accepted (pending asserts), ignoring any response still
    # held from a previous register transaction.
    for _ in range(20):
        if (yield dut.reg.pending):
            break
        yield
    for _ in range(200):
        if not we and model is not None:
            state = yield dut.fsm.state
            if state in read_states:
                idx = state - read_states[0]
                value = (word >> (8 * (3 - idx))) & 0xff if dw == 8 else word
            else:
                value = 0
            yield dut.pads.dq.i.eq(value)
        else:
            yield
        yield
        ack = yield dut.reg.ack
        if ack:
            break
    data = yield dut.reg.dat_r
    error = yield dut.reg.error
    yield dut.reg.stb.eq(0)
    yield dut.pads.dq.i.eq(0)
    yield
    return data, error


def memory_read(dut, adr, word=0):
    # Inline memory read with DQ driven on the memory data phases (single-yield-per-cycle).
    yield dut.bus.cyc.eq(1)
    yield dut.bus.stb.eq(1)
    yield dut.bus.we.eq(0)
    yield dut.bus.adr.eq(adr)
    yield
    data = 0
    dw = len(dut.pads.dq.o)
    mem_states = {8: (12, 16), 16: (6, 8)}[dw]
    for _ in range(200):
        state = yield dut.fsm.state
        if mem_states[0] <= state < mem_states[1]:
            idx = state - mem_states[0]
            if dw == 8:
                value = (word >> (8 * (3 - idx))) & 0xff
            else:
                value = word & 0xffff
        else:
            value = 0
        yield dut.pads.dq.i.eq(value)
        yield
        if (yield dut.bus.ack):
            data = yield dut.bus.dat_r
            break
    yield dut.bus.cyc.eq(0)
    yield dut.bus.stb.eq(0)
    yield dut.pads.dq.i.eq(0)
    for _ in range(40):
        if (yield dut.fsm.state) == 0:
            break
        yield
    yield
    return data


class TestHyperRamSpaces(unittest.TestCase):
    def run_sim(self, generators):
        dut = HyperRAM(HyperRamPads())
        model = HyperRamModel(dut)
        run_simulation(dut, [
            generators(dut, model),
            model.generator(),
        ])
        return dut, model

    def test_register_read_keeps_space_and_value(self):
        def gen(dut, model):
            data, error = yield from reg_request(dut, 0, 2, model=model)
            self.assertEqual(data, 0x8f2f)
            self.assertEqual(error, 0)
            self.assertEqual(model.commands, [(1, 1, 0x00_01_00_00_00)])
        self.run_sim(gen)

    def test_register_read_zero_still_attributed_to_register_space(self):
        def gen(dut, model):
            model.regs[3] = 0x0000
            data, error = yield from reg_request(dut, 0, 3, model=model)
            # A legal zero register value is returned without error and tagged as register space.
            self.assertEqual(data, 0)
            self.assertEqual(error, 0)
            self.assertEqual(model.commands, [(1, 1, 0x00_01_00_00_01)])
        self.run_sim(gen)

    def test_register_write_drives_register_command(self):
        def gen(dut, model):
            _, error = yield from reg_request(dut, 1, 2, 0x1234)
            self.assertEqual(error, 0)
            self.assertEqual(model.commands, [(1, 0, 0x00_01_00_00_00)])
        self.run_sim(gen)

    def test_illegal_register_write_completes_without_physical_command(self):
        def gen(dut, model):
            pending_seen = 0
            yield dut.reg.stb.eq(1)
            yield dut.reg.we.eq(1)
            yield dut.reg.adr.eq(0)  # Identification register 0 is read-only.
            yield
            for _ in range(10):
                pending_seen |= yield dut.reg.pending
                if (yield dut.reg.ack):
                    break
                yield
            self.assertEqual(pending_seen, 1)
            self.assertEqual((yield dut.reg.error), 1)
            # CS never asserted and no command was captured.
            self.assertEqual(model.commands, [])
            yield dut.reg.stb.eq(0)
            yield
        self.run_sim(gen)

    def test_register_read_then_memory_read_are_independently_attributed(self):
        def gen(dut, model):
            reg_data, reg_error = yield from reg_request(dut, 0, 2, model=model)
            self.assertEqual((reg_data, reg_error), (0x8f2f, 0))

            # Switch to a normal memory read. The register response must remain in its own slot.
            mem_data = yield from memory_read(dut, 0x100, word=0x11223344)
            self.assertEqual(model.commands[0], (1, 1, 0x00_01_00_00_00))
            self.assertEqual(model.commands[1][0], 0)  # Memory space.
            self.assertEqual(model.commands[1][1], 1)  # Read direction.
            # Memory sideband status describes the memory transaction, not the earlier register one.
            self.assertEqual((yield dut.rsp_valid), 1)
            self.assertEqual((yield dut.rsp_space), 0)
            self.assertEqual((yield dut.rsp_we), 0)
            # Register response slot is untouched by the memory read.
            self.assertEqual((yield dut.reg.dat_r), 0x8f2f)
            self.assertEqual((yield dut.reg.ack), 1)
        self.run_sim(gen)

    def test_register_write_then_memory_read_use_separate_response_slots(self):
        def gen(dut, model):
            _, reg_error = yield from reg_request(dut, 1, 3, 0xabcd)
            self.assertEqual(reg_error, 0)
            # A following memory read cannot replace the register completion.
            yield from memory_read(dut, 0x200, word=0x55667788)
            self.assertEqual((yield dut.reg.ack), 1)
            self.assertEqual((yield dut.reg.error), 0)
            self.assertEqual(model.commands[0], (1, 0, 0x00_01_00_00_01))
            self.assertEqual(model.commands[1][0], 0)
        self.run_sim(gen)

    def test_adjacent_opposite_direction_requests_keep_physical_boundaries(self):
        def gen(dut, model):
            # Register write followed immediately by a register read: distinct physical commands,
            # each carrying its own direction.
            _, err_w = yield from reg_request(dut, 1, 2, 0x1234)
            data_r, err_r = yield from reg_request(dut, 0, 2, model=model)
            self.assertEqual((err_w, err_r, data_r), (0, 0, 0x8f2f))
            self.assertEqual(model.commands, [
                (1, 0, 0x00_01_00_00_00),  # Register write.
                (1, 1, 0x00_01_00_00_00),  # Register read.
            ])
            # Readback status reflects the most recent (read) transaction's direction.
            self.assertEqual((yield dut.rsp_space), 1)
            self.assertEqual((yield dut.rsp_we), 0)
        self.run_sim(gen)

    def test_illegal_register_access_never_drives_memory_pins(self):
        def gen(dut, model):
            yield dut.reg.stb.eq(1)
            yield dut.reg.we.eq(1)
            yield dut.reg.adr.eq(1)  # Identification register 1 is read-only.
            yield
            saw_illegal = False
            for _ in range(30):
                state = yield dut.fsm.state
                if state == 1:
                    saw_illegal = True
                yield
                if state == 0 and saw_illegal:
                    # Give the delayed response register a cycle to settle.
                    yield
                    break
            # The rejected transaction traverses the explicit illegal-completion state.
            self.assertTrue(saw_illegal)
            self.assertEqual((yield dut.reg.error), 1)
            # No physical command was captured and no memory/register access was started.
            self.assertEqual(model.commands, [])
            yield dut.reg.stb.eq(0)
            yield
        self.run_sim(gen)

    def test_latched_attributes_survive_request_change(self):
        # While a register read is in flight, changing the request inputs must not reinterpret it.
        def gen(dut, model):
            yield dut.reg.stb.eq(1)
            yield dut.reg.we.eq(0)
            yield dut.reg.adr.eq(2)
            yield
            # Wait until the read transaction is actually accepted (FSM leaves IDLE).
            for _ in range(10):
                if (yield dut.fsm.state) != 0:
                    break
                yield
            # Now mutate the external request inputs. The in-flight read keeps its own latched
            # direction/space and must still return the register value.
            yield dut.reg.we.eq(1)
            yield dut.reg.adr.eq(3)
            word = 0x8f2f
            read_states = model._reg_read_states()
            for _ in range(200):
                state = yield dut.fsm.state
                if state in read_states:
                    idx = state - read_states[0]
                    value = (word >> (8 * (3 - idx))) & 0xff if len(dut.pads.dq.o) == 8 else word
                else:
                    value = 0
                yield dut.pads.dq.i.eq(value)
                yield
                if (yield dut.reg.ack):
                    break
            data, error = (yield dut.reg.dat_r), (yield dut.reg.error)
            self.assertEqual((data, error), (0x8f2f, 0))
            self.assertEqual(model.commands, [(1, 1, 0x00_01_00_00_00)])
            yield dut.reg.stb.eq(0)
            yield dut.pads.dq.i.eq(0)
            yield
        self.run_sim(gen)


if __name__ == "__main__":
    unittest.main()
