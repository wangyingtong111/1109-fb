import unittest

from migen import *
from migen.genlib.command import CommandArbiter
from migen.test.support import SimCase


def _issue(dut, mask, data):
    yield dut.issue_mask.eq(mask)
    yield dut.issue_data.eq(data)
    yield dut.issue.eq(1)
    yield
    assert (yield dut.issue_ready)
    yield
    yield dut.issue.eq(0)
    yield


def _reply(dut, mask):
    yield dut.side_done.eq(mask)
    yield
    yield dut.side_done.eq(0)
    yield


class CommandCase(SimCase, unittest.TestCase):
    class TestBench(Module):
        def __init__(self):
            self.submodules.dut = CommandArbiter(8)

    def test_single_side_stale_reply_is_discarded(self):
        def gen():
            dut = self.tb.dut
            yield dut.side_ready.eq(3)
            for _ in range(3):
                yield

            yield from _issue(dut, 0b10, 0x11)
            yield from _reply(dut, 0b01)
            self.assertEqual((yield dut.done), 0)
            self.assertEqual((yield dut.discarded), 0b01)
            self.assertEqual((yield dut.active), 0b10)

            yield from _reply(dut, 0b10)
            self.assertEqual((yield dut.done), 1)
            self.assertEqual((yield dut.done_mask), 0b10)
            self.assertEqual((yield dut.done_data), 0x11)
            self.assertEqual((yield dut.active), 0)
        self.run_with(gen())

    def test_broadcast_waits_for_every_selected_side(self):
        def gen():
            dut = self.tb.dut
            yield dut.side_ready.eq(3)
            for _ in range(3):
                yield

            yield from _issue(dut, 0b11, 0x22)
            yield from _reply(dut, 0b01)
            self.assertEqual((yield dut.done), 0)
            self.assertEqual((yield dut.side_complete), 0b01)
            self.assertEqual((yield dut.active), 0b10)

            yield from _reply(dut, 0b10)
            self.assertEqual((yield dut.done), 1)
            self.assertEqual((yield dut.done_mask), 0b11)
            self.assertEqual((yield dut.done_data), 0x22)
            self.assertEqual((yield dut.active), 0)
        self.run_with(gen())

    def test_cancel_discards_old_reply_and_reissues_same_value(self):
        def gen():
            dut = self.tb.dut
            yield dut.side_ready.eq(3)
            for _ in range(3):
                yield

            yield from _issue(dut, 0b01, 0x55)
            yield dut.cancel.eq(1)
            yield
            yield dut.cancel.eq(0)
            yield
            self.assertEqual((yield dut.active), 0)
            self.assertEqual((yield dut.drop[0]), 1)

            # The replacement command has exactly the old command's data.
            yield from _issue(dut, 0b01, 0x55)
            self.assertEqual((yield dut.active), 0b01)
            self.assertEqual((yield dut.drop[0]), 1)

            # First reply belongs to the cancelled command.
            yield from _reply(dut, 0b01)
            self.assertEqual((yield dut.done), 0)
            self.assertEqual((yield dut.discarded), 0b01)
            self.assertEqual((yield dut.active), 0b01)
            self.assertEqual((yield dut.drop[0]), 0)

            # Second reply belongs to the replacement command.
            yield from _reply(dut, 0b01)
            self.assertEqual((yield dut.done), 1)
            self.assertEqual((yield dut.done_mask), 0b01)
            self.assertEqual((yield dut.done_data), 0x55)
            self.assertEqual((yield dut.active), 0)
        self.run_with(gen())

    def test_independent_sides_and_same_cycle_throughput(self):
        def gen():
            dut = self.tb.dut
            yield dut.side_ready.eq(3)
            for _ in range(3):
                yield

            # A left-side transaction does not block the right side.
            yield from _issue(dut, 0b01, 0xA1)
            yield from _issue(dut, 0b10, 0xB2)
            self.assertEqual((yield dut.active), 0b11)

            yield from _reply(dut, 0b01)
            self.assertEqual((yield dut.done), 1)
            self.assertEqual((yield dut.done_mask), 0b01)
            self.assertEqual((yield dut.active), 0b10)

            yield from _reply(dut, 0b10)
            self.assertEqual((yield dut.done), 1)
            self.assertEqual((yield dut.done_mask), 0b10)
            self.assertEqual((yield dut.active), 0)

            # Completion and the next issue on the same side share a cycle.
            yield from _issue(dut, 0b01, 0x10)
            for i in range(4):
                yield dut.side_done.eq(0b01)
                yield dut.issue_mask.eq(0b01)
                yield dut.issue_data.eq(0x20 + i)
                yield dut.issue.eq(1)
                yield
                yield
                self.assertEqual((yield dut.done), 1)
                self.assertEqual((yield dut.issued), 1)
                self.assertEqual((yield dut.active), 0b01)
                yield dut.issue.eq(0)
                yield dut.side_done.eq(0)
                yield
                yield
        self.run_with(gen())

    def test_cancelled_chain_keeps_stale_accounting_bounded(self):
        def gen():
            dut = self.tb.dut
            yield dut.side_ready.eq(3)
            for _ in range(3):
                yield

            yield from _issue(dut, 0b01, 0xAA)
            yield dut.cancel.eq(1)
            yield
            yield dut.cancel.eq(0)
            yield
            self.assertEqual((yield dut.active), 0)
            self.assertEqual((yield dut.drop[0]), 1)

            yield from _issue(dut, 0b01, 0xBB)
            # Cancel the replacement while the older stale reply arrives.
            # The old reply consumes one slot and the cancellation adds one.
            yield dut.cancel.eq(1)
            yield dut.side_done.eq(0b01)
            yield
            yield dut.cancel.eq(0)
            yield dut.side_done.eq(0)
            yield
            self.assertEqual((yield dut.active), 0)
            self.assertEqual((yield dut.drop[0]), 1)
            self.assertEqual((yield dut.discarded), 0b01)

            yield from _issue(dut, 0b01, 0xCC)
            self.assertEqual((yield dut.drop[0]), 1)
            yield from _reply(dut, 0b01)
            self.assertEqual((yield dut.done), 0)
            self.assertEqual((yield dut.discarded), 0b01)
            self.assertEqual((yield dut.active), 0b01)
            self.assertEqual((yield dut.drop[0]), 0)

            yield from _reply(dut, 0b01)
            self.assertEqual((yield dut.done), 1)
            self.assertEqual((yield dut.done_mask), 0b01)
            self.assertEqual((yield dut.done_data), 0xCC)
            self.assertEqual((yield dut.active), 0)
        self.run_with(gen())

