#
# This file is part of LiteDRAM.
#
# Copyright (c) 2016-2018 Florent Kermarrec <florent@enjoy-digital.fr>
# Copyright (c) 2016 Tim 'mithro' Ansell <mithro@mithis.com>
# Copyright (c) 2020 Antmicro <www.antmicro.com>
# SPDX-License-Identifier: BSD-2-Clause

import unittest

from migen import *

from litex.gen.sim import *

from litedram.common import *
from litedram.frontend.bist import *
from litedram.frontend.bist import _LiteDRAMBISTGenerator, _LiteDRAMBISTChecker, \
    _LiteDRAMPatternGenerator, _LiteDRAMPatternChecker

from test.common import *


class GenCheckDriver:
    def __init__(self, module):
        self.module = module

    def reset(self):
        yield self.module.reset.eq(1)
        yield
        yield self.module.reset.eq(0)
        yield

    def configure(self, base, length, end=None, random_addr=None, random_data=None):
        # For non-pattern generators/checkers
        if end is None:
            end = base + 0x100000
        yield self.module.base.eq(base)
        yield self.module.end.eq(end)
        yield self.module.length.eq(length)
        if random_addr is not None:
            yield self.module.random_addr.eq(random_addr)
        if random_data is not None:
            yield self.module.random_data.eq(random_data)

    def run(self):
        yield self.module.start.eq(1)
        yield
        yield self.module.start.eq(0)
        yield
        while((yield self.module.done) == 0):
            yield
        if hasattr(self.module, "errors"):
            self.errors = (yield self.module.errors)


class GenCheckCSRDriver:
    def __init__(self, module):
        self.module = module

    def reset(self):
        yield from self.module.reset.write(1)
        yield from self.module.reset.write(0)

    def configure(self, base, length, end=None, random_addr=None, random_data=None):
        # For non-pattern generators/checkers
        if end is None:
            end = base + 0x100000
        yield from self.module.base.write(base)
        yield from self.module.end.write(end)
        yield from self.module.length.write(length)
        if random_addr is not None:
            yield from self.module.random.addr.write(random_addr)
        if random_data is not None:
            yield from self.module.random.data.write(random_data)

    def run(self):
        yield from self.module.start.write(1)
        yield
        yield from self.module.start.write(0)
        yield
        while((yield from self.module.done.read()) == 0):
            yield
        if hasattr(self.module, "errors"):
            self.errors = (yield from self.module.errors.read())


class TestBIST(MemoryTestDataMixin, unittest.TestCase):

    # Generator ------------------------------------------------------------------------------------

    def test_generator(self):
        # Verify Generator is behaving correctly in the incr/random modes.
        def main_generator(dut):
            self.errors = 0

            # Test incr
            yield dut.ce.eq(1)
            yield dut.random_enable.eq(0)
            yield
            for i in range(1024):
                data = (yield dut.o)
                if data != i:
                    self.errors += 1
                yield

            # Test random
            datas = []
            yield dut.ce.eq(1)
            yield dut.random_enable.eq(1)
            for i in range(1024):
                data = (yield dut.o)
                if data in datas:
                    self.errors += 1
                datas.append(data)
                yield

        # DUT
        dut = Generator(23, n_state=23, taps=[17, 22])

        # Simulation
        generators = [main_generator(dut)]
        run_simulation(dut, generators)
        self.assertEqual(self.errors, 0)

    def generator_test(self, mem_expected, data_width, pattern=None, config_args=None,
                       check_mem=True):
        assert pattern is None or config_args is None, \
            "_LiteDRAMBISTGenerator xor _LiteDRAMPatternGenerator"

        class DUT(Module):
            def __init__(self):
                self.write_port = LiteDRAMNativeWritePort(address_width=32, data_width=data_width)
                if pattern is not None:
                    self.submodules.generator = _LiteDRAMPatternGenerator(self.write_port, pattern)
                else:
                    self.submodules.generator = _LiteDRAMBISTGenerator(self.write_port)
                self.mem = DRAMMemory(data_width, len(mem_expected))

        def main_generator(driver):
            yield from driver.reset()
            if pattern is None:
                yield from driver.configure(**config_args)
            yield from driver.run()
            yield

        dut = DUT()
        generators = [
            main_generator(GenCheckDriver(dut.generator)),
            dut.mem.write_handler(dut.write_port),
        ]
        run_simulation(dut, generators)
        if check_mem:
            self.assertEqual(dut.mem.mem, mem_expected)
        return dut

    # _LiteDRAMBISTGenerator -----------------------------------------------------------------------

    def test_bist_generator_8bit(self):
        # Verify BISTGenerator with a 8-bit datapath.
        data = self.bist_test_data["8bit"]
        self.generator_test(data.pop("expected"), data_width=8, config_args=data)

    def test_bist_generator_arbitrary_range(self):
        # A non power-of-2 window must be supported: the generator fills exactly the authorized
        # words and never wraps onto a power-of-2 boundary, so neighbors are left untouched.
        data = self.bist_test_data["8bit"]
        data["end"] += 1  # window is now 9 words (base=2), no longer a power of 2.
        reference = data.pop("expected")
        dut = self.generator_test(reference, data_width=8, config_args=data, check_mem=False)
        # base=2, length=5 bytes => words 2..6 hold the sequence, the rest of the window and the
        # neighbors stay zero (the old pow2 masking aliased word 7 into the window).
        self.assertEqual(dut.mem.mem, [0, 0, 0, 1, 2, 3, 4, 0])

    def test_bist_generator_32bit(self):
        # Verify BISTGenerator with a 32-bit datapath.
        data = self.bist_test_data["32bit"]
        self.generator_test(data.pop("expected"), data_width=32, config_args=data)

    def test_bist_generator_64bit(self):
        # Verify BISTGenerator with a 64-bit datapath.
        data = self.bist_test_data["64bit"]
        self.generator_test(data.pop("expected"), data_width=64, config_args=data)

    def test_bist_generator_32bit_address_masked(self):
        # Verify BISTGenerator with a 32-bit datapath and masked address.
        data = self.bist_test_data["32bit_masked"]
        self.generator_test(data.pop("expected"), data_width=32, config_args=data)

    def test_bist_generator_32bit_long_sequential(self):
        # Verify BISTGenerator with a 32-bit datapath and long sequential pattern.
        data = self.bist_test_data["32bit_long_sequential"]
        self.generator_test(data.pop("expected"), data_width=32, config_args=data)

    def test_bist_generator_random_data(self):
        # Verify BISTGenerator with a 32-bit datapath and random pattern.
        data = self.bist_test_data["32bit"]
        data["random_data"] = True
        dut = self.generator_test(data.pop("expected"), data_width=32, config_args=data,
                                  check_mem=False)
        # Only check that there are no duplicates and that data is not a simple sequence
        mem = [val for val in dut.mem.mem if val != 0]
        self.assertEqual(len(set(mem)), len(mem), msg="Duplicate values in memory")
        self.assertNotEqual(mem, list(range(len(mem))), msg="Values are a sequence")

    def test_bist_generator_random_addr(self):
        # Verify BISTGenerator with a 32-bit datapath and random address over a bounded window.
        data = self.bist_test_data["32bit"]
        base, end, nbytes = data["base"], data["end"], 4
        length = data["length"]
        data["random_addr"] = True
        class DUT(Module):
            def __init__(self):
                self.write_port = LiteDRAMNativeWritePort(address_width=32, data_width=32)
                self.submodules.generator = _LiteDRAMBISTGenerator(self.write_port)
                self.mem = DRAMMemory(32, 1024)
        dut = DUT()
        addrs = []
        def main(driver):
            yield from driver.reset()
            yield from driver.configure(base=base, end=end, length=length, random_addr=1)
            yield from driver.run()
        @passive
        def monitor():
            while True:
                if (yield dut.write_port.cmd.valid) and (yield dut.write_port.cmd.ready):
                    addrs.append((yield dut.write_port.cmd.addr))
                yield
        run_simulation(dut, [main(GenCheckDriver(dut.generator)),
                             dut.mem.write_handler(dut.write_port), monitor()])
        # Every random write stays inside [base, end); the order is scattered, not sequential.
        self.assertEqual(len(addrs), length // nbytes)
        self.assertTrue(all(base <= a*nbytes < end for a in addrs),
                        msg="random write escaped the authorized window")
        self.assertNotEqual(addrs, list(range(addrs[0], addrs[0] + len(addrs))),
                            msg="random addresses are a plain sequence")

    # _LiteDRAMPatternGenerator --------------------------------------------------------------------

    def test_pattern_generator_8bit(self):
        # Verify PatternGenerator with a 8-bit datapath.
        data = self.pattern_test_data["8bit"]
        self.generator_test(data["expected"], data_width=8, pattern=data["pattern"])

    def test_pattern_generator_32bit(self):
        # Verify PatternGenerator with a 32-bit datapath.
        data = self.pattern_test_data["32bit"]
        self.generator_test(data["expected"], data_width=32, pattern=data["pattern"])

    def test_pattern_generator_64bit(self):
        # Verify PatternGenerator with a 64-bit datapath.
        data = self.pattern_test_data["64bit"]
        self.generator_test(data["expected"], data_width=64, pattern=data["pattern"])

    def test_pattern_generator_32bit_not_aligned(self):
        # Verify PatternGenerator with a 32-bit datapath and un-aligned addresses.
        data = self.pattern_test_data["32bit_not_aligned"]
        self.generator_test(data["expected"], data_width=32, pattern=data["pattern"])

    def test_pattern_generator_32bit_duplicates(self):
        # Verify PatternGenerator with a 32-bit datapath and duplicate addresses.
        data = self.pattern_test_data["32bit_duplicates"]
        self.generator_test(data["expected"], data_width=32, pattern=data["pattern"])

    def test_pattern_generator_32bit_sequential(self):
        # Verify PatternGenerator with a 32-bit datapath and sequential pattern.
        data = self.pattern_test_data["32bit_sequential"]
        self.generator_test(data["expected"], data_width=32, pattern=data["pattern"])

    # _LiteDRAMBISTChecker -------------------------------------------------------------------------

    def checker_test(self, memory, data_width, pattern=None, config_args=None, check_errors=False):
        assert pattern is None or config_args is None, \
            "_LiteDRAMBISTChecker xor _LiteDRAMPatternChecker"

        class DUT(Module):
            def __init__(self):
                self.read_port = LiteDRAMNativeReadPort(address_width=32, data_width=data_width)
                if pattern is not None:
                    self.submodules.checker = _LiteDRAMPatternChecker(self.read_port, init=pattern)
                else:
                    self.submodules.checker = _LiteDRAMBISTChecker(self.read_port)
                self.mem = DRAMMemory(data_width, len(memory), init=memory)

        def main_generator(driver):
            yield from driver.reset()
            if pattern is None:
                yield from driver.configure(**config_args)
            yield from driver.run()
            yield

        dut = DUT()
        checker = GenCheckDriver(dut.checker)
        generators = [
            main_generator(checker),
            dut.mem.read_handler(dut.read_port),
        ]
        run_simulation(dut, generators)
        if check_errors:
            self.assertEqual(checker.errors, 0)
        return dut, checker

    def test_bist_random_addr_range(self):
        # With random_addr, the BIST generator/checker addresses must stay in [base, end), whatever
        # the port data width (base/end are in bytes, the random offset in port words), and both must
        # access the same addresses.
        for data_width in [8, 32, 128]:
            nbytes = data_width//8
            base   = 16*nbytes
            span   = 16*nbytes      # (end - base) must be a power of 2.
            length = 64*nbytes      # More accesses than words in the range: wraps.
            accesses = {}
            for name, port_cls, bist_cls in [
                ("generator", LiteDRAMNativeWritePort, _LiteDRAMBISTGenerator),
                ("checker",   LiteDRAMNativeReadPort,  _LiteDRAMBISTChecker)]:
                class DUT(Module):
                    def __init__(self):
                        self.port = port_cls(address_width=32, data_width=data_width)
                        self.submodules.bist = bist_cls(self.port)
                        self.mem = DRAMMemory(data_width, 1024)
                dut   = DUT()
                addrs = []
                def main_generator(driver):
                    yield from driver.reset()
                    yield from driver.configure(base=base, end=base + span, length=length, random_addr=1)
                    yield from driver.run()
                @passive
                def monitor():
                    while True:
                        if (yield dut.port.cmd.valid) and (yield dut.port.cmd.ready):
                            addrs.append((yield dut.port.cmd.addr))
                        yield
                handler = dut.mem.write_handler(dut.port) if name == "generator" else dut.mem.read_handler(dut.port)
                run_simulation(dut, [main_generator(GenCheckDriver(dut.bist)), handler, monitor()])
                accesses[name] = addrs
                with self.subTest(data_width=data_width, module=name):
                    self.assertEqual(len(addrs), length//nbytes)
                    self.assertTrue(all(base <= a*nbytes < base + span for a in addrs),
                        msg=f"accesses outside [{base:#x}, {base + span:#x}): {sorted({a*nbytes for a in addrs})}")
                    self.assertGreater(len(set(addrs)), 1)
            with self.subTest(data_width=data_width):
                self.assertEqual(accesses["generator"], accesses["checker"])

    def _run_bist_collect(self, bist_cls, port_cls, data_width, base, span, length,
                          random_addr, mem_init=None, stall=0, max_cycles=20000):
        nbytes = data_width // 8

        class DUT(Module):
            def __init__(self):
                self.port = port_cls(address_width=32, data_width=data_width)
                self.submodules.bist = bist_cls(self.port)
                self.mem = DRAMMemory(data_width, 1024, init=mem_init or [])
        dut = DUT()
        addrs = []

        def main(driver):
            yield from driver.reset()
            yield from driver.configure(base=base, end=base + span, length=length,
                                        random_addr=random_addr)
            yield from driver.run()

        @passive
        def monitor():
            while True:
                if (yield dut.port.cmd.valid) and (yield dut.port.cmd.ready):
                    addrs.append((yield dut.port.cmd.addr))
                yield

        handler = dut.mem.write_handler(dut.port, wdata_ready_random=stall) \
            if issubclass(bist_cls, _LiteDRAMBISTGenerator) \
            else dut.mem.read_handler(dut.port, rdata_valid_random=stall)
        run_simulation(dut, [main(GenCheckDriver(dut.bist)), handler, monitor()])
        return dut, addrs

    def test_bist_irregular_window_full_coverage(self):
        # 11-word and 13-word (non power-of-2) windows, with a non-zero base: one run of exactly
        # window length must cover every authorized word once, from a real scan range, with zero
        # accesses outside the window, for several data port widths.
        for data_width in (8, 32, 64, 128):
            nbytes = data_width // 8
            for n_words in (11, 13):
                base   = 7 * nbytes          # non-zero, word-aligned offset.
                span   = n_words * nbytes
                length = n_words * nbytes
                for random_addr in (0, 1):
                    with self.subTest(data_width=data_width, n_words=n_words,
                                      random_addr=random_addr):
                        for bist_cls, port_cls in (
                            (_LiteDRAMBISTGenerator, LiteDRAMNativeWritePort),
                            (_LiteDRAMBISTChecker,   LiteDRAMNativeReadPort)):
                            _, addrs = self._run_bist_collect(
                                bist_cls, port_cls, data_width, base, span, length, random_addr)
                            word_addrs = sorted(addrs)
                            self.assertEqual(len(addrs), n_words)
                            self.assertEqual(len(set(addrs)), n_words,
                                msg="window was not covered exactly once")
                            self.assertEqual(word_addrs,
                                             list(range(base // nbytes,
                                                        base // nbytes + n_words)))

    def test_bist_neighbor_sentinels_untouched(self):
        # Sensitive samples immediately next to the window, even holding the same value as a word
        # under test, must never be read or written: a full-coverage run leaves them exactly as is.
        data_width = 32
        nbytes     = data_width // 8
        n_words    = 11
        base_word  = 9
        base       = base_word * nbytes
        sentinel   = 0x00000003  # same numeric value the generator writes into some window words.

        init = [0] * 1024
        init[base_word - 1] = sentinel
        init[base_word + n_words] = sentinel

        for random_addr in (0, 1):
            with self.subTest(random_addr=random_addr):
                mem_before = list(init)
                dut, addrs = self._run_bist_collect(
                    _LiteDRAMBISTGenerator, LiteDRAMNativeWritePort, data_width,
                    base, n_words * nbytes, n_words * nbytes, random_addr, mem_init=list(init))
                # No command ever targeted the neighbors.
                self.assertNotIn(base_word - 1, addrs)
                self.assertNotIn(base_word + n_words, addrs)
                # The neighbor contents survive the run unchanged.
                self.assertEqual(dut.mem.mem[base_word - 1], mem_before[base_word - 1])
                self.assertEqual(dut.mem.mem[base_word + n_words],
                                 mem_before[base_word + n_words])
                # The authorized window itself was fully written.
                self.assertEqual(
                    sorted(addrs),
                    list(range(base_word, base_word + n_words)))

    def test_bist_interrupted_run_attribution(self):
        # Interrupting an accepted run and starting a different window must attribute the new start
        # and its completion to the new window only; the old window's neighbors are not revisited.
        data_width = 32
        nbytes     = data_width // 8

        class DUT(Module):
            def __init__(self):
                self.write_port = LiteDRAMNativeWritePort(address_width=32, data_width=data_width)
                self.submodules.generator = _LiteDRAMBISTGenerator(self.write_port)
                self.mem = DRAMMemory(data_width, 1024)

        dut = DUT()
        gen = GenCheckDriver(dut.generator)
        first_run  = []
        second_run = []

        def main():
            # First accepted run: window of 13 words at base word 4.
            yield from gen.reset()
            yield from gen.configure(base=4 * nbytes, end=(4 + 13) * nbytes,
                                     length=13 * nbytes, random_addr=1)
            yield gen.module.start.eq(1)
            yield
            yield gen.module.start.eq(0)
            # Let a handful of commands go, then interrupt by resetting before completion.
            while len(first_run) < 5:
                if (yield dut.write_port.cmd.valid) and (yield dut.write_port.cmd.ready):
                    first_run.append((yield dut.write_port.cmd.addr))
                yield
            yield from gen.reset()
            self.assertEqual(len(first_run), 5)
            self.assertTrue(all(4 <= a < 4 + 13 for a in first_run))

            # Second, different window: 11 words at base word 32, run to completion.
            yield from gen.configure(base=32 * nbytes, end=(32 + 11) * nbytes,
                                     length=11 * nbytes, random_addr=1)
            yield from gen.run()
            self.assertEqual((yield dut.generator.done), 1)

        @passive
        def monitor():
            while True:
                if (yield dut.write_port.cmd.valid) and (yield dut.write_port.cmd.ready):
                    addr = yield dut.write_port.cmd.addr
                    # The first window only accepts a few commands before the reset; afterwards only
                    # the second window is ever addressed.
                    if 32 <= addr < 32 + 11:
                        second_run.append(addr)
                yield

        run_simulation(dut, [main(), dut.mem.write_handler(dut.write_port), monitor()])

        # The completed second run covers its window exactly once and never strays outside it.
        self.assertEqual(sorted(second_run), list(range(32, 32 + 11)),
                         msg="completed run did not cover the new window exactly once")

    def test_bist_sequential_full_window_rate(self):
        # The sequential (non random) path keeps the original rate: once commands are accepted, a
        # valid address is presented every single cycle with no throughput bubbles.
        data_width = 32
        n_words    = 64

        class DUT(Module):
            def __init__(self):
                self.write_port = LiteDRAMNativeWritePort(address_width=32, data_width=data_width)
                self.submodules.generator = _LiteDRAMBISTGenerator(self.write_port)
                self.mem = DRAMMemory(data_width, 1024)

        dut = DUT()

        def main():
            driver = GenCheckDriver(dut.generator)
            yield from driver.reset()
            yield from driver.configure(base=0, end=n_words * 4, length=n_words * 4,
                                        random_addr=0)
            yield dut.generator.start.eq(1)
            yield
            yield dut.generator.start.eq(0)
            accepted = 0
            bubbles  = 0
            # With cmd/wdata always ready the FSM should stream back-to-back in RUN.
            while accepted < n_words:
                yield dut.write_port.cmd.ready.eq(1)
                yield dut.write_port.wdata.ready.eq(1)
                valid = yield dut.write_port.cmd.valid
                if valid:
                    accepted += 1
                elif accepted > 0:
                    bubbles += 1
                yield
            self.assertEqual(accepted, n_words)
            self.assertEqual(bubbles, 0, msg="sequential path introduced throughput bubbles")

        run_simulation(dut, [main(), dut.mem.write_handler(dut.write_port)])

    def test_bist_independent_backpressure_same_addresses(self):
        # The writer and the reader can stall on independent, different backpressure. Over an
        # irregular (non power-of-2) window they must still replay the exact same address sequence
        # (and cover the whole window), so a run's completion maps to a real, attributable coverage.
        data_width = 32
        nbytes     = data_width // 8
        n_words    = 13
        base       = 5 * nbytes
        span       = n_words * nbytes
        length     = n_words * nbytes
        results = {}
        for name, bist_cls, port_cls, stall in (
            ("generator", _LiteDRAMBISTGenerator, LiteDRAMNativeWritePort, 30),
            ("checker",   _LiteDRAMBISTChecker,   LiteDRAMNativeReadPort,  60)):
            _, addrs = self._run_bist_collect(
                bist_cls, port_cls, data_width, base, span, length,
                random_addr=1, stall=stall)
            results[name] = addrs
            with self.subTest(module=name):
                self.assertEqual(sorted(addrs),
                                 list(range(base // nbytes, base // nbytes + n_words)))
        self.assertEqual(results["generator"], results["checker"],
                         msg="writer and checker diverged under independent backpressure")

    def test_bist_checker_read_fifo_depth(self):
        for depth, options in ((16, {}), (64, {"fifo_depth": 64})):
            with self.subTest(depth=depth):
                port = LiteDRAMNativeReadPort(address_width=8, data_width=32)
                checker = LiteDRAMBISTChecker(port, **options)
                count = 80

                def generator():
                    yield from GenCheckCSRDriver(checker).configure(
                        base=0, length=4*count, end=4*128)
                    yield port.cmd.ready.eq(1)
                    yield from checker.start.write(1)

                    # Withhold read data until the outstanding request window fills.
                    addresses = []
                    for _ in range(depth + 12):
                        if (yield port.cmd.valid):
                            addresses.append((yield port.cmd.addr))
                        yield
                    self.assertEqual(addresses, list(range(depth)))

                    # Deliver sequential data and check that freed slots admit more requests.
                    received = 0
                    for _ in range(3*count):
                        if (yield port.cmd.valid):
                            addresses.append((yield port.cmd.addr))
                        if (yield port.rdata.valid) and (yield port.rdata.ready):
                            received += 1
                        yield port.rdata.valid.eq(received < len(addresses))
                        yield port.rdata.data.eq(received | ((received & 1) << 31))
                        yield
                        if received == count:
                            break
                    for _ in range(8):
                        yield
                    self.assertEqual(addresses, list(range(count)))
                    self.assertEqual(received, count)
                    self.assertEqual((yield from checker.done.read()), 1)
                    self.assertEqual((yield from checker.errors.read()), 0)

                run_simulation(checker, generator())

    def test_bist_checker_8bit(self):
        # Verify BISTChecker with a 8-bit datapath.
        data = self.bist_test_data["8bit"]
        memory = data.pop("expected")
        self.checker_test(memory, data_width=8, config_args=data)

    def test_bist_checker_32bit(self):
        # Verify BISTChecker with a 32-bit datapath.
        data = self.bist_test_data["32bit"]
        memory = data.pop("expected")
        self.checker_test(memory, data_width=32, config_args=data)

    def test_bist_checker_64bit(self):
        # Verify BISTChecker with a 64-bit datapath.
        data = self.bist_test_data["64bit"]
        memory = data.pop("expected")
        self.checker_test(memory, data_width=64, config_args=data)

    # _LiteDRAMPatternChecker ----------------------------------------------------------------------

    def test_pattern_checker_8bit(self):
        # Verify PatternChecker with a 8-bit datapath.
        data = self.pattern_test_data["8bit"]
        self.checker_test(memory=data["expected"], data_width=8, pattern=data["pattern"])

    def test_pattern_checker_32bit(self):
        # Verify PatternChecker with a 32-bit datapath.
        data = self.pattern_test_data["32bit"]
        self.checker_test(memory=data["expected"], data_width=32, pattern=data["pattern"])

    def test_pattern_checker_64bit(self):
        # Verify PatternChecker with a 64-bit datapath.
        data = self.pattern_test_data["64bit"]
        self.checker_test(memory=data["expected"], data_width=64, pattern=data["pattern"])

    def test_pattern_checker_32bit_not_aligned(self):
        # Verify PatternChecker with a 32-bit datapath and un-aligned addresses.
        data = self.pattern_test_data["32bit_not_aligned"]
        self.checker_test(memory=data["expected"], data_width=32, pattern=data["pattern"])

    def test_pattern_checker_32bit_duplicates(self):
        # Verify PatternChecker with a 32-bit datapath and duplicate addresses.
        data = self.pattern_test_data["32bit_duplicates"]
        num_duplicates = len(data["pattern"]) - len(set(adr for adr, _ in data["pattern"]))
        dut, checker = self.checker_test(
            memory=data["expected"], data_width=32, pattern=data["pattern"], check_errors=False)
        self.assertEqual(checker.errors, num_duplicates)

    # LiteDRAMBISTGenerator and LiteDRAMBISTChecker ------------------------------------------------

    def bist_test(self, generator, checker, mem):
        # write
        yield from generator.reset()
        yield from generator.configure(base=16, length=64)
        yield from generator.run()

        # Read (no errors)
        yield from checker.reset()
        yield from checker.configure(base=16, length=64)
        yield from checker.run()
        self.assertEqual(checker.errors, 0)

        # Corrupt memory (using generator)
        yield from generator.reset()
        yield from generator.configure(base=16 + 48, length=64)
        yield from generator.run()

        # Read (errors)
        yield from checker.reset()
        yield from checker.configure(base=16, length=64)
        yield from checker.run()
        # Errors for words:
        # from (16 + 48) / 4 = 16  (corrupting generator start)
        # to   (16 + 64) / 4 = 20  (first generator end)
        self.assertEqual(checker.errors, 4)

        # Read (no errors)
        yield from checker.reset()
        yield from checker.configure(base=16 + 48, length=64)
        yield from checker.run()
        self.assertEqual(checker.errors, 0)

    def test_bist_base(self):
        # Verify BIST (Generator and Checker) with control from the logic.
        class DUT(Module):
            def __init__(self):
                self.write_port = LiteDRAMNativeWritePort(address_width=32, data_width=32)
                self.read_port  = LiteDRAMNativeReadPort(address_width=32, data_width=32)
                self.submodules.generator = _LiteDRAMBISTGenerator(self.write_port)
                self.submodules.checker   = _LiteDRAMBISTChecker(self.read_port)

        def main_generator(dut, mem):
            generator = GenCheckDriver(dut.generator)
            checker   = GenCheckDriver(dut.checker)
            yield from self.bist_test(generator, checker, mem)

        # DUT
        dut = DUT()
        mem = DRAMMemory(32, 48)

        # Simulation
        generators = [
            main_generator(dut, mem),
            mem.write_handler(dut.write_port),
            mem.read_handler(dut.read_port)
        ]
        run_simulation(dut, generators)

    def test_bist_csr(self):
        # Verify BIST (Generator and Checker) with control from CSRs.
        class DUT(Module):
            def __init__(self):
                self.write_port = LiteDRAMNativeWritePort(address_width=32, data_width=32)
                self.read_port  = LiteDRAMNativeReadPort(address_width=32, data_width=32)
                self.submodules.generator = LiteDRAMBISTGenerator(self.write_port)
                self.submodules.checker   = LiteDRAMBISTChecker(self.read_port)

        def main_generator(dut, mem):
            generator = GenCheckCSRDriver(dut.generator)
            checker   = GenCheckCSRDriver(dut.checker)
            yield from self.bist_test(generator, checker, mem)

        # DUT
        dut = DUT()
        mem = DRAMMemory(32, 48)

        # Simulation
        generators = [
            main_generator(dut, mem),
            mem.write_handler(dut.write_port),
            mem.read_handler(dut.read_port)
        ]
        run_simulation(dut, generators)

    def bist_csr_cdc_test(self, sys_period):
        # Verify BIST with control from CSRs in a different clock domain.
        class DUT(Module):
            def __init__(self):
                port_kwargs     = dict(address_width=32, data_width=32, clock_domain="async")
                self.write_port = LiteDRAMNativeWritePort(**port_kwargs)
                self.read_port  = LiteDRAMNativeReadPort(**port_kwargs)
                self.submodules.generator = LiteDRAMBISTGenerator(self.write_port)
                self.submodules.checker   = LiteDRAMBISTChecker(self.read_port)

        def main_generator(dut, mem):
            generator = GenCheckCSRDriver(dut.generator)
            checker   = GenCheckCSRDriver(dut.checker)
            yield from self.bist_test(generator, checker, mem)

        # DUT
        dut = DUT()
        mem = DRAMMemory(32, 48)

        generators = {
            "sys": [
                main_generator(dut, mem),
                timeout_generator(300),
            ],
            "async": [
                mem.write_handler(dut.write_port),
                mem.read_handler(dut.read_port)
            ]
        }
        clocks = {
            "sys": sys_period,
            "async": (7, 3),
        }
        run_simulation(dut, generators, clocks)

    def test_bist_csr_cdc(self):
        self.bist_csr_cdc_test(sys_period=10)

    def test_bist_csr_cdc_slow_sys(self):
        self.bist_csr_cdc_test(sys_period=100)

    def test_bist_csr_cdc_configuration(self):
        # A control packet can arrive and be consumed between two CSR clock edges.
        for cls, port_cls in ((LiteDRAMBISTGenerator, LiteDRAMNativeWritePort),
                              (LiteDRAMBISTChecker, LiteDRAMNativeReadPort)):
            with self.subTest(cls=cls.__name__):
                port = port_cls(address_width=32, data_width=32, clock_domain="async")
                dut = cls(port)

                def generator():
                    yield from dut.base.write(0x40)
                    yield from dut.end.write(0x140)
                    yield from dut.length.write(0x80)
                    yield from dut.random.write(1)
                    yield from dut.reset.write(1)
                    for _ in range(4):
                        yield
                    self.assertEqual((yield dut.core.base), 0x40)
                    self.assertEqual((yield dut.core.end), 0x140)
                    self.assertEqual((yield dut.core.length), 0x80)
                    self.assertEqual((yield dut.core.random_data), 1)

                run_simulation(dut, generator(), clocks={"sys": 100, "async": (7, 3)})
