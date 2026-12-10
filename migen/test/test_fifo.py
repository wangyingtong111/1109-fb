import unittest
from itertools import count

from migen import *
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


def _record(timestamp, value=0x1234):
    return (timestamp << 32) | value


def _run_revision_vectors(depth, vectors, width=64):
    dut = SyncFIFO(width, depth)
    readback = []
    status = []

    def drive(vector):
        we, replace, read_enable, data = vector
        yield dut.din.eq(data)
        yield dut.we.eq(we)
        yield dut.replace.eq(replace)
        yield dut.re.eq(read_enable)

    def generator():
        yield from drive(vectors[0])
        for index, vector in enumerate(vectors):
            yield
            level = yield dut.level
            writable = yield dut.writable
            readable = yield dut.readable
            replaceable = yield dut.replaceable
            dout = yield dut.dout
            status.append((level, writable, readable, replaceable))
            if vector[2] and readable:
                readback.append(dout)
            if index + 1 < len(vectors):
                yield from drive(vectors[index + 1])

    run_simulation(dut, generator())
    return readback, status


class SyncFIFORevisionCase(unittest.TestCase):
    def test_depth1_simultaneous_read_and_write(self):
        first = _record(100, 0xABCD)
        second = _record(200, 0xABCD)
        vectors = [
            (1, 0, 0, first),
            (1, 0, 1, second),
            (0, 0, 1, 0),
        ]
        readback, status = _run_revision_vectors(1, vectors)
        self.assertEqual(readback, [first, second])
        self.assertEqual(status[1], (1, 1, 1, 1))
        self.assertEqual(status[2], (1, 1, 1, 1))

    def test_full_queue_revises_tail_while_reading_head(self):
        records = [_record(timestamp) for timestamp in range(1, 5)]
        revised_tail = _record(8)
        vectors = [(1, 0, 0, record) for record in records]
        vectors.append((1, 1, 1, revised_tail))
        vectors.extend((0, 0, 1, 0) for _ in range(4))

        readback, status = _run_revision_vectors(4, vectors)
        self.assertEqual(readback, records[:3] + [revised_tail])
        self.assertEqual(status[4], (4, 1, 1, 1))

    def test_revise_empty_queue_is_ignored(self):
        vectors = [
            (1, 1, 0, _record(1)),
            (1, 0, 0, _record(2)),
            (0, 0, 1, 0),
        ]
        readback, status = _run_revision_vectors(2, vectors)
        self.assertEqual(readback, [_record(2)])
        self.assertEqual(status[0], (0, 1, 0, 0))
