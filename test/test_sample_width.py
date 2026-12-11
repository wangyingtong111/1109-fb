#
# This file is part of LiteJESD204
#
# Copyright (c) 2026 Florent Kermarrec <florent@enjoy-digital.fr>
# SPDX-License-Identifier: BSD-2-Clause

import unittest

from migen import *

from litejesd204.common import (
    JESD204BPhysicalSettings,
    JESD204BSettings,
    JESD204BTransportSettings,
)
from litejesd204.transport import LiteJESD204BTransportRX, LiteJESD204BTransportTX
from litejesd204.sample_width import (
    SampleWidthSwitch,
    decode_sample,
    interpret_sample,
    sample_limits,
)

# sample_width: a fixed-width sampling entry with runtime-switchable converter
# sample widths (e.g. 12/16 bits, both occupying the full bus word). Each
# accepted sample carries its confirmed format (converter, width, boundary) so
# samples still waiting when the configuration switches are not re-interpreted
# with the other configuration's padding and sign range.

# Note (migen simulator semantics): assignments staged with "yield sig.eq()"
# are committed at the end of the current tick and reads return the state
# committed at the previous tick, so helpers insert a tick between driving and
# checking.


def push(dut, data, converter=0, boundary=0):
    yield dut.sink.data.eq(data)
    yield dut.sink.converter.eq(converter)
    yield dut.sink.boundary.eq(boundary)
    yield dut.sink.valid.eq(1)
    yield
    while not (yield dut.sink.ready):
        yield
    # Accepted on this tick's edge.
    yield dut.sink.valid.eq(0)
    yield


def pop(dut):
    yield dut.source.ready.eq(1)
    yield
    while not (yield dut.source.valid):
        yield
    sample = {
        "data":      (yield dut.source.data),
        "width":     (yield dut.source.width),
        "converter": (yield dut.source.converter),
        "boundary":  (yield dut.source.boundary),
    }
    # Consumed on this tick's edge.
    yield dut.source.ready.eq(0)
    yield
    return sample


class TestInterpretSample(unittest.TestCase):
    def test_unsigned(self):
        # Maximum codes read back as the full-scale value of their own format.
        self.assertEqual(interpret_sample(0x0fff, 12), 4095)
        self.assertEqual(interpret_sample(0xffff, 16), 65535)
        # Padding bits are not valid data.
        self.assertEqual(interpret_sample(0xffff, 12), 4095)
        self.assertEqual(interpret_sample(0x1ffff, 16), 65535)

    def test_signed_edges(self):
        # Signed edges interpreted per the confirmed format.
        self.assertEqual(interpret_sample(0x0fff, 12, signed=True), -1)
        self.assertEqual(interpret_sample(0x0800, 12, signed=True), -2048)
        self.assertEqual(interpret_sample(0x07ff, 12, signed=True), 2047)
        self.assertEqual(interpret_sample(0xffff, 16, signed=True), -1)
        self.assertEqual(interpret_sample(0x8000, 16, signed=True), -32768)
        self.assertEqual(interpret_sample(0x0fff, 16, signed=True), 4095)

    def test_limits_and_alias(self):
        self.assertEqual(sample_limits(12), (0, 4095))
        self.assertEqual(sample_limits(16), (0, 65535))
        self.assertEqual(sample_limits(12, signed=True), (-2048, 2047))
        self.assertEqual(sample_limits(16, signed=True), (-32768, 32767))
        self.assertIs(decode_sample, interpret_sample)
        self.assertEqual(decode_sample(0xffff, 12, signed=True), -1)


class TestSampleWidthSwitch(unittest.TestCase):
    def test_parameters(self):
        # Invalid configurations are rejected with a readable message.
        with self.assertRaises(AssertionError):
            SampleWidthSwitch(bus_width=16, widths=(0, 16))
        with self.assertRaises(AssertionError) as cm:
            SampleWidthSwitch(bus_width=16, widths=(12, 20))
        self.assertIn("bus width", str(cm.exception))
        with self.assertRaises(AssertionError):
            SampleWidthSwitch(bus_width=16, widths=(12, 12))
        with self.assertRaises(AssertionError):
            SampleWidthSwitch(bus_width=16, widths=(12, 16), depth=0)
        # Fixed (single width) configuration is supported.
        SampleWidthSwitch(bus_width=16, widths=(16,))
        SampleWidthSwitch(bus_width=16, widths=(12, 16), nconverters=4, depth=8)

    def test_max_codes(self):
        # 12-bit: max code 0xfff reads back 4095; 16-bit: 0xffff reads back 65535.
        dut = SampleWidthSwitch(bus_width=16, widths=(12, 16))

        def generator():
            # 12-bit configuration.
            yield from push(dut, 0x0fff)
            yield from push(dut, 0xffff) # high bits set: padding, not valid data
            sample = yield from pop(dut)
            self.assertEqual((sample["data"], sample["width"]), (4095, 12))
            sample = yield from pop(dut)
            self.assertEqual((sample["data"], sample["width"]), (4095, 12))
            # 16-bit configuration.
            yield dut.config.eq(1)
            yield
            self.assertEqual((yield dut.active_width), 16)
            yield from push(dut, 0xffff)
            yield from push(dut, 0x1234)
            sample = yield from pop(dut)
            self.assertEqual((sample["data"], sample["width"]), (65535, 16))
            sample = yield from pop(dut)
            self.assertEqual((sample["data"], sample["width"]), (0x1234, 16))

        run_simulation(dut, generator())

    def test_pending_samples_identifiable(self):
        # Samples accepted under the old configuration keep their format while
        # waiting; both configurations are independently identifiable.
        dut = SampleWidthSwitch(bus_width=16, widths=(12, 16), nconverters=2, depth=6)

        def generator():
            # Accept 3 samples under the 12-bit configuration (none taken).
            for i in range(3):
                yield from push(dut, 0x010 + i, converter=1, boundary=(i == 0))
            self.assertEqual((yield dut.pending), 3)
            # Switch to the 16-bit configuration and accept 2 more.
            yield dut.config.eq(1)
            yield
            yield from push(dut, 0x8001, converter=0)
            yield from push(dut, 0x8002, converter=1, boundary=1)
            self.assertEqual((yield dut.pending), 5)
            # Take them back: formats confirmed at acceptance.
            for expected in [
                (0x010, 12, 1, 1),
                (0x011, 12, 1, 0),
                (0x012, 12, 1, 0),
                (0x8001, 16, 0, 0),
                (0x8002, 16, 1, 1),
            ]:
                sample = yield from pop(dut)
                self.assertEqual(
                    (sample["data"], sample["width"], sample["converter"], sample["boundary"]),
                    expected)
            self.assertEqual((yield dut.pending), 0)

        run_simulation(dut, generator())

    def test_half_sample_switch(self):
        # A sample presented but not yet accepted when the configuration
        # switches keeps the format it was presented with.
        dut = SampleWidthSwitch(bus_width=16, widths=(12, 16), depth=2)
        popped = []

        def generator():
            # Fill the entry (depth 2, nothing taken).
            yield from push(dut, 0x0aa1)
            yield from push(dut, 0x0aa2)
            self.assertEqual((yield dut.sink.ready), 0)
            # Present a sample (not accepted: entry full).
            yield dut.sink.data.eq(0x0abc)
            yield dut.sink.valid.eq(1)
            yield
            yield
            self.assertEqual((yield dut.sink.ready), 0)
            self.assertEqual((yield dut.half_pending), 1)
            # Switch configuration while the sample is waiting.
            yield dut.config.eq(1)
            yield
            self.assertEqual((yield dut.active_width), 16)
            self.assertEqual((yield dut.switch_pending), 1)
            # Drain: the half-sample completes under its presented format.
            yield dut.source.ready.eq(1)
            while (yield dut.switch_pending):
                yield
            yield dut.sink.valid.eq(0)
            for _ in range(4):
                yield
            yield dut.source.ready.eq(0)
            self.assertEqual(popped, [(0x0aa1, 12), (0x0aa2, 12), (0x0abc, 12)])

        def collector():
            while len(popped) < 3:
                if (yield dut.source.valid) and (yield dut.source.ready):
                    popped.append(((yield dut.source.data), (yield dut.source.width)))
                yield

        run_simulation(dut, [generator(), collector()])

    def test_recovery(self):
        # A reset (recovery) drops a half-sample: nothing accepted or presented
        # before the recovery is emitted afterwards.
        dut = ResetInserter()(SampleWidthSwitch(bus_width=16, widths=(12, 16), depth=2))

        def generator():
            yield from push(dut, 0x0aa1)
            yield from push(dut, 0x0aa2)
            yield dut.sink.data.eq(0x0abc)
            yield dut.sink.valid.eq(1)
            yield
            yield
            yield dut.config.eq(1)
            yield
            self.assertEqual((yield dut.half_pending), 1)
            self.assertEqual((yield dut.switch_pending), 1)
            # Recovery.
            yield dut.reset.eq(1)
            yield
            yield
            yield dut.reset.eq(0)
            yield dut.sink.valid.eq(0)
            yield
            yield
            # Nothing stale: no waiting sample, no half-sample, empty output.
            self.assertEqual((yield dut.half_pending), 0)
            self.assertEqual((yield dut.switch_pending), 0)
            self.assertEqual((yield dut.pending), 0)
            self.assertEqual((yield dut.source.valid), 0)
            # The entry operates normally under the new configuration.
            yield from push(dut, 0xffff)
            sample = yield from pop(dut)
            self.assertEqual((sample["data"], sample["width"]), (65535, 16))

        run_simulation(dut, generator())

    def test_throughput(self):
        # No switch: one sample per clock in both configurations.
        for config, width in [(0, 12), (1, 16)]:
            with self.subTest(config=config):
                dut = SampleWidthSwitch(bus_width=16, widths=(12, 16), depth=4)
                popped = []

                def generator():
                    yield dut.config.eq(config)
                    yield dut.source.ready.eq(1)
                    yield
                    yield dut.sink.valid.eq(1)
                    for i in range(8):
                        yield dut.sink.data.eq(0x100 + i)
                        yield
                        self.assertEqual((yield dut.sink.ready), 1)
                    yield dut.sink.valid.eq(0)
                    for _ in range(6):
                        yield
                    self.assertEqual(len(popped), 8)
                    mask = (1 << width) - 1
                    self.assertEqual(popped,
                        [((0x100 + i) & mask, width) for i in range(8)])

                def collector():
                    while len(popped) < 8:
                        if (yield dut.source.valid) and (yield dut.source.ready):
                            popped.append(((yield dut.source.data), (yield dut.source.width)))
                        yield

                run_simulation(dut, [generator(), collector()])

    def test_switch_latency(self):
        # The first valid sample of a new configuration adds at most two
        # system clocks.
        dut = SampleWidthSwitch(bus_width=16, widths=(12, 16), depth=4)

        def generator():
            yield from push(dut, 0x0aaa)
            yield from pop(dut)
            # Switch and present the first sample of the new configuration.
            yield dut.config.eq(1)
            yield dut.sink.data.eq(0xbbbb)
            yield dut.sink.valid.eq(1)
            yield
            added = 0
            while not (yield dut.sink.ready):
                yield
                added += 1
            self.assertLessEqual(added, 2)
            yield dut.sink.valid.eq(0)
            yield
            sample = yield from pop(dut)
            self.assertEqual((sample["data"], sample["width"]), (0xbbbb, 16))

        run_simulation(dut, generator())

    def test_fixed_configuration(self):
        # A single-width (fixed) entry behaves as the fixed format.
        dut = SampleWidthSwitch(bus_width=16, widths=(16,))

        def generator():
            self.assertEqual((yield dut.active_width), 16)
            yield from push(dut, 0xffff)
            yield from push(dut, 0x1ffff) # bits above the bus/format are padding
            sample = yield from pop(dut)
            self.assertEqual((sample["data"], sample["width"]), (65535, 16))
            sample = yield from pop(dut)
            self.assertEqual((sample["data"], sample["width"]), (65535, 16))

        run_simulation(dut, generator())


class TestJESD204PaddingReadback(unittest.TestCase):
    def test_transport_max_codes(self):
        # Reproduce the fixed 16-bit JESD204 word observation used by the task:
        # a 12-bit converter returns 4095 with a 12-bit output field, while a
        # 16-bit converter returns 65535 with a 16-bit output field.
        observed = {}
        for width in (12, 16):
            settings = JESD204BSettings(
                JESD204BPhysicalSettings(l=2, m=2, n=width, np=16),
                JESD204BTransportSettings(f=2, s=1, k=16, cs=1),
                did=0x5a,
                bid=0x5,
            )
            dut = Module()
            dut.submodules.tx = LiteJESD204BTransportTX(settings, width)
            dut.submodules.rx = LiteJESD204BTransportRX(settings, width)
            dut.comb += [
                dut.rx.sink.lane0.eq(dut.tx.source.lane0),
                dut.rx.sink.lane1.eq(dut.tx.source.lane1),
            ]

            def stimulus(width=width):
                yield dut.tx.sink.converter0.eq((1 << width) - 1)
                yield dut.tx.sink.converter1.eq(0)
                yield
                observed[width] = (
                    (yield dut.tx.source.lane0),
                    (yield dut.rx.source.converter0),
                    len(dut.rx.source.converter0),
                )

            run_simulation(dut, stimulus())

        self.assertEqual(observed[12][1:], (4095, 12))
        self.assertEqual(observed[16][1:], (65535, 16))
        self.assertEqual(interpret_sample(observed[12][1], 12), sample_limits(12)[1])
        self.assertEqual(interpret_sample(observed[16][1], 16), sample_limits(16)[1])

    def test_compatibility_package_alias(self):
        import litejesd204b.sample_width as compatibility
        from litejesd204.core import SampleWidthSwitch as core_sample_width_switch
        from litejesd204.core import interpret_sample as core_interpret_sample

        self.assertIs(compatibility.SampleWidthSwitch, SampleWidthSwitch)
        self.assertIs(compatibility.interpret_sample, interpret_sample)
        self.assertIs(core_sample_width_switch, SampleWidthSwitch)
        self.assertIs(core_interpret_sample, interpret_sample)


if __name__ == "__main__":
    unittest.main()
