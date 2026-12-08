#-------------------------------------------------------------------------------
# locvalue tests: frame-relative (stack) memory locations and report rendering.
#
# This code is in the public domain.
#-------------------------------------------------------------------------------
import unittest

from elftools.dwarf.dwarf_expr import DWARFExprParser
from elftools.dwarf.structs import DWARFStructs

from locvalue.engine import DictSnapshot, LocationEvaluator
from locvalue.model import ObservationStatus


def parser():
    return DWARFExprParser(DWARFStructs(
        little_endian=True, dwarf_format=64, address_size=8))


class FrameMemoryTests(unittest.TestCase):
    def setUp(self):
        self.ev = LocationEvaluator(True, 8, 'x64')
        self.p = parser()

    def test_partly_register_partly_stack(self):
        # 16-byte object: rbx piece(8); fbreg(-24) piece(8).
        expr = self.p.parse_expr(
            bytes([0x53, 0x93, 0x08, 0x91, 0x68, 0x93, 0x08]))
        frame_base = 0x7fffffffe000
        stack_bytes = bytes.fromhex('0102030405060708')
        snap = DictSnapshot(
            registers={3: 0x1122334455667788},
            memory_segments={frame_base - 24: stack_bytes},
            frame_base_value=frame_base)
        coverage, _, evidence = self.ev.evaluate(expr, snap, 16)
        self.assertEqual(coverage.observed_bits(), 128)
        self.assertEqual(
            coverage.value_bytes().hex(),
            '8877665544332211' + '0102030405060708')
        self.assertEqual(evidence[0].kind.value, 'register')
        self.assertEqual(evidence[1].kind.value, 'memory')
        # Only the precise 8-byte stack window is referenced.
        self.assertEqual(evidence[1].sources[0].address, frame_base - 24)
        self.assertEqual(evidence[1].sources[7].address, frame_base - 17)

    def test_stack_window_not_captured(self):
        expr = self.p.parse_expr(
            bytes([0x53, 0x93, 0x08, 0x91, 0x68, 0x93, 0x08]))
        snap = DictSnapshot(
            registers={3: 0}, frame_base_value=0x7fffffffe000)
        coverage, _, evidence = self.ev.evaluate(expr, snap, 16)
        self.assertEqual(evidence[0].status, ObservationStatus.OBSERVED)
        self.assertEqual(evidence[1].status, ObservationStatus.NOT_COLLECTED)
        self.assertEqual(coverage.observed_bits(), 64)

    def test_breg_addressing(self):
        # DW_OP_breg5 (rdi) + 16, plain memory location for 4 bytes.
        expr = self.p.parse_expr(bytes([0x75, 0x10]))
        snap = DictSnapshot(
            registers={5: 0x4000},
            memory_segments={0x4010: bytes([9, 8, 7, 6])})
        coverage, _, _ = self.ev.evaluate(expr, snap, 4)
        self.assertEqual(coverage.value_bytes().hex(), '09080706')
        self.assertEqual(coverage.overall_status(), ObservationStatus.OBSERVED)

    def test_does_not_read_beyond_captured_segment(self):
        expr = self.p.parse_expr(bytes([0x75, 0x00]))
        # Segment ends before the requested 8-byte read completes.
        snap = DictSnapshot(
            registers={5: 0x4000},
            memory_segments={0x4000: bytes(4)})
        coverage, _, evidence = self.ev.evaluate(expr, snap, 8)
        self.assertEqual(evidence[0].status, ObservationStatus.NOT_COLLECTED)
        self.assertEqual(coverage.observed_bits(), 0)


if __name__ == '__main__':
    unittest.main()
