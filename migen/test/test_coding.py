import unittest

from migen import *
from migen.genlib.coding import *

from migen.test.support import SimCase


class EncCase(SimCase, unittest.TestCase):
    class TestBench(Module):
        def __init__(self):
            self.submodules.dut = Encoder(8)

    def test_sizes(self):
        self.assertEqual(len(self.tb.dut.i), 8)
        self.assertEqual(len(self.tb.dut.o), 3)
        self.assertEqual(len(self.tb.dut.n), 1)

    def test_run_sequence(self):
        seq = list(range(1<<8))
        def gen():
            for _ in range(256):
                if seq:
                    yield self.tb.dut.i.eq(seq.pop(0))
                if (yield self.tb.dut.n):
                    self.assertNotIn((yield self.tb.dut.i), [1<<i for i in range(8)])
                else:
                    self.assertEqual((yield self.tb.dut.i), 1<<(yield self.tb.dut.o))
                yield
        self.run_with(gen())


class PrioEncCase(SimCase, unittest.TestCase):
    class TestBench(Module):
        def __init__(self):
            self.submodules.dut = PriorityEncoder(8)

    def test_sizes(self):
        self.assertEqual(len(self.tb.dut.i), 8)
        self.assertEqual(len(self.tb.dut.o), 3)
        self.assertEqual(len(self.tb.dut.n), 1)

    def test_run_sequence(self):
        seq = list(range(1<<8))
        def gen():
            for _ in range(256):
                if seq:
                    yield self.tb.dut.i.eq(seq.pop(0))
                i = yield self.tb.dut.i
                if (yield self.tb.dut.n):
                    self.assertEqual(i, 0)
                else:
                    o = yield self.tb.dut.o
                    if o > 0:
                        self.assertEqual(i & 1<<(o - 1), 0)
                    self.assertGreaterEqual(i, 1<<o)
                yield
        self.run_with(gen())


class DecCase(SimCase, unittest.TestCase):
    class TestBench(Module):
        def __init__(self):
            self.submodules.dut = Decoder(8)

    def test_sizes(self):
        self.assertEqual(len(self.tb.dut.i), 3)
        self.assertEqual(len(self.tb.dut.o), 8)
        self.assertEqual(len(self.tb.dut.n), 1)

    def test_run_sequence(self):
        seq = list(range(8*2))
        def gen():
            for _ in range(256):
                if seq:
                    i = seq.pop()
                    yield self.tb.dut.i.eq(i//2)
                    yield self.tb.dut.n.eq(i%2)
                i = yield self.tb.dut.i
                o = yield self.tb.dut.o
                if (yield self.tb.dut.n):
                    self.assertEqual(o, 0)
                else:
                    self.assertEqual(o, 1<<i)
        self.run_with(gen())


class SmallPrioEncCase(SimCase, unittest.TestCase):
    class TestBench(Module):
        def __init__(self):
            self.submodules.dut = PriorityEncoder(1)

    def test_sizes(self):
        self.assertEqual(len(self.tb.dut.i), 1)
        self.assertEqual(len(self.tb.dut.o), 1)
        self.assertEqual(len(self.tb.dut.n), 1)

    def test_run_sequence(self):
        seq = list(range(1))
        def gen():
            for _ in range(5):
                if seq:
                    yield self.tb.dut.i.eq(seq.pop(0))
                i = yield self.tb.dut.i
                if (yield self.tb.dut.n):
                    self.assertEqual(i, 0)
                else:
                    o = yield self.tb.dut.o
                    if o > 0:
                        self.assertEqual(i & 1<<(o - 1), 0)
                    self.assertGreaterEqual(i, 1<<o)
                yield
        self.run_with(gen())


class DiagnosticEncCase(SimCase, unittest.TestCase):
    class TestBench(Module):
        def __init__(self):
            self.submodules.dut = Encoder(129, diagnostic=True)

    def test_sizes(self):
        self.assertEqual(len(self.tb.dut.i), 129)
        self.assertEqual(len(self.tb.dut.o), 8)
        self.assertEqual(len(self.tb.dut.n), 1)
        self.assertEqual(len(self.tb.dut.status), 2)
        self.assertEqual(len(self.tb.dut.group), 3)
        self.assertEqual(len(self.tb.dut.index), 5)
        self.assertEqual(self.tb.dut.group_widths, (32, 32, 32, 32, 1))

    def test_states(self):
        sequence = [
            0,
            1,
            (1 << 10) | (1 << 11),
            1 << 128,
            (1 << 31) | (1 << 32),
            (1 << 1) | (1 << 128),
            0,
            1 << 32,
        ]
        expected = [
            (0, 1, 0, 1, 0, 0, 0, 0, 0, 0, 0, 0, 0),
            (0, 0, 1, 0, 0, 1, 0, 0, 1, 1, 0, 0, 0),
            (0, 1, 0, 0, 1, 2, 0, 0, 2, 0, 1, 1, 0),
            (128, 0, 1, 0, 0, 1, 4, 0, 256, 16, 0, 0, 0),
            (0, 1, 0, 0, 1, 3, 0, 0, 5, 3, 0, 0, 1),
            (0, 1, 0, 0, 1, 3, 0, 0, 257, 17, 0, 0, 1),
            (0, 1, 0, 1, 0, 0, 0, 0, 0, 0, 0, 0, 0),
            (32, 0, 1, 0, 0, 1, 1, 0, 4, 2, 0, 0, 0),
        ]

        def gen():
            for value, reference in zip(sequence, expected):
                yield self.tb.dut.i.eq(value)
                yield
                (o, n, valid, none, conflict, status, group, index,
                 group_status, group_valid, group_conflict, local_conflict,
                 cross_group_conflict) = reference
                self.assertEqual((yield self.tb.dut.o), o)
                self.assertEqual((yield self.tb.dut.n), n)
                self.assertEqual((yield self.tb.dut.valid), valid)
                self.assertEqual((yield self.tb.dut.none), none)
                self.assertEqual((yield self.tb.dut.conflict), conflict)
                self.assertEqual((yield self.tb.dut.status), status)
                self.assertEqual((yield self.tb.dut.group), group)
                self.assertEqual((yield self.tb.dut.index), index)
                self.assertEqual((yield self.tb.dut.group_status), group_status)
                self.assertEqual((yield self.tb.dut.group_valid), group_valid)
                self.assertEqual((yield self.tb.dut.group_conflict), group_conflict)
                self.assertEqual((yield self.tb.dut.local_conflict), local_conflict)
                self.assertEqual(
                    (yield self.tb.dut.cross_group_conflict),
                    cross_group_conflict
                )

        self.run_with(gen())

    def test_group_boundaries(self):
        for width in (3, 33, 129):
            tb = Module()
            tb.submodules.dut = Encoder(width, diagnostic=True)
            boundaries = [0, width - 1]
            if width > 32:
                boundaries += [31, 32]
            if width > 64:
                boundaries += [63, 64, 127, 128]
            boundaries = sorted(set(bit for bit in boundaries if bit < width))

            def gen():
                for bit in boundaries:
                    yield tb.dut.i.eq(1 << bit)
                    yield
                    self.assertEqual((yield tb.dut.o), bit)
                    self.assertEqual((yield tb.dut.valid), 1)
                    self.assertEqual((yield tb.dut.status), 1)

                    offset = 0
                    for group, group_width in enumerate(tb.dut.group_widths):
                        if offset <= bit < offset + group_width:
                            self.assertEqual((yield tb.dut.group), group)
                            self.assertEqual((yield tb.dut.index), bit - offset)
                            break
                        offset += group_width

            run_simulation(tb, gen())
