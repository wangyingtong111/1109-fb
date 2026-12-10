"""Tests for :mod:`pyrtl.rtllib.segments`."""

import doctest
import io
import unittest

import pyrtl
from pyrtl.rtllib.segments import (
    SegmentMerger,
    SegmentStatus,
    segment_merger,
)


class TestDocTests(unittest.TestCase):
    """Test documentation examples."""

    def test_doctests(self):
        import pyrtl.rtllib.segments as segments_module

        failures, tests = doctest.testmod(m=segments_module)
        self.assertGreater(tests, 0)
        self.assertEqual(failures, 0)


class SegmentMergerTestBase(unittest.TestCase):
    def setUp(self):
        pyrtl.reset_working_block()
        self.segment_count = 4
        self.data_width = 8
        self.slice_width = self.data_width // self.segment_count
        self.merger = SegmentMerger(self.segment_count, self.data_width)
        self.sim = pyrtl.Simulation()

    def step(self, index=0, value=0, accept=0, disable=0, publish_zero=0,
             confirm=0, query=0):
        m = self.merger
        self.sim.step({
            m.index.name: index,
            m.segment_value.name: value,
            m.accept_valid.name: accept,
            m.disable_valid.name: disable,
            m.publish_zero_valid.name: publish_zero,
            m.confirm.name: confirm,
            m.query_index.name: query,
        })

    def settle(self):
        self.step()

    def outputs(self):
        m = self.merger
        return {
            "value": self.sim.inspect(m.merged_value.name),
            "valid": self.sim.inspect(m.merged_valid.name),
            "mask": self.sim.inspect(m.eligible_mask.name),
            "update": self.sim.inspect(m.update_valid.name),
        }

    def query(self, index):
        self.step(query=index)
        m = self.merger
        return (
            self.sim.inspect(m.query_value.name),
            self.sim.inspect(m.query_mask.name),
            self.sim.inspect(m.query_status.name),
        )

    def accept(self, index, value):
        self.step(index=index, value=value, accept=1)
        self.settle()

    def confirm(self):
        self.step(confirm=1)
        self.settle()

    def disable(self, index):
        self.step(index=index, disable=1)
        self.settle()

    def publish_zero(self, index):
        self.step(index=index, publish_zero=1)
        self.settle()


class TestSegmentStatuses(SegmentMergerTestBase):
    def test_reset_is_inactive(self):
        for index in range(self.segment_count):
            value, mask, status = self.query(index)
            self.assertEqual(value, 0)
            self.assertEqual(mask, 0)
            self.assertEqual(status, SegmentStatus.INACTIVE)

    def test_accept_makes_pending_with_range(self):
        self.accept(2, 3)
        value, mask, status = self.query(2)
        expected_mask = self.merger.segment_mask(2)
        self.assertEqual(mask, expected_mask)
        self.assertEqual(status, SegmentStatus.PENDING)
        # Stored value is aligned into the segment's own slice.
        self.assertEqual(value, 3 << (2 * self.slice_width))

    def test_confirm_promotes_to_active(self):
        self.accept(1, 2)
        self.confirm()
        _, _, status = self.query(1)
        self.assertEqual(status, SegmentStatus.ACTIVE)

    def test_disable_is_distinct_status(self):
        self.accept(0, 1)
        self.confirm()
        self.disable(0)
        value, mask, status = self.query(0)
        self.assertEqual(status, SegmentStatus.DISABLED)
        # The previously accepted range and value remain readable even though
        # the segment no longer participates in any merge.
        self.assertNotEqual(mask, 0)

    def test_published_zero_is_distinct_from_inactive(self):
        self.publish_zero(3)
        value, mask, status = self.query(3)
        self.assertEqual(status, SegmentStatus.PUBLISHED_ZERO)
        _, _, inactive_status = self.query(2)
        self.assertEqual(inactive_status, SegmentStatus.INACTIVE)

    def test_reaccept_clears_disabled_and_published_zero(self):
        self.disable(1)
        self.publish_zero(2)
        self.accept(1, 1)
        self.accept(2, 1)
        self.assertEqual(self.query(1)[2], SegmentStatus.PENDING)
        self.assertEqual(self.query(2)[2], SegmentStatus.PENDING)


class TestMerging(SegmentMergerTestBase):
    def test_single_segment_merged_after_confirm(self):
        self.accept(0, 3)
        self.confirm()
        out = self.outputs()
        self.assertEqual(out["value"], 3)
        self.assertEqual(out["valid"], 1)
        self.assertEqual(out["mask"], self.merger.segment_mask(0))

    def test_multiple_segments_merge_without_losing_any(self):
        self.accept(0, 3)
        self.accept(2, 2)
        self.confirm()
        out = self.outputs()
        expected_value = 3 | (2 << (2 * self.slice_width))
        expected_mask = (
            self.merger.segment_mask(0) | self.merger.segment_mask(2)
        )
        self.assertEqual(out["value"], expected_value)
        self.assertEqual(out["mask"], expected_mask)
        self.assertEqual(out["valid"], 1)

    def test_only_one_update_pulse_for_joint_confirm(self):
        self.accept(0, 1)
        self.accept(3, 1)
        self.step(confirm=1)
        # The pulse is registered, so it appears on the following cycle.
        self.settle()
        self.assertEqual(self.outputs()["update"], 1)
        self.settle()
        self.assertEqual(self.outputs()["update"], 0)

    def test_redundant_confirm_does_not_update(self):
        self.accept(0, 1)
        self.confirm()
        self.assertEqual(self.outputs()["update"], 1)
        self.settle()
        self.confirm()
        self.assertEqual(self.outputs()["update"], 0)

    def test_ordinary_valid_zero_differs_from_no_active_segment(self):
        # No segment active yet: merged result reports not valid.
        self.assertEqual(self.outputs()["valid"], 0)
        # A segment explicitly accepts an all-zero payload and is confirmed.
        self.accept(1, 0)
        self.confirm()
        out = self.outputs()
        self.assertEqual(out["value"], 0)
        self.assertEqual(out["valid"], 1)
        self.assertEqual(out["mask"], self.merger.segment_mask(1))

    def test_disabled_segment_keeps_out_of_eligible_mask(self):
        self.accept(0, 3)
        self.accept(2, 2)
        self.confirm()
        self.disable(0)
        self.confirm()
        out = self.outputs()
        self.assertEqual(out["mask"], self.merger.segment_mask(2))
        self.assertEqual(out["value"], 2 << (2 * self.slice_width))

    def test_disable_keeps_published_ownership_until_next_confirm(self):
        self.accept(0, 3)
        self.accept(2, 2)
        self.confirm()
        before = self.outputs()
        self.disable(0)
        # Before another confirmation the downstream result is untouched.
        self.assertEqual(self.outputs()["value"], before["value"])
        self.assertEqual(self.outputs()["valid"], before["valid"])


class TestSingleSegment(unittest.TestCase):
    def test_one_segment_uses_original_timing(self):
        pyrtl.reset_working_block()
        merger = SegmentMerger(1, 1)
        sim = pyrtl.Simulation()
        sim.step({
            merger.index.name: 0,
            merger.segment_value.name: 1,
            merger.accept_valid.name: 1,
            merger.disable_valid.name: 0,
            merger.publish_zero_valid.name: 0,
            merger.confirm.name: 0,
            merger.query_index.name: 0,
        })
        sim.step({
            merger.index.name: 0,
            merger.segment_value.name: 0,
            merger.accept_valid.name: 0,
            merger.disable_valid.name: 0,
            merger.publish_zero_valid.name: 0,
            merger.confirm.name: 1,
            merger.query_index.name: 0,
        })
        sim.step({
            merger.index.name: 0,
            merger.segment_value.name: 0,
            merger.accept_valid.name: 0,
            merger.disable_valid.name: 0,
            merger.publish_zero_valid.name: 0,
            merger.confirm.name: 0,
            merger.query_index.name: 0,
        })
        self.assertEqual(sim.inspect(merger.merged_value.name), 1)
        self.assertEqual(sim.inspect(merger.merged_valid.name), 1)
        self.assertEqual(sim.inspect(merger.eligible_mask.name), 1)


class TestStructureAndSynthesis(unittest.TestCase):
    def _register_count(self, segment_count, data_width):
        pyrtl.reset_working_block()
        SegmentMerger(segment_count, data_width)
        block = pyrtl.working_block()
        return sum(
            1 for wire in block.wirevector_set if isinstance(wire, pyrtl.Register)
        )

    def test_invalid_construction_rejected(self):
        pyrtl.reset_working_block()
        with self.assertRaises(pyrtl.PyrtlError):
            SegmentMerger(0, 8)
        pyrtl.reset_working_block()
        with self.assertRaises(pyrtl.PyrtlError):
            SegmentMerger(4, 3)
        pyrtl.reset_working_block()
        with self.assertRaises(pyrtl.PyrtlError):
            SegmentMerger(4, 6)  # not a power of two

    def test_masks_are_disjoint_and_match_width(self):
        pyrtl.reset_working_block()
        merger = SegmentMerger(4, 8)
        masks = [merger.segment_mask(i) for i in range(4)]
        self.assertEqual(sum(masks), (1 << 8) - 1)
        for left in range(4):
            for right in range(left + 1, 4):
                self.assertEqual(masks[left] & masks[right], 0)

    def test_capacity_scales_with_active_width_not_time(self):
        small = self._register_count(2, 8)
        medium = self._register_count(4, 8)
        large = self._register_count(8, 16)
        self.assertLess(small, medium)
        self.assertLess(medium, large)
        # Widening the data word without adding segments adds no state entries.
        self.assertEqual(
            self._register_count(4, 8), self._register_count(4, 16)
        )

    def test_no_undriven_wires_or_latches(self):
        pyrtl.reset_working_block()
        SegmentMerger(4, 16)
        block = pyrtl.working_block()
        block.sanity_check()
        driven = set()
        for net in block.logic:
            for dest in net.dests:
                driven.add(id(dest))
        for wire in block.wirevector_set:
            if isinstance(wire, (pyrtl.Input, pyrtl.Const, pyrtl.Register)):
                continue
            self.assertIn(id(wire), driven, f"undriven wire {wire.name}")
        verilog = io.StringIO()
        pyrtl.output_to_verilog(verilog, block=block)
        self.assertNotIn("latch", verilog.getvalue().lower())


class TestWrapper(unittest.TestCase):
    def test_segment_merger_returns_named_ports(self):
        pyrtl.reset_working_block()
        inputs, outputs = segment_merger(2, 4)
        self.assertEqual(
            set(inputs),
            {
                "index", "value", "accept_valid", "disable_valid",
                "publish_zero_valid", "confirm", "query_index",
            },
        )
        self.assertEqual(
            set(outputs),
            {
                "query_value", "query_mask", "query_status", "merged_value",
                "merged_valid", "eligible_mask", "update_valid",
            },
        )
        pyrtl.working_block().sanity_check()


if __name__ == "__main__":
    unittest.main()
