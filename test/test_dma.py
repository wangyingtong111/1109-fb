#
# This file is part of LiteSDCard.
#
# Copyright (c) 2026 Florent Kermarrec <florent@enjoy-digital.fr>
# SPDX-License-Identifier: BSD-2-Clause

import unittest

from migen import *

from litex.soc.interconnect import wishbone

from litesdcard.frontend.dma import SDBlock2MemDMA, SDMem2BlockDMA


class _DUTMem2Block(Module):
    def __init__(self, init):
        bus = wishbone.Interface(data_width=32, adr_width=30)
        self.submodules.dma = SDMem2BlockDMA(bus, endianness="little")
        self.submodules.sram = wishbone.SRAM(64, init=init, bus=bus)


class _DUTBlock2Mem(Module):
    def __init__(self, data_width=32, block_bytes=512, sram_depth=64):
        bus = wishbone.Interface(data_width=data_width, adr_width=30)
        self.submodules.dma = SDBlock2MemDMA(bus, endianness="little", block_bytes=block_bytes)
        self.submodules.sram = wishbone.SRAM(sram_depth, bus=bus)


def _words(data):
    return [int.from_bytes(bytes(data[i:i+4]), "little") for i in range(0, len(data), 4)]


def _send(sink, data, first=True, last=True):
    """Drive a byte stream with first/last block markers.

    Each byte is presented until the sink acknowledges it, then replaced on the next cycle, so a
    held byte is never handshaken twice.
    """
    for i, d in enumerate(data):
        yield sink.valid.eq(1)
        yield sink.first.eq(first and (i == 0))
        yield sink.last.eq(last and (i == len(data) - 1))
        yield sink.data.eq(d)
        while True:
            yield
            if (yield sink.ready):
                break
    yield sink.valid.eq(0)
    yield sink.first.eq(0)
    yield sink.last.eq(0)


class TestDMA(unittest.TestCase):
    def test_mem2block_disable_flushes(self):
        data = list(range(16)) + list(range(0x80, 0x90))
        dut  = _DUTMem2Block(_words(data))
        out  = []

        def gen():
            dma = dut.dma.dma
            # First transfer: 16 bytes, only 8 consumed before the DMA is disabled.
            yield dma._base.storage.eq(0)
            yield dma._length.storage.eq(16)
            yield dma._enable.storage.eq(1)
            for _ in range(64):
                yield
            yield dut.dma.source.ready.eq(1)
            n = 0
            for _ in range(64):
                if (yield dut.dma.source.valid):
                    n += 1
                yield
                if n == 8:
                    break
            yield dut.dma.source.ready.eq(0)
            yield dma._enable.storage.eq(0)
            for _ in range(8):
                yield
            # Second transfer: 16 bytes from the second buffer.
            yield dma._base.storage.eq(16)
            yield dma._length.storage.eq(16)
            yield dma._enable.storage.eq(1)
            for _ in range(64):
                yield
            yield dut.dma.source.ready.eq(1)
            yield
            for _ in range(64):
                if (yield dut.dma.source.valid):
                    out.append((yield dut.dma.source.data))
                yield
                if len(out) == 16:
                    break

        run_simulation(dut, gen())
        self.assertEqual(out, data[16:])

    def test_block2mem_disable_flushes(self):
        dut = _DUTBlock2Mem()

        def send(data):
            for i, d in enumerate(data):
                yield dut.dma.sink.valid.eq(1)
                yield dut.dma.sink.first.eq(i == 0)
                yield dut.dma.sink.data.eq(d)
                yield
                for _ in range(64):
                    if (yield dut.dma.sink.ready):
                        break
                    yield
            yield dut.dma.sink.valid.eq(0)

        def gen():
            dma = dut.dma.dma
            # First transfer: 3 bytes (partial word left in the converter), then disabled.
            yield dma._base.storage.eq(0)
            yield dma._length.storage.eq(16)
            yield dma._enable.storage.eq(1)
            yield
            yield from send([0xaa, 0xbb, 0xcc])
            for _ in range(16):
                yield
            yield dma._enable.storage.eq(0)
            for _ in range(8):
                yield
            # Second transfer: 8 bytes at address 0x20.
            yield dma._base.storage.eq(0x20)
            yield dma._length.storage.eq(8)
            yield dma._enable.storage.eq(1)
            yield
            yield from send(list(range(8)))
            for _ in range(64):
                if (yield dma._done.status):
                    break
                yield
            mem = []
            for i in range(2):
                mem.append((yield dut.sram.mem[8 + i]))
            self.assertEqual(mem, _words(list(range(8))))

        run_simulation(dut, gen())


# Block2mem tracker --------------------------------------------------------------------------------

def _tracker(dut):
    t = dut.dma.tracker
    return {
        "accepted":  (yield t.accepted_bytes),
        "confirmed": (yield t.confirmed_bytes),
        "phys":      (yield t.physical_words),
        "complete":  (yield t.block_complete),
        "written":   (yield t.block_written),
        "discarded": (yield t.block_discarded),
        "pending":   (yield t.block_pending),
        "active":    (yield t.active),
        "idle":      (yield t.idle),
    }


def _wait_done(dma, cycles=256):
    for _ in range(cycles):
        if (yield dma._done.status):
            return True
        yield
    return False


class TestBlock2MemTracker(unittest.TestCase):
    def _run(self, gen, data_width=32, block_bytes=16):
        dut = _DUTBlock2Mem(data_width=data_width, block_bytes=block_bytes, sram_depth=256)
        run_simulation(dut, gen(dut))
        return dut

    def _enable(self, dut, base=0, length=16):
        dma = dut.dma.dma
        yield dma._base.storage.eq(base)
        yield dma._length.storage.eq(length)
        yield dma._enable.storage.eq(1)
        yield

    def _disable(self, dut):
        yield dut.dma.dma._enable.storage.eq(0)
        for _ in range(8):
            yield

    def _drain(self, cycles=24):
        for _ in range(cycles):
            yield

    # ---- 1. Acceptance and confirmation are independent ranges -----------------------------
    def test_accepted_tracks_ahead_of_confirmed(self):
        def gen(dut):
            yield from self._enable(dut)
            sink = dut.dma.sink
            saw_gap = False
            for i in range(16):
                yield sink.valid.eq(1)
                yield sink.first.eq(i == 0)
                yield sink.last.eq(i == 15)
                yield sink.data.eq(i)
                yield
                for _ in range(64):
                    if (yield sink.ready):
                        break
                    yield
                st = yield from _tracker(dut)
                self.assertGreaterEqual(st["accepted"], st["confirmed"])
                if st["accepted"] > st["confirmed"]:
                    saw_gap = True
            yield sink.valid.eq(0)
            yield sink.last.eq(0)
            self.assertTrue(saw_gap)
        self._run(gen)

    def test_full_block_written_only_when_all_confirmed(self):
        def gen(dut):
            yield from self._enable(dut)
            yield from _send(dut.dma.sink, list(range(16)))
            self.assertTrue((yield from _wait_done(dut.dma.dma)))
            # Let the last acknowledgement update the visible state.
            yield from self._drain(4)
            st = yield from _tracker(dut)
            self.assertEqual(st["accepted"], 16)
            self.assertEqual(st["confirmed"], 16)
            self.assertEqual(st["complete"], 1)
            self.assertEqual(st["written"], 1)
            self.assertEqual(st["discarded"], 0)
            for i in range(4):
                self.assertEqual((yield dut.sram.mem[i]), _words(list(range(16)))[i])
        self._run(gen)

    def test_done_visible_within_two_cycles_of_last_confirm(self):
        def gen(dut):
            yield from self._enable(dut)
            yield from _send(dut.dma.sink, list(range(16)))
            t = dut.dma.tracker
            dma = dut.dma.dma
            last_confirm = None
            for cyc in range(128):
                if (yield t.mem_confirm):
                    last_confirm = cyc
                if (yield dma._done.status):
                    self.assertIsNotNone(last_confirm)
                    self.assertLessEqual(cyc - last_confirm, 2)
                    return
                yield
            self.fail("done never rose")
        self._run(gen)

    # ---- 2. Read after disable explains saved vs. unsaved ranges ----------------------------
    def test_disable_freezes_saved_and_unsaved_ranges(self):
        def gen(dut):
            yield from self._enable(dut)
            # 12 bytes accepted = 3 full words, leaving a quarter of the block unsaved.
            yield from _send(dut.dma.sink, list(range(12)), first=True, last=False)
            yield from self._drain()
            before = yield from _tracker(dut)
            self.assertEqual(before["accepted"], 12)
            self.assertEqual(before["confirmed"], 12)
            self.assertEqual(before["written"], 0)
            self.assertEqual(before["pending"], 0)
            yield from self._disable(dut)
            after = yield from _tracker(dut)
            # State is frozen, not cleared: the saved range stays readable after disable.
            self.assertEqual(after, before)
            for i in range(3):
                self.assertEqual((yield dut.sram.mem[i]), _words(list(range(12)))[i])
            self.assertEqual((yield dut.sram.mem[3]), 0)
        self._run(gen)

    def test_disable_before_last_word_confirms_leaves_pending(self):
        # A block whose accepted bytes are not all in memory yet: a read after disable must show
        # the saved prefix and a pending remainder, and must not claim it written.
        def gen(dut):
            dma = dut.dma.dma
            yield from self._enable(dut)
            # Hand over 8 bytes, then disable straight away so the last word is still in flight.
            for i, d in enumerate(list(range(8))):
                yield dut.dma.sink.valid.eq(1)
                yield dut.dma.sink.first.eq(i == 0)
                yield dut.dma.sink.last.eq(0)
                yield dut.dma.sink.data.eq(d)
                while True:
                    yield
                    if (yield dut.dma.sink.ready):
                        break
            yield dut.dma.sink.valid.eq(0)
            yield dma._enable.storage.eq(0)
            for _ in range(10):
                yield
            st = yield from _tracker(dut)
            self.assertEqual(st["accepted"], 8)
            self.assertGreater(st["confirmed"], 0)
            self.assertLess(st["confirmed"], st["accepted"])
            self.assertEqual(st["written"], 0)
            self.assertEqual(st["pending"], 1)
            # The saved prefix really is in memory.
            self.assertEqual((yield dut.sram.mem[0]), _words(list(range(8)))[0])
        self._run(gen)

    def test_late_confirmation_after_disable_keeps_attribution(self):
        def gen(dut):
            dma = dut.dma.dma
            yield from self._enable(dut)
            yield from _send(dut.dma.sink, list(range(16)))
            for _ in range(2):
                yield
            yield dma._enable.storage.eq(0)
            st0 = yield from _tracker(dut)
            self.assertEqual(st0["accepted"], 16)
            saved0 = st0["confirmed"]
            for _ in range(20):
                yield
            st1 = yield from _tracker(dut)
            # Accepted ownership never changes; the saved range only grows towards it.
            self.assertEqual(st1["accepted"], 16)
            self.assertGreaterEqual(st1["confirmed"], saved0)
            self.assertLessEqual(st1["confirmed"], 16)
        self._run(gen)

    # ---- 3. New block never inherits un-accepted bytes of the old block --------------------
    def test_new_block_does_not_inherit_old_partial_bytes(self):
        def gen(dut):
            dma = dut.dma.dma
            yield from self._enable(dut)
            yield from _send(dut.dma.sink, list(range(12)), first=True, last=False)
            yield from self._drain()
            yield from self._disable(dut)
            # Start a brand new block at another address.
            yield dma._base.storage.eq(0x40)
            yield dma._length.storage.eq(16)
            yield dma._enable.storage.eq(1)
            yield
            yield from _send(dut.dma.sink, list(range(0x20, 0x30)))
            self.assertTrue((yield from _wait_done(dma)))
            yield from self._drain(4)
            st = yield from _tracker(dut)
            self.assertEqual(st["accepted"], 16)
            self.assertEqual(st["confirmed"], 16)
            self.assertEqual(st["written"], 1)
            self.assertEqual(st["discarded"], 0)
            new_words = _words(list(range(0x20, 0x30)))
            for i in range(4):
                self.assertEqual((yield dut.sram.mem[0x10 + i]), new_words[i])
        self._run(gen)

    def test_back_to_back_blocks_keep_independent_ranges(self):
        def gen(dut):
            dma = dut.dma.dma
            t   = dut.dma.tracker
            yield from self._enable(dut, base=0, length=32)
            yield from _send(dut.dma.sink, list(range(16)))
            for _ in range(64):
                if (yield t._accepted[0]) == 16:
                    break
                yield
            self.assertEqual((yield t._accepted[0]), 16)
            # Start the second block without toggling enable.
            yield from _send(dut.dma.sink, list(range(0x40, 0x50)))
            for _ in range(8):
                yield
            self.assertEqual((yield t._accepted[0]), 16)
            self.assertEqual((yield t._accepted[1]), 16)
            self.assertEqual((yield t._confirmed[0]), 16)
            self.assertEqual((yield t._written[0]), 1)
            first_words = _words(list(range(16)))
            for i in range(4):
                self.assertEqual((yield dut.sram.mem[i]), first_words[i])
        self._run(gen)

    # ---- 4. End state distinguishes pending vs discarded; blocks independent ---------------
    def test_short_block_is_discarded_not_pending(self):
        def gen(dut):
            yield from self._enable(dut)
            yield from _send(dut.dma.sink, list(range(8)), first=True, last=True)
            yield from self._drain()
            st = yield from _tracker(dut)
            self.assertEqual(st["accepted"], 8)
            self.assertEqual(st["discarded"], 1)
            self.assertEqual(st["written"], 0)
            self.assertEqual(st["pending"], 0)
            self.assertEqual(st["complete"], 1)
        self._run(gen)

    def test_two_blocks_keep_independent_state(self):
        def gen(dut):
            dma = dut.dma.dma
            yield from self._enable(dut, base=0, length=16)
            yield from _send(dut.dma.sink, list(range(16)))
            self.assertTrue((yield from _wait_done(dma)))
            yield from self._drain(4)
            first = yield from _tracker(dut)
            self.assertEqual(first["written"], 1)
            yield dma._enable.storage.eq(0)
            for _ in range(4):
                yield
            yield dma._base.storage.eq(0x40)
            yield dma._length.storage.eq(16)
            yield dma._enable.storage.eq(1)
            yield
            yield from _send(dut.dma.sink, list(range(0x40, 0x50)))
            self.assertTrue((yield from _wait_done(dma)))
            yield from self._drain(4)
            second = yield from _tracker(dut)
            self.assertEqual(second["accepted"], 16)
            self.assertEqual(second["confirmed"], 16)
            self.assertEqual(second["written"], 1)
            first_words = _words(list(range(16)))
            for i in range(4):
                self.assertEqual((yield dut.sram.mem[i]), first_words[i])
        self._run(gen)

    # ---- 5. Clear re-arms the tracker without relying on enable ----------------------------
    def test_clear_resets_tracker_state(self):
        def gen(dut):
            yield from self._enable(dut)
            yield from _send(dut.dma.sink, list(range(16)))
            self.assertTrue((yield from _wait_done(dut.dma.dma)))
            self.assertEqual((yield dut.dma.tracker.active), 1)
            yield dut.dma._tracker_clear.re.eq(1)
            yield
            yield dut.dma._tracker_clear.re.eq(0)
            yield
            st = yield from _tracker(dut)
            self.assertEqual(st["active"], 0)
            self.assertEqual(st["accepted"], 0)
            self.assertEqual(st["confirmed"], 0)
            self.assertEqual(st["written"], 0)
        self._run(gen)

    # ---- 6. Both data widths preserve the accepted/physical boundary -----------------------
    def test_short_tail_boundary_32_and_64_bit(self):
        def make_gen(block_bytes, word_bytes):
            def gen(dut):
                yield from self._enable(dut, length=block_bytes)
                yield from _send(dut.dma.sink, list(range(block_bytes)))
                self.assertTrue((yield from _wait_done(dut.dma.dma)))
                yield from self._drain(4)
                st = yield from _tracker(dut)
                self.assertEqual(st["accepted"], block_bytes)
                self.assertEqual(st["confirmed"], block_bytes)
                self.assertEqual(st["written"], 1)
                # Number of physical bus words equals the block size divided by the word width.
                self.assertEqual((yield dut.dma.dma._offset.status),
                                 block_bytes // word_bytes)
            return gen

        for data_width in (32, 64):
            block_bytes = 16
            word_bytes  = data_width // 8
            self._run(make_gen(block_bytes, word_bytes),
                      data_width=data_width, block_bytes=block_bytes)

    def test_partial_tail_confirmed_clamped_to_accepted(self):
        def make_gen(n, word_bytes):
            def gen(dut):
                yield from self._enable(dut, length=16)
                yield from _send(dut.dma.sink, list(range(n)), first=True, last=True)
                for _ in range(24):
                    yield
                st = yield from _tracker(dut)
                self.assertEqual(st["accepted"], n)
                self.assertEqual(st["confirmed"], n)
                self.assertLessEqual(st["confirmed"], st["accepted"])
                # The physical write count rounds up to the word carrying the partial tail.
                self.assertEqual((yield dut.dma.tracker.physical_words),
                                 (n + word_bytes - 1) // word_bytes)
                self.assertEqual(st["written"], 0)
                self.assertEqual(st["discarded"], 1)
            return gen

        for data_width in (32, 64):
            word_bytes = data_width // 8
            for n in (word_bytes + 2,):
                self._run(make_gen(n, word_bytes),
                          data_width=data_width, block_bytes=16)


if __name__ == "__main__":
    unittest.main()
