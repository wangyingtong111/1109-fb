#
# This file is part of LiteScope.
#
# Copyright (c) 2017-2026 Florent Kermarrec <florent@enjoy-digital.fr>
# SPDX-License-Identifier: BSD-2-Clause

import re
import unittest
import tempfile

from migen import *

from litex.soc.interconnect import csr_bus

from litescope import LiteScopeAnalyzer
from litescope.core import _Trigger
from litescope.software.dump.common import DumpData


def read_capture(analyzer):
    data = []
    while (yield from analyzer.storage.mem_level.read()) > 0:
        data.append((yield from analyzer.storage.mem_data.read()))
        yield
    return data


def read_capture_words(analyzer, length):
    data = []
    for i in range(length):
        data.append((yield from analyzer.storage.mem_data.read()))
        yield
    return data


class TestAnalyzer(unittest.TestCase):
    def test_analyzer(self):
        def generator(dut):
            dut.data = []
            # Configure Trigger (on a counter value comfortably after arming completes; the
            # term memory no longer accepts being armed with pending terms silently flushed,
            # so the trigger must actually be enabled and reachable).
            yield from dut.analyzer.trigger.mem_value.write(0x0400)
            yield from dut.analyzer.trigger.mem_mask.write(0xffff)
            yield from dut.analyzer.trigger.mem_write.write(1)

            # Configure Subsampler
            yield from dut.analyzer.subsampler.value.write(2)

            # Configure Storage
            yield from dut.analyzer.storage.length.write(256)
            yield from dut.analyzer.storage.offset.write(8)
            yield from dut.analyzer.storage.enable.write(1)
            yield from dut.analyzer.trigger.enable.write(1)
            yield
            for i in range(16):
                yield
            # Wait capture
            while not (yield from dut.analyzer.storage.done.read()):
                yield
            # Read captured datas
            dut.data = (yield from read_capture(dut.analyzer))

        class DUT(Module):
            def __init__(self):
                counter = Signal(32)
                self.sync += counter.eq(counter + 1)
                self.submodules.analyzer = LiteScopeAnalyzer(counter, 512)

        dut = DUT()
        generators = {"sys" : [generator(dut)]}
        clocks     = {"sys": 10, "scope": 10}
        run_simulation(dut, generators, clocks, vcd_name=None)
        # Trigger value 0x400 (comfortably after the storage FLUSH window at depth=512) with
        # offset=8 and subsampling=3: the capture holds the 8 pre-trigger samples followed by
        # the trigger sample (first sample kept from the match on, at index 8) and the
        # post-trigger samples. The subsampling phase follows the end of the FLUSH (the trigger
        # and the subsampler only see samples from then on), not the counter.
        self.assertEqual(dut.data, [dut.data[0] + 3*i for i in range(len(dut.data))])
        self.assertTrue(0x400 <= dut.data[8] < 0x400 + 3)

    def test_analyzer_trigger_position(self):
        # The trigger sample (the sample matching the last term) is at index Offset.
        def run(offset, length=32, value=200):
            def generator(dut):
                yield from dut.analyzer.trigger.mem_value.write(value)
                yield from dut.analyzer.trigger.mem_mask.write(0xff)
                yield from dut.analyzer.trigger.mem_write.write(1)
                yield from dut.analyzer.subsampler.value.write(0)
                yield from dut.analyzer.storage.length.write(length)
                yield from dut.analyzer.storage.offset.write(offset)
                yield from dut.analyzer.storage.enable.write(1)
                yield from dut.analyzer.trigger.enable.write(1)
                for i in range(16):
                    yield
                while not (yield from dut.analyzer.storage.done.read()):
                    yield
                dut.data = (yield from read_capture_words(dut.analyzer, length))

            class DUT(Module):
                def __init__(self):
                    counter = Signal(8)
                    self.sync += counter.eq(counter + 1)
                    self.submodules.analyzer = LiteScopeAnalyzer(counter, 64, csr_csv=None)

            dut = DUT()
            run_simulation(dut, {"sys" : [generator(dut)]}, {"sys": 10, "scope": 10})
            return dut.data

        for offset, length in [(0, 32), (1, 32), (2, 32), (3, 32), (8, 32), (31, 32), (63, 64)]:
            data = run(offset, length)
            self.assertEqual(data, [(200 - offset + i) & 0xff for i in range(length)],
                msg=f"offset={offset}")

    def test_analyzer_trigger_match_during_flush(self):
        # The trigger is armed right after the storage, before its FLUSH ends: a match during
        # FLUSH must not fire the trigger. The capture is taken around the next match instead
        # (the 8-bit counter wraps), with the matching sample at index Offset.
        def run(value, offset=8, length=32):
            def generator(dut):
                yield from dut.analyzer.trigger.mem_value.write(value)
                yield from dut.analyzer.trigger.mem_mask.write(0xff)
                yield from dut.analyzer.trigger.mem_write.write(1)
                yield from dut.analyzer.subsampler.value.write(0)
                yield from dut.analyzer.storage.length.write(length)
                yield from dut.analyzer.storage.offset.write(offset)
                yield from dut.analyzer.storage.enable.write(1)
                yield from dut.analyzer.trigger.enable.write(1)
                for i in range(16):
                    yield
                while not (yield from dut.analyzer.storage.done.read()):
                    yield
                dut.data = (yield from read_capture_words(dut.analyzer, length))

            class DUT(Module):
                def __init__(self):
                    counter = Signal(8)
                    self.sync += counter.eq(counter + 1)
                    self.submodules.analyzer = LiteScopeAnalyzer(counter, 64, csr_csv=None)

            dut = DUT()
            run_simulation(dut, {"sys" : [generator(dut)]}, {"sys": 10, "scope": 10})
            return dut.data

        # FLUSH lasts 64 cycles from the arming (counter about 8 to 72).
        for value in [30, 60]:
            data = run(value)
            self.assertEqual(data, [(value - 8 + i) & 0xff for i in range(32)], msg=f"value={value}")

    def test_analyzer_group_mux(self):
        def generator(dut):
            yield from dut.analyzer.mux.value.write(1)

            # Trigger on the second group and verify captured data comes from it.
            yield from dut.analyzer.trigger.mem_value.write(0xb0)
            yield from dut.analyzer.trigger.mem_mask.write(0xff)
            yield from dut.analyzer.trigger.mem_write.write(1)

            yield from dut.analyzer.subsampler.value.write(0)
            yield from dut.analyzer.storage.length.write(16)
            yield from dut.analyzer.storage.offset.write(0)
            yield from dut.analyzer.storage.enable.write(1)
            yield from dut.analyzer.trigger.enable.write(1)
            yield
            for i in range(16):
                yield

            while not (yield from dut.analyzer.storage.done.read()):
                yield
            dut.data = (yield from read_capture(dut.analyzer))

        class DUT(Module):
            def __init__(self):
                counter = Signal(8)
                other   = Signal(8, reset=0xa0)
                self.sync += [
                    counter.eq(counter + 1),
                    other.eq(other + 3),
                ]
                self.submodules.analyzer = LiteScopeAnalyzer({
                    0: counter,
                    1: other,
                }, 64, csr_csv=None)

        dut = DUT()
        generators = {"sys" : [generator(dut)]}
        clocks     = {"sys": 10, "scope": 10}
        run_simulation(dut, generators, clocks)
        # With offset=0 the trigger match is the first captured sample: 0xb0 at index 0
        # (the second group's signal, proving the mux selection), incrementing by 3.
        self.assertEqual(dut.data[0], 0xb0)
        self.assertEqual(dut.data, [(0xb0 + 3*i) & 0xff for i in range(len(dut.data))])

    def test_analyzer_group_mux_default(self):
        # A mux value that is not a group (raw register write) selects group 0: the capture
        # completes instead of stalling.
        def generator(dut):
            yield from dut.analyzer.mux.value.write(dut.mux_value)
            yield from dut.analyzer.trigger.mem_value.write(0)
            yield from dut.analyzer.trigger.mem_mask.write(0)
            yield from dut.analyzer.trigger.mem_write.write(1)
            yield from dut.analyzer.subsampler.value.write(0)
            yield from dut.analyzer.storage.length.write(16)
            yield from dut.analyzer.storage.offset.write(0)
            yield from dut.analyzer.storage.enable.write(1)
            yield from dut.analyzer.trigger.enable.write(1)
            for i in range(16):
                yield
            for i in range(1000):
                if (yield from dut.analyzer.storage.done.read()):
                    break
                yield
            else:
                return
            dut.data = (yield from read_capture_words(dut.analyzer, 16))

        class DUT(Module):
            def __init__(self, mux_value):
                self.mux_value = mux_value
                self.data      = None
                counter = Signal(8)
                other   = Signal(8, reset=0x80)
                self.sync += [
                    counter.eq(counter + 1),
                    other.eq(other - 1),
                ]
                self.submodules.analyzer = LiteScopeAnalyzer({
                    0: counter,
                    1: other,
                }, 32, csr_csv=None)

        for mux_value in [2, 3]:
            dut = DUT(mux_value)
            run_simulation(dut, {"sys" : [generator(dut)]}, {"sys": 10, "scope": 10})
            self.assertIsNotNone(dut.data, msg=f"mux_value={mux_value}")
            # Group 0 (incrementing counter).
            self.assertEqual(dut.data, [(dut.data[0] + i) & 0xff for i in range(16)])

    def test_analyzer_raw_msb_data_without_rle(self):
        def generator(dut):
            yield from dut.analyzer.trigger.mem_value.write(0)
            yield from dut.analyzer.trigger.mem_mask.write(0)
            yield from dut.analyzer.trigger.mem_write.write(1)

            yield from dut.analyzer.subsampler.value.write(0)
            yield from dut.analyzer.storage.length.write(8)
            yield from dut.analyzer.storage.offset.write(0)
            yield from dut.analyzer.storage.enable.write(1)
            yield from dut.analyzer.trigger.enable.write(1)
            yield

            seen_busy = False
            for i in range(128):
                done = (yield from dut.analyzer.storage.done.read())
                if not done:
                    seen_busy = True
                elif seen_busy:
                    break
                yield
            else:
                raise TimeoutError("Raw capture did not complete")

            dut.data = (yield from read_capture_words(dut.analyzer, 8))

        class DUT(Module):
            def __init__(self):
                counter = Signal(8, reset=0x80)
                self.sync += counter.eq(counter + 1)
                self.submodules.analyzer = LiteScopeAnalyzer(counter, 16, csr_csv=None)

        dut = DUT()
        generators = {"sys" : [generator(dut)]}
        clocks     = {"sys": 10, "scope": 10}
        run_simulation(dut, generators, clocks)
        self.assertEqual(dut.analyzer.data_width, 8)
        self.assertEqual(dut.analyzer.storage_width, 8)
        self.assertFalse(hasattr(dut.analyzer, "rle"))
        self.assertTrue(all(sample & 0x80 for sample in dut.data))
        self.assertEqual(dut.data, list(range(dut.data[0], dut.data[0] + len(dut.data))))

    def test_analyzer_rle_constant_signal(self):
        def generator(dut):
            yield from dut.analyzer.trigger.mem_value.write(0)
            yield from dut.analyzer.trigger.mem_mask.write(0)
            yield from dut.analyzer.trigger.mem_write.write(1)

            yield from dut.analyzer.rle.enable.write(1)
            yield from dut.analyzer.subsampler.value.write(0)
            yield from dut.analyzer.storage.length.write(4)
            yield from dut.analyzer.storage.offset.write(0)
            yield from dut.analyzer.storage.enable.write(1)
            yield from dut.analyzer.trigger.enable.write(1)
            yield

            seen_busy = False
            for i in range(128):
                done = (yield from dut.analyzer.storage.done.read())
                if not done:
                    seen_busy = True
                elif seen_busy:
                    break
                yield
            else:
                raise TimeoutError("RLE capture did not complete")

            dut.data = (yield from read_capture_words(dut.analyzer, 4))

        class DUT(Module):
            def __init__(self):
                value = Signal(4, reset=5)
                self.submodules.analyzer = LiteScopeAnalyzer(value, 16,
                    with_rle   = True,
                    rle_length = 4,
                    csr_csv    = None)

        dut = DUT()
        generators = {"sys" : [generator(dut)]}
        clocks     = {"sys": 10, "scope": 10}
        run_simulation(dut, generators, clocks)
        self.assertEqual(dut.analyzer.data_width, 4)
        self.assertEqual(dut.analyzer.storage_width, 5)
        self.assertEqual(dut.data, [5, 5, 0x10 | 3, 0x10 | 1])

        encoded = DumpData(dut.analyzer.storage_width)
        encoded.extend(dut.data)
        decoded = encoded.decode_rle(data_width=dut.analyzer.data_width)
        self.assertEqual(list(decoded), [5]*6)

    def test_analyzer_rle_changing_runs(self):
        def generator(dut):
            yield from dut.analyzer.trigger.mem_value.write(0)
            yield from dut.analyzer.trigger.mem_mask.write(0)
            yield from dut.analyzer.trigger.mem_write.write(1)

            yield from dut.analyzer.rle.enable.write(1)
            yield from dut.analyzer.subsampler.value.write(0)
            yield from dut.analyzer.storage.length.write(12)
            yield from dut.analyzer.storage.offset.write(0)
            yield from dut.analyzer.storage.enable.write(1)
            yield from dut.analyzer.trigger.enable.write(1)
            yield

            seen_busy = False
            for i in range(256):
                done = (yield from dut.analyzer.storage.done.read())
                if not done:
                    seen_busy = True
                elif seen_busy:
                    break
                yield
            else:
                raise TimeoutError("RLE mixed-run capture did not complete")

            dut.data = (yield from read_capture_words(dut.analyzer, 12))

        class DUT(Module):
            def __init__(self):
                counter = Signal(8)
                value   = Signal(4)
                self.sync += counter.eq(counter + 1)
                self.comb += value.eq(counter[2:6])
                self.submodules.analyzer = LiteScopeAnalyzer(value, 64,
                    with_rle   = True,
                    rle_length = 8,
                    csr_csv    = None)

        dut = DUT()
        generators = {"sys" : [generator(dut)]}
        clocks     = {"sys": 10, "scope": 10}
        run_simulation(dut, generators, clocks)

        encoded = DumpData(dut.analyzer.storage_width)
        encoded.extend(dut.data)
        decoded = encoded.decode_rle(data_width=dut.analyzer.data_width)
        decoded_samples = list(decoded)

        self.assertTrue(any(word & 0x10 for word in encoded))
        self.assertGreater(len(decoded_samples), len(encoded))
        self.assertGreater(len(set(decoded_samples)), 3)
        self.assertTrue(all(b in (a, a + 1) for a, b in zip(decoded_samples, decoded_samples[1:])))

    def test_analyzer_rle_preserves_run_lengths(self):
        # The probe stream never stalls: the encoder must not drop samples when a run ends
        # (run word then raw value) nor when a full run word is emitted.
        def run(shift, rle_length, length=32):
            def generator(dut):
                yield from dut.analyzer.trigger.mem_value.write(0)
                yield from dut.analyzer.trigger.mem_mask.write(0)
                yield from dut.analyzer.trigger.mem_write.write(1)
                yield from dut.analyzer.rle.enable.write(1)
                yield from dut.analyzer.subsampler.value.write(0)
                yield from dut.analyzer.storage.length.write(length)
                yield from dut.analyzer.storage.offset.write(0)
                yield from dut.analyzer.storage.enable.write(1)
                yield from dut.analyzer.trigger.enable.write(1)
                while (yield from dut.analyzer.storage.done.read()):
                    yield
                while not (yield from dut.analyzer.storage.done.read()):
                    yield
                dut.data = (yield from read_capture_words(dut.analyzer, length))

            class DUT(Module):
                def __init__(self):
                    counter = Signal(12)
                    value   = Signal(4)
                    self.sync += counter.eq(counter + 1)
                    self.comb += value.eq(counter[shift:shift+4])
                    self.submodules.analyzer = LiteScopeAnalyzer(value, 64,
                        with_rle   = True,
                        rle_length = rle_length,
                        csr_csv    = None)

            dut = DUT()
            run_simulation(dut, {"sys" : [generator(dut)]}, {"sys": 10, "scope": 10})
            encoded = DumpData(dut.analyzer.storage_width)
            encoded.extend(dut.data)
            decoded = list(encoded.decode_rle(data_width=dut.analyzer.data_width))
            runs = []
            for sample in decoded:
                if runs and runs[-1][0] == sample:
                    runs[-1][1] += 1
                else:
                    runs.append([sample, 1])
            return runs

        # Runs of 4 (rle_length 8) and runs of 8 split in full run words (rle_length 4): the
        # first/last runs are cut by the capture window, the others keep their length.
        for shift, rle_length in [(2, 8), (3, 4)]:
            runs = run(shift, rle_length)
            self.assertGreater(len(runs), 3)
            self.assertEqual([n for v, n in runs[1:-1]], [2**shift]*(len(runs) - 2),
                msg=f"runs of {2**shift} with rle_length {rle_length}: {runs}")

    def test_analyzer_rle_subsampling_and_single_samples(self):
        # RLE with subsampling must complete (the RLE must not wait on a subsampler that only
        # advances when the RLE accepts) and a single-sample value right after a run must be kept.
        def run(pattern, subsampling, rle_length=8, length=64, timeout=20000):
            def generator(dut):
                dut.done = False
                yield from dut.analyzer.trigger.mem_value.write(0)
                yield from dut.analyzer.trigger.mem_mask.write(0)
                yield from dut.analyzer.trigger.mem_write.write(1)
                yield from dut.analyzer.rle.enable.write(1)
                yield from dut.analyzer.subsampler.value.write(subsampling - 1)
                yield from dut.analyzer.storage.length.write(length)
                yield from dut.analyzer.storage.offset.write(0)
                yield from dut.analyzer.storage.enable.write(1)
                yield from dut.analyzer.trigger.enable.write(1)
                for i in range(16):
                    yield
                for i in range(timeout):
                    if (yield from dut.analyzer.storage.done.read()):
                        dut.done = True
                        break
                    yield
                if dut.done:
                    dut.data = (yield from read_capture_words(dut.analyzer, length))

            class DUT(Module):
                def __init__(self):
                    index = Signal(max=len(pattern))
                    probe = Signal(4)
                    self.sync += If(index == len(pattern) - 1,
                        index.eq(0)
                    ).Else(
                        index.eq(index + 1)
                    )
                    self.comb += Case(index, {i: probe.eq(v) for i, v in enumerate(pattern)})
                    self.submodules.analyzer = LiteScopeAnalyzer(probe, length,
                        with_rle   = True,
                        rle_length = rle_length,
                        csr_csv    = None)

            dut = DUT()
            run_simulation(dut, {"sys" : [generator(dut)]}, {"sys": 10, "scope": 10})
            self.assertTrue(dut.done, msg=f"capture not done (subsampling {subsampling})")
            encoded = DumpData(dut.analyzer.storage_width)
            encoded.extend(dut.data)
            decoded = list(encoded.decode_rle(data_width=dut.analyzer.data_width))
            runs = []
            for sample in decoded:
                if runs and runs[-1][0] == sample:
                    runs[-1][1] += 1
                else:
                    runs.append([sample, 1])
            return runs

        # Runs of 12 cycles subsampled by 3: runs of 4 samples (first/last cut by the window).
        runs = run([0]*12 + [1]*12 + [2]*12 + [3]*12, subsampling=3)
        self.assertGreater(len(runs), 3)
        self.assertEqual([n for v, n in runs[1:-1]], [4]*(len(runs) - 2), msg=f"{runs}")
        self.assertTrue(all(b == (a + 1) % 4 for (a, _), (b, _) in zip(runs, runs[1:])), msg=f"{runs}")

        # A run then single-sample values: every value is kept, in order.
        runs = run([0, 0, 0, 0, 1, 2, 3], subsampling=1)
        self.assertGreater(len(runs), 8)
        self.assertTrue(all(b == (a + 1) % 4 for (a, _), (b, _) in zip(runs, runs[1:])), msg=f"{runs}")
        self.assertEqual([n for v, n in runs[1:-1]], [{0: 4}.get(v, 1) for v, n in runs[1:-1]],
            msg=f"{runs}")

    def test_analyzer_rle_disabled_keeps_raw_capture(self):
        def generator(dut):
            yield from dut.analyzer.trigger.mem_value.write(0)
            yield from dut.analyzer.trigger.mem_mask.write(0)
            yield from dut.analyzer.trigger.mem_write.write(1)

            yield from dut.analyzer.subsampler.value.write(0)
            yield from dut.analyzer.storage.length.write(8)
            yield from dut.analyzer.storage.offset.write(0)
            yield from dut.analyzer.storage.enable.write(1)
            yield from dut.analyzer.trigger.enable.write(1)
            yield

            seen_busy = False
            for i in range(128):
                done = (yield from dut.analyzer.storage.done.read())
                if not done:
                    seen_busy = True
                elif seen_busy:
                    break
                yield
            else:
                raise TimeoutError("RLE-disabled capture did not complete")

            dut.data = (yield from read_capture_words(dut.analyzer, 8))

        class DUT(Module):
            def __init__(self):
                counter = Signal(8)
                self.sync += counter.eq(counter + 1)
                self.submodules.analyzer = LiteScopeAnalyzer(counter, 16,
                    with_rle   = True,
                    rle_length = 8,
                    csr_csv    = None)

        dut = DUT()
        generators = {"sys" : [generator(dut)]}
        clocks     = {"sys": 10, "scope": 10}
        run_simulation(dut, generators, clocks)
        self.assertEqual(dut.analyzer.data_width, 8)
        self.assertEqual(dut.analyzer.storage_width, 9)
        self.assertEqual(dut.data, list(range(dut.data[0], dut.data[0] + len(dut.data))))

    def test_analyzer_done_drops_on_arming(self):
        # Done reads 0 from the arming on (also with a slower scope clock and Enable cleared
        # for a single write, as run() does), so that a wait for Done does not return before
        # the capture has started.
        def generator(dut):
            dut.done_reads = []
            dut.captures   = []
            for capture in range(2):
                yield from dut.analyzer.trigger.mem_value.write(0)
                yield from dut.analyzer.trigger.mem_mask.write(0)
                yield from dut.analyzer.trigger.mem_write.write(1)
                yield from dut.analyzer.subsampler.value.write(0)
                yield from dut.analyzer.storage.length.write(8)
                yield from dut.analyzer.storage.offset.write(0)
                yield from dut.analyzer.storage.enable.write(0)
                yield from dut.analyzer.storage.enable.write(1)
                yield from dut.analyzer.trigger.enable.write(1)
                reads = []
                for i in range(1000):
                    done = (yield from dut.analyzer.storage.done.read())
                    reads.append(done)
                    if done:
                        break
                dut.done_reads.append(reads)
                data = []
                for i in range(8):
                    for j in range(16): # Let the read path (CDC) refill with a slow scope clock.
                        yield
                    data.append((yield from dut.analyzer.storage.mem_data.read()))
                dut.captures.append(data)
                yield from dut.analyzer.trigger.enable.write(0)
                for i in range(64):
                    yield

        class DUT(Module):
            def __init__(self):
                counter = Signal(8)
                self.sync.scope += counter.eq(counter + 1)
                self.submodules.analyzer = LiteScopeAnalyzer(counter, 16, csr_csv=None)

        for scope_period in [10, 40]:
            dut = DUT()
            run_simulation(dut, {"sys": [generator(dut)]}, {"sys": 10, "scope": scope_period})
            for reads, data in zip(dut.done_reads, dut.captures):
                msg = f"scope_period={scope_period}"
                self.assertEqual(reads[0], 0, msg=msg)
                self.assertEqual(reads[-1], 1, msg=msg)
                self.assertEqual(data, [(data[0] + i) & 0xff for i in range(8)], msg=msg)

    def test_format_groups_splits_records_and_deduplicates(self):
        signal = Signal(1)
        record = Record([("field0", 3), ("field1", 5)])

        analyzer = LiteScopeAnalyzer([signal, signal, record], 16, csr_csv=None)

        self.assertEqual(analyzer.groups[0], [signal, record.field0, record.field1])
        self.assertEqual(analyzer.data_width, 9)

    def test_format_groups_accepts_expressions(self):
        # Slices, Cat and other Migen expressions are not hashable: they are driven into named
        # Signals so duplicate removal and the CSV export still work.
        counter = Signal(32)
        flag    = Signal()
        analyzer = LiteScopeAnalyzer([counter[:16], counter[31], Cat(flag, counter[16:20]), flag, flag],
            depth=16, csr_csv=None)

        signals = analyzer.groups[0]
        self.assertTrue(all(isinstance(s, Signal) for s in signals))
        self.assertEqual([len(s) for s in signals], [16, 1, 5, 1])
        self.assertIs(signals[3], flag)
        self.assertEqual(analyzer.data_width, 23)

        from migen.fhdl.verilog import convert
        ns = convert(analyzer, ios=set()).ns
        with tempfile.NamedTemporaryFile() as f:
            analyzer.export_csv(ns, f.name)
            with open(f.name) as csv_file:
                lines = [l for l in csv_file.read().splitlines() if l.startswith("signal,")]
        self.assertEqual([l.split(",")[3] for l in lines], ["16", "1", "5", "1"])
        self.assertTrue(lines[0].split(",")[2].endswith("counter_15_0"))
        self.assertTrue(lines[1].split(",")[2].endswith("counter_31"))

    def test_analyzer_captures_slice(self):
        def generator(dut):
            yield from dut.analyzer.trigger.mem_value.write(0x40)
            yield from dut.analyzer.trigger.mem_mask.write(0xff)
            yield from dut.analyzer.trigger.mem_write.write(1)
            yield from dut.analyzer.subsampler.value.write(0)
            yield from dut.analyzer.storage.length.write(16)
            yield from dut.analyzer.storage.offset.write(4)
            yield from dut.analyzer.storage.enable.write(1)
            yield from dut.analyzer.trigger.enable.write(1)
            yield
            seen_busy = False
            for i in range(1024):
                done = (yield from dut.analyzer.storage.done.read())
                if not done:
                    seen_busy = True
                elif seen_busy:
                    break
                yield
            else:
                raise TimeoutError("Capture did not complete")
            dut.data = (yield from read_capture_words(dut.analyzer, 16))

        class DUT(Module):
            def __init__(self):
                counter = Signal(32, reset=0x1200)
                self.sync += counter.eq(counter + 1)
                self.submodules.analyzer = LiteScopeAnalyzer(counter[:8], 32, csr_csv=None)

        dut = DUT()
        run_simulation(dut, {"sys": [generator(dut)]}, {"sys": 10, "scope": 10})
        self.assertEqual(dut.analyzer.data_width, 8)
        # Contiguous low byte of the counter around the trigger value.
        self.assertEqual(dut.data, [(dut.data[0] + i) & 0xff for i in range(16)])
        self.assertIn(0x40, dut.data[:8])

    def test_export_csv(self):
        signal_a = Signal(3)
        signal_b = Signal(5)
        analyzer = LiteScopeAnalyzer({
            0: signal_a,
            1: signal_b,
        }, depth=32, samplerate=125e6, subsampler_width=20, csr_csv=None)

        class VNS:
            def get_name(self, signal):
                return {
                    signal_a: "signal_a",
                    signal_b: "signal_b",
                }[signal]

        with tempfile.NamedTemporaryFile() as f:
            analyzer.export_csv(VNS(), f.name)
            with open(f.name) as csv_file:
                lines = csv_file.read().splitlines()

        self.assertEqual(lines, [
            "config,None,data_width,5",
            "config,None,storage_width,5",
            "config,None,depth,32",
            "config,None,samplerate,125000000",
            "config,None,subsampler_width,20",
            "config,None,with_rle,0",
            "config,None,rle_length,256",
            "signal,0,signal_a,3",
            "signal,1,signal_b,5",
        ])

    def test_export_csv_with_fsm_enum(self):
        fsm = FSM(reset_state="IDLE")
        fsm.act("IDLE", NextState("RUN"))
        fsm.act("RUN",  NextState("DONE"))
        fsm.act("DONE", NextState("IDLE"))

        analyzer = LiteScopeAnalyzer(fsm, depth=32, csr_csv=None)
        state    = analyzer.groups[0][0]

        class VNS:
            def get_name(self, signal):
                return {
                    state: "fsm_state",
                }[signal]

        with tempfile.NamedTemporaryFile() as f:
            analyzer.export_csv(VNS(), f.name)
            with open(f.name) as csv_file:
                lines = csv_file.read().splitlines()

        self.assertIn("signal,0,fsm_state,2", lines)
        self.assertIn("enum,0,fsm_state,0,IDLE", lines)
        self.assertIn("enum,0,fsm_state,1,RUN",  lines)
        self.assertIn("enum,0,fsm_state,2,DONE", lines)


# Wide trigger through the real multi-word CSR bus path ---------------------------------------------
#
# At data_width > 32 the trigger Mask/Value CSRs are compound (multiple bus words). The tests
# above poke CSRStorage.write() which sets the whole storage atomically, so the word-by-word bus
# path (what csr_builder/RemoteClient perform on hardware) was never exercised, and neither was
# a comparator wider than 32 bits. These tests drive the analyzer exclusively through a
# csr_bus.CSRBank, mirroring the host access pattern (MSB word first, ascending addresses,
# separate arm strobe).

# The trigger sample's position within the capture (offset=8, subsampling=1) is locked below:
# it must stay stable across trigger-pipeline changes (only absolute capture time may shift).


class _WideDUT(Module):
    def __init__(self, data_width=128, depth=64):
        self.counter = counter = Signal(32)
        self.sync += counter.eq(counter + 1)
        probe = Signal(data_width)
        self.comb += probe.eq(Cat(counter, ~counter, (counter + 0x12345678)[:32], (counter ^ 0x55AA55AA)[:32]))
        self.submodules.analyzer = LiteScopeAnalyzer(probe, depth, csr_csv=None)
        self.bus = csr_bus.Interface(data_width=32, address_width=14)
        self.submodules.bank = csr_bus.CSRBank(self.analyzer.get_csrs(), address=0, bus=self.bus)


def _wide_pattern(c):
    mask32 = 0xffffffff
    return (( c            & mask32)      |
            ((~c           & mask32) << 32) |
            (((c + 0x12345678) & mask32) << 64) |
            (((c ^ 0x55AA55AA) & mask32) << 96))


def _csr_addrs(dut, name):
    # Bus word addresses of a (possibly compound) CSR; ascending = MSB word first with the
    # default "big" ordering, matching litex's csr_builder host-side decomposition.
    return [i for i, c in enumerate(dut.bank.simple_csrs)
            if re.fullmatch(re.escape(name) + r"\d*", c.name)]


def _bus_csr_write(dut, name, value):
    addrs = _csr_addrs(dut, name)
    n     = len(addrs)
    for j, adr in enumerate(addrs):
        yield from dut.bus.write(adr, (value >> (32*(n - 1 - j))) & 0xffffffff)


def _bus_word_read(dut, adr):
    # csr_bus.Interface.read samples dat_r one cycle too early for the bank's registered
    # read path; add the settle cycle here.
    yield dut.bus.adr.eq(adr)
    yield dut.bus.re.eq(1)
    yield
    yield dut.bus.re.eq(0)
    yield
    return (yield dut.bus.dat_r)


def _bus_csr_read(dut, name):
    addrs = _csr_addrs(dut, name)
    value = 0
    for adr in addrs:
        value = (value << 32) | (yield from _bus_word_read(dut, adr))
    return value


def _bus_read_samples(dut, count, subwords):
    samples = []
    for _ in range(count):
        value = 0
        for j in range(subwords):
            sub = (yield from _bus_csr_read(dut, "storage_mem_data"))
            value |= sub << (32*j)
        samples.append(value)
    return samples


class TestAnalyzerWideTrigger(unittest.TestCase):
    # Trigger sample position within the capture for offset=8: the matching sample lands at
    # index 8 (Offset pre-trigger samples before it).
    EXPECTED_TRIGGER_INDEX = 8

    def _capture(self, dut, trigger_value, offset=8, length=32, timeout=4096):
        full_mask = 2**128 - 1
        yield from _bus_csr_write(dut, "subsampler_value", 0)
        yield from _bus_csr_write(dut, "storage_offset", offset)
        yield from _bus_csr_write(dut, "storage_length", length)
        yield from _bus_csr_write(dut, "storage_enable", 0)
        yield from _bus_csr_write(dut, "storage_enable", 1)
        yield from _bus_csr_write(dut, "trigger_enable", 0)
        yield from _bus_csr_write(dut, "trigger_mem_mask",  full_mask)
        yield from _bus_csr_write(dut, "trigger_mem_value", trigger_value)
        yield from _bus_csr_write(dut, "trigger_mem_write", 1)
        yield from _bus_csr_write(dut, "trigger_enable", 1)
        # done stays asserted (IDLE) until the enable edge crosses into the scope domain:
        # wait for the capture to start before waiting for it to complete.
        for _ in range(timeout):
            if not (yield from _bus_csr_read(dut, "storage_done")):
                break
            yield
        else:
            self.fail("capture did not start")
        for _ in range(timeout):
            if (yield from _bus_csr_read(dut, "storage_done")):
                break
            yield
        else:
            self.fail("capture did not complete")
        # After completion the storage FIFO starts migrating samples into the CDC/read
        # pipeline, so mem_level only reflects what still sits in the FIFO; the read path
        # delivers the full capture.
        level = yield from _bus_csr_read(dut, "storage_mem_level")
        self.assertGreater(level, 0)
        return (yield from _bus_read_samples(dut, length, 4))

    def test_wide_trigger_via_csr_bus(self):
        dut = _WideDUT()
        results = {}

        def generator():
            yield
            targets = []
            for run in range(2):
                # Re-arm on each iteration: terms are consumed per capture and must be
                # re-loaded (what the driver's run() does).
                target = (yield dut.counter) + 500
                targets.append(target)
                results[run] = (yield from self._capture(dut, _wide_pattern(target)))
            results["targets"] = targets

        run_simulation(dut, {"sys": [generator()]}, {"sys": 10, "scope": 10}, vcd_name=None)

        for run in range(2):
            samples = results[run]
            base    = samples[0] & 0xffffffff
            self.assertEqual(samples, [_wide_pattern(base + i) for i in range(len(samples))],
                msg=f"capture {run} is not a consecutive wide pattern")
            # The trigger sample sits at the locked position within the capture.
            self.assertEqual(samples[self.EXPECTED_TRIGGER_INDEX],
                             _wide_pattern(results["targets"][run]))


# Paired observations -----------------------------------------------------------------------------
#
# A pair is a start condition followed by an end condition; the unit reports the two samples and
# their interval instead of a single "matched" state. The samples drive a bare _Trigger (its sink,
# normally fed by the storage) while the configuration goes through the CSRs, as a host would do.


def _pair_capture(pattern, start=0xa1, end=0xb2, max_interval=4, scope_period=10, sys_period=10,
                  reconfigure_at=None, reconfigure_window=None):
    """Run `pattern` through a _Trigger, one sample per scope cycle, starting once the host-side
    configuration has crossed to the scope domain.

    Returns {"status": host-side snapshot after the run, "sampled": per-sample scope-side view}.
    With `reconfigure_at`, the conditions are rewritten on that sample (same start/end, window
    `reconfigure_window`), as a host changing its mind while a start waits for its end.
    """
    dut = Module()
    valid  = Signal()
    sample = Signal(8)
    index  = Signal(16)
    trigger = _Trigger(8, depth=4, pair_interval_width=16, pair_version_width=8, pair_depth=4)
    dut.submodules.trigger = trigger
    pair = trigger.pair
    # The pair observer has its own sample input (the analyzer wires it to the free-running probe
    # stream): drive it directly, with the trigger's own sink fed too.
    dut.comb += [
        trigger.sink.valid.eq(valid),
        trigger.sink.data.eq(sample),
        trigger.sample.eq(sample),
        trigger.sample_valid.eq(valid),
    ]
    result = {"status": None, "sampled": []}

    def configure_pair(window):
        yield from pair.enable.write(1)
        yield from pair.first_mask.write(0xff)
        yield from pair.first_value.write(start)
        yield from pair.second_mask.write(0xff)
        yield from pair.second_value.write(end)
        yield from pair.max_interval.write(window)

    def sys_side():
        yield from configure_pair(max_interval)
        yield from trigger.enable.write(1)
        if reconfigure_at is not None:
            while (yield index) < reconfigure_at:
                yield
            yield from configure_pair(reconfigure_window)
        # Let the whole pattern go through and the status cross back.
        for _ in range(len(pattern) + 64):
            yield
        result["status"] = {
            "waiting"   : (yield from pair.waiting.read()),
            "complete"  : (yield from pair.complete.read()),
            "timeout"   : (yield from pair.timeout.read()),
            "cancelled" : (yield from pair.cancelled.read()),
            "start"     : (yield from pair.start.read()),
            "end"       : (yield from pair.end.read()),
            "interval"  : (yield from pair.interval.read()),
            "version"   : (yield from pair.version.read()),
            "config"    : (yield from pair.config.read()),
            "count"     : (yield from pair.count.read()),
            "timeouts"  : (yield from pair.timeouts.read()),
            "cancels"   : (yield from pair.cancels.read()),
            "lost"      : (yield from pair.lost.read()),
        }
        yield from trigger.enable.write(0)

    def scope_side():
        # Wait until the configuration reached this domain (the MultiRegs of the unit), so the
        # pattern is not consumed before the settings are in effect.
        while not (yield pair.armed):
            yield
        for _ in range(8):
            yield
        yield valid.eq(1)
        for i, value in enumerate(pattern):
            yield sample.eq(value)
            yield index.eq(i)
            yield
            result["sampled"].append(dict(
                index     = i,
                waiting   = (yield pair.waiting.status),
                complete  = (yield pair.complete.status),
                timeout   = (yield pair.timeout.status),
                cancelled = (yield pair.cancelled.status),
                start     = (yield pair.start.status),
                end       = (yield pair.end.status),
                interval  = (yield pair.interval.status),
                count     = (yield pair.count.status),
            ))
        yield valid.eq(0)
        yield sample.eq(0)
        for _ in range(16):
            yield

    run_simulation(dut, {"sys": sys_side(), "scope": scope_side()},
        {"sys": sys_period, "scope": scope_period})
    return result


class _Pat:
    """A pattern of background samples with a start marker and end markers at given samples."""

    def __init__(self, length, start, ends):
        self.length = length
        self.start  = start
        self.ends   = ends

    def build(self, start_value=0xa1, end_value=0xb2):
        pattern = [0] * self.length
        if self.start is not None:
            pattern[self.start] = start_value
        for end in self.ends:
            pattern[end] = end_value
        return pattern


class TestAnalyzerPair(unittest.TestCase):
    def test_interval_reported_for_every_distance(self):
        # The same start (sample 29) followed by an end 2 or 27 samples later: the interval is
        # reported, so the two cases are no longer the same "matched" state.
        for end, interval in [(31, 2), (56, 27)]:
            pattern = _Pat(end + 4, start=29, ends=[end]).build()
            status  = _pair_capture(pattern, max_interval=64)["status"]
            self.assertEqual(status["complete"], 1, msg=f"end={end}")
            self.assertEqual(status["timeout"],  0, msg=f"end={end}")
            self.assertEqual(status["interval"], interval, msg=f"end={end}")
            self.assertEqual(status["end"] - status["start"], interval, msg=f"end={end}")
            self.assertEqual(status["start"] % 64, 29 % 64, msg=f"end={end} {status}")
            self.assertEqual(status["end"]   % 64, end  % 64, msg=f"end={end} {status}")

    def test_window_boundary_is_legal_and_beyond_is_timeout(self):
        # max_interval N accepts an end exactly N samples after the start; N+1 samples later is a
        # timeout, with no completion (and the two outcomes are separately readable).
        status = _pair_capture(_Pat(20, start=4, ends=[8]).build(), max_interval=4)["status"]
        self.assertEqual(status["complete"], 1, msg=f"{status}")
        self.assertEqual(status["interval"], 4)
        status = _pair_capture(_Pat(20, start=4, ends=[9]).build(), max_interval=4)["status"]
        self.assertEqual(status["complete"], 0, msg=f"{status}")
        self.assertEqual(status["timeout"],  1, msg=f"{status}")
        self.assertEqual(status["timeouts"], 1, msg=f"{status}")

    def test_no_end_inside_the_window_times_out(self):
        status = _pair_capture(_Pat(40, start=4, ends=[]).build(), max_interval=8)["status"]
        self.assertEqual(status["complete"], 0, msg=f"{status}")
        self.assertEqual(status["timeout"],  1, msg=f"{status}")
        self.assertEqual(status["waiting"],  0, msg=f"{status}")
        self.assertEqual(status["timeouts"], 1, msg=f"{status}")

    def test_end_without_start_does_not_complete(self):
        status = _pair_capture(_Pat(16, start=None, ends=[5]).build(), max_interval=8)["status"]
        self.assertEqual(status["complete"], 0, msg=f"{status}")
        self.assertEqual(status["timeout"],  0, msg=f"{status}")
        self.assertEqual(status["count"],    0, msg=f"{status}")

    def test_repeated_start_keeps_the_start_actually_used(self):
        # A second start while waiting restarts the wait: the pair completes with the later start.
        pattern = [0] * 24
        pattern[2]  = 0xa1
        pattern[6]  = 0xa1
        pattern[10] = 0xb2
        status = _pair_capture(pattern, max_interval=16)["status"]
        self.assertEqual(status["complete"], 1, msg=f"{status}")
        self.assertEqual(status["interval"], 4, msg=f"{status}")

    def test_same_width_pulses_are_two_pairs(self):
        # Two pulses of the same start/pulse/end shape are two pairs (not merged).
        pattern = [0] * 32
        for base in (4, 12):
            pattern[base]     = 0xa1
            pattern[base + 2] = 0xb2
        status = _pair_capture(pattern, max_interval=8)["status"]
        self.assertEqual(status["count"], 2, msg=f"{status}")

    def test_reconfiguration_drops_the_previous_wait(self):
        # A start belongs to an old round: the conditions are changed while waiting, and the end
        # that arrives afterwards must not complete with that start.
        status = _pair_capture(_Pat(40, start=4, ends=[20]).build(), max_interval=32,
            reconfigure_at=8, reconfigure_window=8)["status"]
        self.assertEqual(status["complete"],  0, msg=f"{status}")
        self.assertEqual(status["cancelled"], 1, msg=f"{status}")
        self.assertEqual(status["cancels"],   1, msg=f"{status}")
        self.assertEqual(status["complete"],  0, msg=f"{status}")

    def test_status_visible_within_two_samples_of_the_end(self):
        status  = _pair_capture(_Pat(32, start=8, ends=[12]).build(), max_interval=16)
        sampled = status["sampled"]
        completed = [row["index"] for row in sampled if row["complete"]]
        self.assertTrue(completed, sampled)
        self.assertLessEqual(completed[0], 12 + 2, msg=f"first complete at {completed[0]}")

    def test_every_sample_is_considered(self):
        # One sample per cycle: the unit advances by one sample per cycle and reports the exact
        # interval, whatever the scope-clock period.
        for scope_period in (10, 30):
            status = _pair_capture(_Pat(48, start=6, ends=[22]).build(), max_interval=32,
                scope_period=scope_period)["status"]
            self.assertEqual(status["interval"], 16, msg=f"scope_period={scope_period}: {status}")

    def test_clock_ratio_shifts_values_by_one_sample_at_most(self):
        # The reported start/end/interval are the real sample indices whatever the ratio of the
        # scope and configuration clocks.
        pattern   = _Pat(64, start=13, ends=[41]).build()
        reference = _pair_capture(pattern, max_interval=48)["status"]
        for sys_period in (5, 20):
            status = _pair_capture(pattern, max_interval=48, sys_period=sys_period)["status"]
            self.assertEqual(status["interval"], 28, msg=f"sys_period={sys_period}: {status}")
            self.assertEqual(status["start"], reference["start"], msg=f"sys_period={sys_period}")
            self.assertEqual(status["end"],   reference["end"],   msg=f"sys_period={sys_period}")

    def test_plain_trigger_keeps_its_hit_semantics(self):
        # The plain trigger (two terms) still fires after the last term matched, whatever the pair
        # unit reports: the pair unit is a separate observer, not a replacement.
        def generator(trigger):
            # Disarm first (flushes the terms of the previous run), then load and run.
            yield from trigger.enable.write(0)
            yield from trigger.mem_mask.write(0xff)
            yield from trigger.mem_value.write(0xa1)
            yield from trigger.mem_write.write(1)
            yield from trigger.mem_value.write(0xb2)
            yield from trigger.mem_write.write(1)
            for _ in range(8):
                yield
            yield from trigger.enable.write(1)
            for _ in range(16):
                yield
        dut = Module()
        valid = Signal()
        sample = Signal(8)
        dut.submodules.trigger = trigger = _Trigger(8, depth=4)
        dut.comb += [trigger.sink.valid.eq(valid), trigger.sink.data.eq(sample)]
        hits = []

        def scope_side():
            # The plain trigger sets hit while its term memory is empty: wait until the terms are
            # in memory (hit low) before feeding samples, as the storage does by only feeding an
            # armed trigger.
            yield valid.eq(0)
            for _ in range(256):
                if not (yield trigger.source.hit):
                    break
                yield
            else:
                self.fail("terms never reached the term memory")
            yield valid.eq(1)
            for value in _Pat(64, start=29, ends=[31]).build():
                yield sample.eq(value)
                yield
                hits.append((yield trigger.source.hit))
        run_simulation(dut, {"sys": generator(trigger), "scope": scope_side()},
            {"sys": 10, "scope": 10})
        # Hit rises once the end term matched and stays set from there on: the plain trigger is
        # unchanged by the pair unit.
        fired = [index for index, hit in enumerate(hits) if hit]
        self.assertTrue(fired)
        self.assertEqual(fired, list(range(fired[0], len(hits))))
        self.assertEqual(fired[0], 33)

    def test_record_capacity_is_configured(self):
        # The record memory keeps the last `depth` pairs; beyond it the overwritten ones are
        # counted, so the window that can still be read back is known.
        def run(depth, pairs):
            dut = Module()
            valid  = Signal()
            sample = Signal(8)
            trigger = _Trigger(8, depth=4, pair_interval_width=16, pair_version_width=8,
                pair_depth=depth)
            dut.submodules.trigger = trigger
            pair = trigger.pair
            dut.comb += [trigger.sink.valid.eq(valid), trigger.sink.data.eq(sample),
                trigger.sample.eq(sample), trigger.sample_valid.eq(valid)]
            result = {}

            def sys_side():
                yield from pair.enable.write(1)
                yield from pair.first_mask.write(0xff)
                yield from pair.first_value.write(0xa1)
                yield from pair.second_mask.write(0xff)
                yield from pair.second_value.write(0xb2)
                yield from pair.max_interval.write(16)
                for _ in range(32):
                    yield
                yield from trigger.enable.write(1)
                for _ in range(8 * pairs + 64):
                    yield
                result["count"] = (yield from pair.count.read())
                result["lost"]  = (yield from pair.lost.read())
                result["records"] = []
                for address in range(depth):
                    yield from pair.record_addr.write(address)
                    for _ in range(8):
                        yield
                    result["records"].append((
                        (yield from pair.record_valid.read()),
                        (yield from pair.record_data.read()),
                    ))
                yield from trigger.enable.write(0)

            def scope_side():
                while not (yield pair.armed):
                    yield
                for _ in range(8):
                    yield
                yield valid.eq(1)
                for _ in range(pairs):
                    for step in range(8):
                        yield sample.eq(0xa1 if step == 1 else 0xb2 if step == 3 else 0)
                        yield
                yield valid.eq(0)
                for _ in range(16):
                    yield
            run_simulation(dut, {"sys": sys_side(), "scope": scope_side()},
                {"sys": 10, "scope": 10})
            return result

        result = run(depth=4, pairs=2)
        self.assertEqual(result["count"], 2, msg=f"{result}")
        self.assertEqual(result["lost"],  0, msg=f"{result}")
        self.assertEqual([valid for valid, _ in result["records"]], [1, 1, 0, 0], msg=f"{result}")

        result = run(depth=4, pairs=6)
        self.assertEqual(result["count"], 6, msg=f"{result}")
        self.assertEqual(result["lost"],  2, msg=f"{result}")
        # Every entry of the ring holds a pair (the last four) and says so.
        self.assertEqual([valid for valid, _ in result["records"]], [1, 1, 1, 1], msg=f"{result}")
        # Each record is {version, end, start}: the pair is 2 samples wide and the ring holds the
        # last four pairs (starts 17, 25, 33 and 41, in ring order).
        records = [(data & 0xffff, (data >> 16) & 0xffff) for _, data in result["records"]]
        self.assertEqual([end - start for start, end in records], [2, 2, 2, 2], msg=f"{records}")
        self.assertEqual(sorted(start for start, _ in records), [17, 25, 33, 41], msg=f"{records}")


class _PairWideDUT(Module):
    # A wide analyzer (data_width 128) whose monitored word repeats a pulse on a 32-sample period:
    # 0xe1 for one sample, then 0xe2 thirty samples later, then the counter keeps going. The
    # start/end values select those two levels. The other words are constant.
    PERIOD = 32

    def __init__(self, data_width=128, depth=64):
        self.counter = counter = Signal(32)
        self.sync += counter.eq(counter + 1)
        phase = Signal(5)
        word  = Signal(32)
        self.sync += If(phase == self.PERIOD - 1,
            phase.eq(0)
        ).Else(
            phase.eq(phase + 1)
        )
        self.comb += word.eq(Mux(phase == 1, 0xe1, Mux(phase == 31, 0xe2, 0)))
        self.phase = phase
        probe = Signal(data_width)
        self.comb += probe.eq(Cat(word, Constant(0, 32), Constant(0, 32), Constant(0, 32)))
        self.submodules.analyzer = LiteScopeAnalyzer(probe, depth,
            pair_interval_width = 32,
            pair_version_width  = 16,
            pair_depth          = 4,
            csr_csv             = None)
        self.bus = csr_bus.Interface(data_width=32, address_width=14)
        self.submodules.bank = csr_bus.CSRBank(self.analyzer.get_csrs(), address=0, bus=self.bus)


class TestAnalyzerPairOverCsrBus(unittest.TestCase):
    # The pair observer is usable from a host through the CSR bus: conditions and window through
    # the registers, then a pair read back (start/end/interval), like a driver would do it.
    START_VALUE = 0xe1
    END_VALUE   = 0xe2
    INTERVAL    = 30 # 0xe1 at phase 1, 0xe2 at phase 31.

    def _write_pair_conditions(self, dut, max_interval):
        # Compare the lowest 32-bit word only (the pulse word); the other words are constant.
        for name in ("trigger_pair_first_mask", "trigger_pair_second_mask"):
            yield from _bus_csr_write(dut, name, 0xffffffff)
        yield from _bus_csr_write(dut, "trigger_pair_first_value",  self.START_VALUE)
        yield from _bus_csr_write(dut, "trigger_pair_second_value", self.END_VALUE)
        yield from _bus_csr_write(dut, "trigger_pair_max_interval", max_interval)
        yield from _bus_csr_write(dut, "trigger_pair_enable", 1)

    def test_pair_read_back_over_csr_bus(self):
        dut = _PairWideDUT()
        result = {}

        def generator():
            yield
            # Prepare the probe stream (subsampling off, a short storage so the plain trigger and
            # storage are armed), then watch the free-running samples: the pair observer does not
            # need a capture to run.
            yield from _bus_csr_write(dut, "subsampler_value", 0)
            yield from _bus_csr_write(dut, "storage_length", 8)
            yield from _bus_csr_write(dut, "trigger_enable", 1)
            yield from _bus_csr_write(dut, "storage_enable", 1)
            yield from self._write_pair_conditions(dut, max_interval=64)
            # Two pairs are enough: the pulse pattern repeats on a 32-sample period, and a real
            # pulse pair (start/end, 30 samples apart) completes on each period.
            for _ in range(2048):
                if (yield from _bus_csr_read(dut, "trigger_pair_count")) >= 2:
                    break
                yield
            result["complete"]  = (yield from _bus_csr_read(dut, "trigger_pair_complete"))
            result["interval"]  = (yield from _bus_csr_read(dut, "trigger_pair_interval"))
            result["count"]     = (yield from _bus_csr_read(dut, "trigger_pair_count"))
            result["lost"]      = (yield from _bus_csr_read(dut, "trigger_pair_lost"))
            result["config"]    = (yield from _bus_csr_read(dut, "trigger_pair_config"))
            result["version"]   = (yield from _bus_csr_read(dut, "trigger_pair_version"))
            result["records"]   = []
            for address in range(4):
                yield from _bus_csr_write(dut, "trigger_pair_record_addr", address)
                for _ in range(8):
                    yield
                if (yield from _bus_csr_read(dut, "trigger_pair_record_valid")):
                    data = (yield from _bus_csr_read(dut, "trigger_pair_record_data"))
                    result["records"].append(((data >> 32) & 0xffffffff, data & 0xffffffff))

        run_simulation(dut, {"sys": [generator()]}, {"sys": 10, "scope": 10}, vcd_name=None)

        self.assertEqual(result["complete"], 1, msg=f"{result}")
        self.assertEqual(result["interval"], self.INTERVAL, msg=f"{result}")
        self.assertGreaterEqual(result["count"], 2, msg=f"{result}")
        self.assertEqual(result["lost"], 0, msg=f"{result}")
        # The repeated pulses are distinct pairs, one per 32-sample period.
        self.assertGreaterEqual(len(result["records"]), 2, msg=f"{result}")
        records = sorted(result["records"])[:2]
        self.assertTrue(all(end - start == self.INTERVAL for end, start in records), msg=f"{result}")
        self.assertEqual(records[1][1] - records[0][1], _PairWideDUT.PERIOD, msg=f"{result}")
        # A produced pair carries the version of the conditions that produced it.
        self.assertEqual(result["version"], result["config"], msg=f"{result}")
        self.assertGreaterEqual(result["config"], 1, msg=f"{result}")


if __name__ == "__main__":
    unittest.main()
