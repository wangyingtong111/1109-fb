#
# This file is part of LiteI2C.
#
# Copyright (c) 2026 Florent Kermarrec <florent@enjoy-digital.fr>
# SPDX-License-Identifier: BSD-2-Clause

import unittest

from migen import *

from litex.gen import *

from litei2c.cdc import LiteI2CAsyncFIFO

# Register-based async FIFO on two independent clock domains ----------------------------------------

_layout = [
    ("data",    8),
    ("control", 1),
]


class _DUT(LiteXModule):
    def __init__(self):
        self.cd_write = ClockDomain()
        self.cd_read  = ClockDomain()
        self.fifo = ClockDomainsRenamer({"write": "write", "read": "read"})(
            LiteI2CAsyncFIFO(_layout))


def _writer(sink, words, stalls=()):
    """Push ``words`` in the write domain, holding each payload until the handshake completes."""
    for index, (data, control) in enumerate(words):
        yield sink.data.eq(data)
        yield sink.control.eq(control)
        yield sink.valid.eq(1)
        yield
        while not (yield sink.ready):
            if index in stalls:
                # Backpressure: withdraw the request, keep the payload stable, then re-present it.
                yield sink.valid.eq(0)
                for _ in range(5):
                    yield
                yield sink.valid.eq(1)
            yield
        yield sink.valid.eq(0)


def _reader(source, count, ready_pattern=(), record=None):
    """Consume ``count`` words in the read domain and optionally record the accepted values."""
    received = 0
    cycle    = 0
    while received < count:
        ready = 1 if not ready_pattern else ready_pattern[cycle % len(ready_pattern)]
        yield source.ready.eq(ready)
        yield
        if ready and (yield source.valid):
            if record is not None:
                record.append(((yield source.data), (yield source.control)))
            received += 1
        cycle += 1
    yield source.ready.eq(0)


class TestRegisterAsyncFIFO(unittest.TestCase):
    def _run(self, dut, writer, reader, write_period, read_period):
        run_simulation(dut,
            generators = {
                "write": [writer],
                "read" : [reader],
            },
            clocks = {"write": write_period, "read": read_period},
        )

    def test_ordering_no_loss_or_duplicate(self):
        # Distinct data words, several clock ratios: every word delivered once, in order.
        words = [(i & 0xff, i & 1) for i in range(24)]
        for write_period, read_period in [(8, 8), (6, 10), (10, 6), (7, 13)]:
            dut    = _DUT()
            record = []
            self._run(dut,
                _writer(dut.fifo.sink, words),
                _reader(dut.fifo.source, len(words), record=record),
                write_period, read_period)
            self.assertEqual(record, words)

    def test_same_data_different_control(self):
        # Payload identical, control toggling: the control change must not be merged or lost.
        words = [(0x5a, 0), (0x5a, 1), (0x5a, 1), (0x5a, 0)]
        dut    = _DUT()
        record = []
        self._run(dut,
            _writer(dut.fifo.sink, words),
            _reader(dut.fifo.source, len(words), record=record),
            write_period=8, read_period=8)
        self.assertEqual(record, words)

    def test_backpressure_keeps_oldest_value(self):
        # Read domain stalls while the write side fills the FIFO, then drains: the word held back
        # by backpressure is still the committed value once room frees up (no overwrite/reorder).
        words = [(0x10 + i, 0) for i in range(8)]
        dut    = _DUT()
        record = []
        # Ready low most of the time so the writer hits full and must wait.
        self._run(dut,
            _writer(dut.fifo.sink, words),
            _reader(dut.fifo.source, len(words), ready_pattern=(0, 0, 0, 1), record=record),
            write_period=6, read_period=10)
        self.assertEqual(record, words)

    def test_write_domain_stall_then_resume(self):
        # The write (config) side pauses; on resume the first report is a fresh word, not a stale
        # re-issue of what was already accepted.
        words  = [(0x01 + i, 0) for i in range(6)]
        dut    = _DUT()
        record = []
        self._run(dut,
            _writer(dut.fifo.sink, words, stalls=(3,)),
            _reader(dut.fifo.source, len(words), record=record),
            write_period=10, read_period=6)
        self.assertEqual(record, words)

    def test_single_cycle_throughput(self):
        # Consumer keeps up (faster read domain): after the one-time startup pointer sync every
        # request is accepted in a single write cycle with no fixed per-transfer wait.
        count = 24
        dut   = _DUT()
        accepts = []  # Number of write cycles each request waited before its handshake.

        def burst():
            for i in range(count):
                yield dut.fifo.sink.data.eq(i)
                yield dut.fifo.sink.control.eq(i & 1)
                yield dut.fifo.sink.valid.eq(1)
                yield
                waited = 0
                while not (yield dut.fifo.sink.ready):
                    yield
                    waited += 1
                accepts.append(waited)
            yield dut.fifo.sink.valid.eq(0)

        record = []
        self._run(dut,
            burst(),
            _reader(dut.fifo.source, count, ready_pattern=(1,), record=record),
            write_period=12, read_period=6)  # Read much faster: the FIFO never fills.
        self.assertEqual(record, [(i & 0xff, i & 1) for i in range(count)])
        self.assertEqual(len(accepts), count)
        # Only the bounded startup synchronization can stall the very first request; afterwards,
        # with room always available, each ordinary access is accepted immediately (one beat/cycle).
        self.assertEqual(accepts[1:], [0] * (count - 1))

    def test_backpressure_waits_are_bounded(self):
        # Equal-rate, always-ready endpoints: any stall is the finite FIFO filling (backpressure),
        # never an unbounded or fixed diagnostic delay. Every word is still delivered exactly once.
        count = 24
        dut   = _DUT()
        accepts = []

        def burst():
            for i in range(count):
                yield dut.fifo.sink.data.eq(i)
                yield dut.fifo.sink.control.eq(i & 1)
                yield dut.fifo.sink.valid.eq(1)
                yield
                waited = 0
                while not (yield dut.fifo.sink.ready):
                    yield
                    waited += 1
                accepts.append(waited)
            yield dut.fifo.sink.valid.eq(0)

        record = []
        self._run(dut,
            burst(),
            _reader(dut.fifo.source, count, ready_pattern=(1,), record=record),
            write_period=8, read_period=8)
        self.assertEqual(record, [(i & 0xff, i & 1) for i in range(count)])
        # The depth-4 FIFO produces short, periodic waits rather than a fixed per-access penalty.
        self.assertTrue(all(w <= 2 for w in accepts))

    def test_handshake_latency_bounded(self):
        # A lone word crosses in at most three slow-domain clock periods once both sides are ready.
        write_period = 10
        read_period  = 14  # Read is the slower domain here.
        dut          = _DUT()
        timing       = {"write_cycle": None, "read_cycle": None}
        counters     = {"write": 0, "read": 0}

        def one_write():
            for _ in range(3):
                yield
                counters["write"] += 1
            yield dut.fifo.sink.data.eq(0x77)
            yield dut.fifo.sink.control.eq(1)
            yield dut.fifo.sink.valid.eq(1)
            yield
            counters["write"] += 1
            timing["write_cycle"] = counters["write"]  # Request presented this write cycle.
            while not (yield dut.fifo.sink.ready):
                yield
                counters["write"] += 1
            yield dut.fifo.sink.valid.eq(0)

        def one_read():
            yield dut.fifo.source.ready.eq(1)
            while not (yield dut.fifo.source.valid):
                yield
                counters["read"] += 1
            timing["read_cycle"] = counters["read"]  # First valid word seen this read cycle.
            timing["data"]       = yield dut.fifo.source.data
            timing["control"]    = yield dut.fifo.source.control
            yield dut.fifo.source.ready.eq(0)

        self._run(dut, one_write(), one_read(), write_period, read_period)
        self.assertEqual((timing["data"], timing["control"]), (0x77, 1))
        crossing = (timing["read_cycle"] * read_period -
                    timing["write_cycle"] * write_period)
        self.assertLessEqual(crossing, 3 * read_period)


if __name__ == "__main__":
    unittest.main()
