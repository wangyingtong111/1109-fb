#-------------------------------------------------------------------------------
# locvalue tests: bit-level coverage map semantics.
#
# This code is in the public domain.
#-------------------------------------------------------------------------------
import unittest

from locvalue.coverage import CoverageMap
from locvalue.model import LocationKind, ObservationStatus


class CoverageMapTests(unittest.TestCase):
    def test_unobserved_defaults_to_not_collected(self):
        map_ = CoverageMap(4)
        self.assertEqual(map_.observed_bits(), 0)
        self.assertTrue(all(
            slot.status is ObservationStatus.NOT_COLLECTED
            for slot in map_.slots()))
        self.assertEqual(map_.value_bytes(), b'\x00' * 4)
        self.assertEqual(map_.observed_mask_bytes(), b'\x00' * 4)

    def test_integer_piece_bit_layout(self):
        map_ = CoverageMap(2)
        map_.record_integer_piece(
            object_bit_offset=0, bit_size=16, value=0xBEEF,
            source_bit_start=0, kind=LocationKind.REGISTER,
            piece_index=0, register_number=0, register_name='rax')
        self.assertEqual(map_.value_bytes().hex(), 'efbe')
        self.assertEqual(map_.observed_mask_bytes().hex(), 'ffff')
        source = map_.slots()[0].sources[0]
        self.assertEqual(source.kind, LocationKind.REGISTER)
        self.assertEqual(source.register, 0)

    def test_partial_bits_do_not_round_up(self):
        map_ = CoverageMap(1)
        map_.record_integer_piece(
            object_bit_offset=0, bit_size=3, value=0b111,
            source_bit_start=0, kind=LocationKind.REGISTER,
            piece_index=0, register_number=0)
        slot = map_.slots()[0]
        self.assertEqual(slot.observed_bitmask, 0b00000111)
        self.assertEqual(slot.value, 0b111)
        self.assertEqual(map_.observed_bits(), 3)
        self.assertEqual(map_.total_bits(), 8)

    def test_zero_value_with_full_mask_is_observed(self):
        map_ = CoverageMap(2)
        map_.record_integer_piece(
            object_bit_offset=0, bit_size=16, value=0,
            source_bit_start=0, kind=LocationKind.REGISTER,
            piece_index=0, register_number=5, register_name='rdi')
        self.assertEqual(map_.value_bytes(), b'\x00\x00')
        self.assertEqual(map_.observed_mask_bytes(), b'\xff\xff')
        self.assertEqual(map_.overall_status(), ObservationStatus.OBSERVED)

    def test_mark_missing_never_overwrites_observed(self):
        map_ = CoverageMap(1)
        map_.record_integer_piece(
            0, 8, 0xAB, 0, LocationKind.REGISTER, 0, register_number=0)
        map_.mark_missing(0, 8, ObservationStatus.OPTIMIZED_OUT)
        self.assertEqual(map_.slots()[0].status, ObservationStatus.OBSERVED)
        self.assertEqual(map_.slots()[0].value, 0xAB)

    def test_status_strength_ordering(self):
        map_ = CoverageMap(1)
        map_.mark_missing(0, 8, ObservationStatus.NOT_COLLECTED)
        map_.mark_missing(0, 8, ObservationStatus.OPTIMIZED_OUT)
        self.assertEqual(map_.slots()[0].status,
                         ObservationStatus.OPTIMIZED_OUT)
        # Weaker reason must not downgrade the stronger one.
        map_.mark_missing(0, 8, ObservationStatus.NOT_COLLECTED)
        self.assertEqual(map_.slots()[0].status,
                         ObservationStatus.OPTIMIZED_OUT)

    def test_unsupported_then_not_collected_keeps_unsupported(self):
        map_ = CoverageMap(1)
        map_.mark_missing(0, 8, ObservationStatus.UNSUPPORTED_EXPR)
        map_.mark_missing(0, 8, ObservationStatus.NOT_COLLECTED)
        self.assertEqual(map_.slots()[0].status,
                         ObservationStatus.UNSUPPORTED_EXPR)

    def test_first_concrete_reason_is_kept(self):
        # Missingness is monotonic: the first explicit reason recorded for an
        # unobserved byte is not overwritten by a later pass.
        map_ = CoverageMap(1)
        map_.mark_missing(0, 8, ObservationStatus.OPTIMIZED_OUT)
        map_.mark_missing(0, 8, ObservationStatus.UNSUPPORTED_EXPR)
        self.assertEqual(map_.slots()[0].status,
                         ObservationStatus.OPTIMIZED_OUT)

    def test_bytes_piece_memory_provenance(self):
        map_ = CoverageMap(4)
        map_.record_bytes_piece(
            object_bit_offset=0, bit_size=32,
            source_bytes=bytes([1, 2, 3, 4]),
            source_bit_start=0, kind=LocationKind.MEMORY,
            piece_index=0, base_address=0x2000)
        addresses = [slot.sources[0].address for slot in map_.slots()]
        self.assertEqual(addresses, [0x2000, 0x2001, 0x2002, 0x2003])

    def test_short_source_marks_remainder_not_collected(self):
        map_ = CoverageMap(4)
        evidence = map_.record_bytes_piece(
            object_bit_offset=0, bit_size=32,
            source_bytes=bytes([1, 2]),
            source_bit_start=0, kind=LocationKind.MEMORY,
            piece_index=0, base_address=0x2000)
        self.assertEqual(evidence.observed_bits, 16)
        self.assertEqual(evidence.status, ObservationStatus.NOT_COLLECTED)
        self.assertEqual(map_.observed_mask_bytes().hex(), 'ffff0000')

    def test_out_of_range_piece_raises(self):
        map_ = CoverageMap(2)
        with self.assertRaises(IndexError):
            map_.record_integer_piece(
                object_bit_offset=0, bit_size=24, value=0,
                source_bit_start=0, kind=LocationKind.REGISTER,
                piece_index=0, register_number=0)


if __name__ == '__main__':
    unittest.main()
