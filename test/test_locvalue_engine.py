#-------------------------------------------------------------------------------
# locvalue tests
#
# Unit tests for the evidence-aware location evaluator. These build DWARF
# expressions directly with pyelftools' DWARFExprParser, so they are
# independent of any particular compiler output and pin down the byte/bit
# provenance semantics precisely.
#
# This code is in the public domain.
#-------------------------------------------------------------------------------
import unittest

from elftools.dwarf.dwarf_expr import DWARFExprParser
from elftools.dwarf.structs import DWARFStructs

from locvalue.engine import DictSnapshot, LimitExceeded, LocationEvaluator
from locvalue.model import LocationKind, ObservationStatus


def parser(little_endian=True, address_size=8):
    return DWARFExprParser(DWARFStructs(
        little_endian=little_endian,
        dwarf_format=64 if address_size == 8 else 32,
        address_size=address_size))


class RegisterPieceTests(unittest.TestCase):
    def setUp(self):
        self.ev = LocationEvaluator(True, 8, 'x64')
        self.p = parser()

    def test_single_register_whole_object(self):
        expr = self.p.parse_expr(bytes([0x53]))  # DW_OP_reg3 rbx
        snap = DictSnapshot(registers={3: 0x1122334455667788})
        coverage, resolved, evidence = self.ev.evaluate(expr, snap, 8)
        self.assertTrue(coverage.overall_status() is ObservationStatus.OBSERVED)
        self.assertEqual(coverage.value_bytes().hex(), '8877665544332211')
        self.assertEqual(coverage.observed_bits(), 64)
        self.assertEqual(evidence[0].kind, LocationKind.REGISTER)
        self.assertEqual(evidence[0].detail, 'rbx')
        # Every byte carries register provenance at its own slot.
        self.assertTrue(all(
            slot.sources[0].register == 3 for slot in coverage.slots()))

    def test_register_reading_zero_is_still_observed(self):
        # Membership in the register map is the signal, not the value.
        expr = self.p.parse_expr(bytes([0x53]))
        snap = DictSnapshot(registers={3: 0})
        coverage, _, evidence = self.ev.evaluate(expr, snap, 8)
        self.assertEqual(coverage.value_bytes(), b'\x00' * 8)
        self.assertEqual(coverage.observed_mask_bytes(), b'\xff' * 8)
        self.assertEqual(evidence[0].status, ObservationStatus.OBSERVED)

    def test_missing_register_is_not_collected(self):
        expr = self.p.parse_expr(bytes([0x53]))
        snap = DictSnapshot(registers={})
        coverage, _, evidence = self.ev.evaluate(expr, snap, 8)
        self.assertEqual(coverage.observed_bits(), 0)
        self.assertEqual(evidence[0].status, ObservationStatus.NOT_COLLECTED)
        self.assertEqual(coverage.overall_status(),
                         ObservationStatus.NOT_COLLECTED)
        self.assertIn('not in snapshot', evidence[0].detail)

    def test_regx_identifier(self):
        expr = self.p.parse_expr(bytes([0x90, 0x10]))  # DW_OP_regx 16
        snap = DictSnapshot(registers={16: 0x42})
        coverage, _, _ = self.ev.evaluate(expr, snap, 8)
        self.assertEqual(coverage.slots()[0].value, 0x42)
        self.assertEqual(coverage.slots()[0].sources[0].register, 16)


class SplitPieceTests(unittest.TestCase):
    def setUp(self):
        self.ev = LocationEvaluator(True, 8, 'x64')
        self.p = parser()
        # rbx piece(8); fbreg(-16) piece(8)
        self.expr = self.p.parse_expr(
            bytes([0x53, 0x93, 0x08, 0x91, 0x70, 0x93, 0x08]))

    def test_register_and_stack_split(self):
        snap = DictSnapshot(
            registers={3: 0x1122334455667788},
            memory_segments={0x1000 - 16: bytes.fromhex('aabbccddeeff0011')},
            frame_base_value=0x1000)
        coverage, resolved, evidence = self.ev.evaluate(self.expr, snap, 16)
        self.assertEqual(coverage.observed_bits(), 128)
        self.assertEqual(
            coverage.value_bytes().hex(),
            '8877665544332211' + 'aabbccddeeff0011')
        self.assertEqual(evidence[0].kind, LocationKind.REGISTER)
        self.assertEqual(evidence[1].kind, LocationKind.MEMORY)
        self.assertEqual(len(resolved), 2)
        # The memory provenance points at the concrete runtime addresses.
        mem_sources = evidence[1].sources
        self.assertEqual(mem_sources[0].address, 0xff0)
        self.assertEqual(mem_sources[7].address, 0xff7)

    def test_second_piece_uncollected_keeps_first(self):
        snap = DictSnapshot(
            registers={3: 0}, frame_base_value=0x1000)
        coverage, _, evidence = self.ev.evaluate(self.expr, snap, 16)
        # First 8 bytes observed (real zero), second 8 not collected.
        self.assertEqual(
            coverage.observed_mask_bytes().hex(),
            'ffffffffffffffff' + '00' * 8)
        self.assertEqual(evidence[0].status, ObservationStatus.OBSERVED)
        self.assertEqual(evidence[1].status, ObservationStatus.NOT_COLLECTED)
        self.assertEqual(coverage.overall_status(),
                         ObservationStatus.NOT_COLLECTED)

    def test_memory_read_is_bounded_to_piece(self):
        # Only the exact 8-byte span is requested; an overlapping but short
        # segment must report not-collected rather than be silently truncated.
        snap = DictSnapshot(
            registers={3: 1},
            memory_segments={0xff0: bytes.fromhex('aabbccdd')},
            frame_base_value=0x1000)
        _, _, evidence = self.ev.evaluate(self.expr, snap, 16)
        self.assertEqual(evidence[1].status, ObservationStatus.NOT_COLLECTED)


class BitPieceTests(unittest.TestCase):
    def setUp(self):
        self.ev = LocationEvaluator(True, 8, 'x64')
        self.p = parser()

    def test_partial_bit_pieces_preserve_precision(self):
        # 4-byte object: 12 bits from rax bit0, 12 bits from rdx bit4.
        expr = self.p.parse_expr(
            bytes([0x50, 0x9d, 0x00, 0x0c])
            + bytes([0x51, 0x9d, 0x04, 0x0c]))
        snap = DictSnapshot(registers={0: 0xFFF, 1: (0xABC << 4)})
        coverage, _, evidence = self.ev.evaluate(expr, snap, 4)
        self.assertEqual(coverage.observed_bits(), 24)
        self.assertEqual(coverage.observed_mask_bytes().hex(), 'ffffff00')
        self.assertEqual(evidence[0].observed_bits, 12)
        self.assertEqual(evidence[1].observed_bits, 12)
        # The top byte was never touched by any piece.
        top = coverage.slots()[3]
        self.assertEqual(top.observed_bitmask, 0)
        self.assertEqual(top.status, ObservationStatus.OPTIMIZED_OUT)

    def test_bit_piece_inside_one_byte(self):
        # 1-byte object, low 4 bits from al (rax), high 4 left unobserved.
        expr = self.p.parse_expr(bytes([0x50, 0x9d, 0x00, 0x04]))
        snap = DictSnapshot(registers={0: 0b1010})
        coverage, _, evidence = self.ev.evaluate(expr, snap, 1)
        self.assertEqual(coverage.slots()[0].value, 0b1010)
        self.assertEqual(coverage.slots()[0].observed_bitmask, 0x0F)
        self.assertEqual(evidence[0].observed_bits, 4)


class MemoryAndImplicitTests(unittest.TestCase):
    def test_little_endian_memory_assembly(self):
        ev = LocationEvaluator(True, 8)
        p = parser()
        expr = p.parse_expr(bytes([0x91, 0x20]))  # fbreg +32
        snap = DictSnapshot(
            registers={},
            memory_segments={0x1020: bytes([0x78, 0x56, 0x34, 0x12])},
            frame_base_value=0x1000)
        coverage, _, _ = ev.evaluate(expr, snap, 4)
        self.assertEqual(coverage.value_bytes().hex(), '78563412')

    def test_big_endian_memory_assembly(self):
        ev = LocationEvaluator(False, 4)
        p = parser(False, 4)
        expr = p.parse_expr(bytes([0x91, 0x20]))
        snap = DictSnapshot(
            registers={},
            memory_segments={0x1020: bytes([0xDE, 0xAD, 0xBE, 0xEF])},
            frame_base_value=0x1000)
        coverage, _, _ = ev.evaluate(expr, snap, 4)
        # Bytes stay in memory order; endianness only governs integer derefs.
        self.assertEqual(coverage.value_bytes().hex(), 'deadbeef')
        self.assertEqual(
            [s.address for s in coverage.slots()[0].sources], [0x1020])

    def test_implicit_value_is_observed_without_snapshot_data(self):
        ev = LocationEvaluator(True, 8)
        expr = parser().parse_expr(
            bytes([0x9e, 0x04, 0x01, 0x02, 0x03, 0x04]))
        coverage, _, evidence = ev.evaluate(
            expr, DictSnapshot(registers={}), 4)
        self.assertEqual(coverage.value_bytes().hex(), '01020304')
        self.assertEqual(coverage.overall_status(), ObservationStatus.OBSERVED)
        self.assertEqual(evidence[0].kind, LocationKind.IMPLICIT)

    def test_computed_stack_value_has_no_named_register(self):
        # constu 0x41; DW_OP_stack_value; piece 4.
        ev = LocationEvaluator(True, 8, 'x64')
        expr = parser().parse_expr(bytes([0x10, 0x41, 0x9f, 0x93, 0x04]))
        coverage, _, evidence = ev.evaluate(
            expr, DictSnapshot(registers={}), 4)
        self.assertEqual(coverage.value_bytes().hex(), '41000000')
        self.assertEqual(evidence[0].status, ObservationStatus.OBSERVED)
        descriptions = [s.describe() for s in evidence[0].sources]
        self.assertTrue(all(d.startswith('computed[') for d in descriptions))

    def test_deref_uses_target_endianness(self):
        le = LocationEvaluator(True, 8)
        expr = parser().parse_expr(
            bytes([0x0c, 0x00, 0x10, 0x00, 0x00, 0x06]))  # const4u 0x1000; deref
        snap = DictSnapshot(
            registers={}, memory_segments={0x1000: bytes([1, 0, 0, 0, 0, 0, 0, 0])})
        coverage, _, _ = le.evaluate(expr, snap, 8)
        self.assertEqual(coverage.value_bytes().hex(), '0100000000000000')


class MissingnessTests(unittest.TestCase):
    def setUp(self):
        self.ev = LocationEvaluator(True, 8, 'x64')
        self.p = parser()

    def test_optimized_out_empty_piece(self):
        # piece(4) with no producer then rbx piece(4).
        expr = self.p.parse_expr(bytes([0x93, 0x04, 0x53, 0x93, 0x04]))
        snap = DictSnapshot(registers={3: 0xAB})
        coverage, _, evidence = self.ev.evaluate(expr, snap, 8)
        self.assertEqual(evidence[0].status, ObservationStatus.OPTIMIZED_OUT)
        self.assertEqual(evidence[1].status, ObservationStatus.OBSERVED)
        self.assertEqual(coverage.observed_mask_bytes().hex(),
                         '00000000ffffffff')

    def test_gnu_uninit_marks_whole_object(self):
        expr = self.p.parse_expr(bytes([0xf0]))  # DW_OP_GNU_uninit
        coverage, resolved, _ = self.ev.evaluate(
            expr, DictSnapshot(registers={}), 8)
        self.assertEqual(resolved, [])
        self.assertEqual(coverage.overall_status(),
                         ObservationStatus.OPTIMIZED_OUT)

    def test_unsupported_opcode_distinguished(self):
        # DW_OP_entry_value wrapper around reg30.
        expr = self.p.parse_expr(bytes([0xa3, 0x01, 0x5e]))
        self.assertFalse(self.ev.supports_expression(expr))
        coverage, _, evidence = self.ev.evaluate(
            expr, DictSnapshot(registers={}), 8)
        self.assertEqual(evidence[0].status,
                         ObservationStatus.UNSUPPORTED_EXPR)
        self.assertEqual(coverage.overall_status(),
                         ObservationStatus.UNSUPPORTED_EXPR)

    def test_three_way_statuses_coexist(self):
        # Empty optimized piece(1), unsupported piece(1), rbx piece(1)...
        # Build: piece 1 (optimized); entry_value piece 1 (unsupported);
        # rbx piece 6 (observed) -> 8 byte object.
        expr = self.p.parse_expr(
            bytes([0x93, 0x01])
            + bytes([0xa3, 0x01, 0x5e, 0x93, 0x01])
            + bytes([0x53, 0x93, 0x06]))
        snap = DictSnapshot(registers={3: 0x1122334455667788})
        coverage, _, evidence = self.ev.evaluate(expr, snap, 8)
        self.assertEqual(
            [e.status for e in evidence],
            [ObservationStatus.OPTIMIZED_OUT,
             ObservationStatus.UNSUPPORTED_EXPR,
             ObservationStatus.OBSERVED])
        self.assertEqual(coverage.observed_bits(), 48)


class LimitTests(unittest.TestCase):
    def test_object_size_limit(self):
        ev = LocationEvaluator(True, 8, max_object_size=16)
        expr = parser().parse_expr(bytes([0x53]))
        with self.assertRaises(LimitExceeded) as ctx:
            ev.evaluate(expr, DictSnapshot(registers={3: 0}), 17)
        self.assertEqual(ctx.exception.kind, 'object size')
        self.assertEqual(ctx.exception.limit, 16)

    def test_memory_read_limit(self):
        ev = LocationEvaluator(True, 8, max_memory_read=4)
        expr = parser().parse_expr(bytes([0x91, 0x00]))
        snap = DictSnapshot(
            registers={}, memory_segments={0x1000: bytes(8)},
            frame_base_value=0x1000)
        with self.assertRaises(LimitExceeded):
            ev.evaluate(expr, snap, 8)


if __name__ == '__main__':
    unittest.main()
