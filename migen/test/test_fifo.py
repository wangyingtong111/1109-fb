import unittest
from itertools import count

from migen import *
from migen.fhdl import verilog
from migen.genlib.fifo import SyncFIFO

from migen.test.support import SimCase


class SyncFIFOCase(SimCase, unittest.TestCase):
    class TestBench(Module):
        def __init__(self):
            self.submodules.dut = SyncFIFO(64, 2)

            self.sync += [
                If(self.dut.we & self.dut.writable,
                    self.dut.din[:32].eq(self.dut.din[:32] + 1),
                    self.dut.din[32:].eq(self.dut.din[32:] + 2)
                )
            ]

    def test_run_sequence(self):
        seq = list(range(20))
        def gen():
            for cycle in count():
                # fire re and we at "random"
                yield self.tb.dut.we.eq(cycle % 2 == 0)
                yield self.tb.dut.re.eq(cycle % 3 == 0)
                # the output if valid must be correct
                if (yield self.tb.dut.readable) and (yield self.tb.dut.re):
                    try:
                        i = seq.pop(0)
                    except IndexError:
                        break
                    self.assertEqual((yield self.tb.dut.dout[:32]), i)
                    self.assertEqual((yield self.tb.dut.dout[32:]), i*2)
                yield
        self.run_with(gen())

    def test_replace(self):
        seq = [x for x in range(20) if x % 5]
        def gen():
            for cycle in count():
                yield self.tb.dut.we.eq(cycle % 2 == 0)
                yield self.tb.dut.re.eq(cycle % 7 == 0)
                yield self.tb.dut.replace.eq(
                    (yield self.tb.dut.din[:32]) % 5 == 1)
                if (yield self.tb.dut.readable) and (yield self.tb.dut.re):
                    try:
                        i = seq.pop(0)
                    except IndexError:
                        break
                    self.assertEqual((yield self.tb.dut.dout[:32]), i)
                    self.assertEqual((yield self.tb.dut.dout[32:]), i*2)
                yield
        self.run_with(gen())


class TailReplaceTestBench(Module):
    def __init__(self, depth=3, hi_wm=None):
        self.submodules.dut = SyncFIFO(8, depth, hi_wm=hi_wm)


def tail_replace_cycle(dut, value, take=False):
    yield dut.din.eq(value)
    yield dut.we.eq(1)
    yield dut.replace.eq(1)
    yield dut.re.eq(1 if take else 0)
    yield
    accepted = yield dut.replace_accepted
    head_before = yield dut.dout
    yield dut.din.eq(0)
    yield dut.we.eq(0)
    yield dut.replace.eq(0)
    yield dut.re.eq(0)
    yield
    return accepted, head_before


class SyncFIFOTailReplaceCase(unittest.TestCase):
    def test_verilog_conversion(self):
        verilog.convert(TailReplaceTestBench(3, 3))

    def test_three_slot_tail_wrap_with_concurrent_read(self):
        tb = TailReplaceTestBench(3, 3)

        def gen():
            yield
            for value in (11, 22, 33):
                yield from tb.dut.write(value)

            self.assertEqual((yield tb.dut.level), 3)
            self.assertEqual((yield tb.dut.writable), 0)
            self.assertEqual((yield tb.dut.readable), 1)
            self.assertEqual((yield tb.dut.almost_full), 1)
            self.assertEqual((yield tb.dut.dout), 11)

            accepted, head_before = yield from tail_replace_cycle(
                tb.dut, 99, take=True)
            self.assertEqual((accepted, head_before), (1, 11))
            self.assertEqual((yield tb.dut.dout), 22)
            self.assertEqual((yield tb.dut.level), 2)
            self.assertEqual((yield tb.dut.writable), 1)
            self.assertEqual((yield tb.dut.almost_full), 0)

            first = yield from tb.dut.read()
            second = yield from tb.dut.read()
            self.assertEqual((first, second), (22, 99))
            self.assertEqual((yield tb.dut.level), 0)
            self.assertEqual((yield tb.dut.readable), 0)

        run_simulation(tb, gen())

    def test_empty_and_single_public_head_boundaries(self):
        tb = TailReplaceTestBench(3, 3)

        def gen():
            yield

            accepted, head_before = yield from tail_replace_cycle(
                tb.dut, 99, take=False)
            self.assertEqual((accepted, head_before), (0, 0))
            self.assertEqual((yield tb.dut.level), 0)

            for value in (7, 8, 9):
                yield from tb.dut.write(value)
            for expected in (7, 8, 9):
                value = yield from tb.dut.read()
                self.assertEqual(value, expected)

            for value in (11, 22, 33):
                yield from tb.dut.write(value)
            yield from tb.dut.read()
            yield from tb.dut.read()
            self.assertEqual((yield tb.dut.dout), 33)
            self.assertEqual((yield tb.dut.level), 1)

            accepted, head_before = yield from tail_replace_cycle(
                tb.dut, 99, take=False)
            self.assertEqual((accepted, head_before), (1, 33))
            self.assertEqual((yield tb.dut.dout), 99)
            self.assertEqual((yield tb.dut.level), 1)
            value = yield from tb.dut.read()
            self.assertEqual(value, 99)

            for value in (11, 22, 33):
                yield from tb.dut.write(value)
            yield from tb.dut.read()
            yield from tb.dut.read()
            self.assertEqual((yield tb.dut.dout), 33)

            accepted, head_before = yield from tail_replace_cycle(
                tb.dut, 99, take=True)
            self.assertEqual((accepted, head_before), (0, 33))
            self.assertEqual((yield tb.dut.level), 0)
            self.assertEqual((yield tb.dut.readable), 0)

            yield from tb.dut.write(55)
            value = yield from tb.dut.read()
            self.assertEqual(value, 55)

        run_simulation(tb, gen())

    def test_arbitrary_depths_and_repeated_wraps(self):
        for depth in (2, 3, 4, 5, 7):
            with self.subTest(depth=depth):
                self._check_depth(depth)

    def _check_depth(self, depth):
        tb = TailReplaceTestBench(depth, depth)
        model = []

        def gen():
            yield
            next_value = 1

            for step in range(90):
                size = len(model)
                if size == 0:
                    operation = "write"
                elif size == depth:
                    operation = "replace_take" if step % 2 == 0 else "read"
                else:
                    operation = ("write", "read", "replace",
                                 "replace_take")[step % 4]

                if operation == "write":
                    value = next_value
                    next_value = (next_value + 1) & 0xFF
                    yield from tb.dut.write(value)
                    model.append(value)
                elif operation == "read":
                    value = yield from tb.dut.read()
                    self.assertEqual(value, model.pop(0))
                else:
                    take = operation == "replace_take"
                    value = (200 + step + depth) & 0xFF
                    accepted, head_before = yield from tail_replace_cycle(
                        tb.dut, value, take)
                    expected_accepted = bool(model) and not (
                        take and len(model) == 1)
                    self.assertEqual(accepted, int(expected_accepted))
                    if model:
                        self.assertEqual(head_before, model[0])
                    if accepted:
                        model[-1] = value
                    if take and model:
                        model.pop(0)

                level = yield tb.dut.level
                writable = yield tb.dut.writable
                readable = yield tb.dut.readable
                almost_full = yield tb.dut.almost_full
                self.assertEqual(level, len(model))
                self.assertEqual(writable, int(len(model) < depth))
                self.assertEqual(readable, int(bool(model)))
                self.assertEqual(almost_full, int(len(model) >= depth))
                if model:
                    dout = yield tb.dut.dout
                    self.assertEqual(dout, model[0])

            while model:
                value = yield from tb.dut.read()
                self.assertEqual(value, model.pop(0))
            self.assertEqual((yield tb.dut.level), 0)

        run_simulation(tb, gen())
