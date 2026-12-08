#-------------------------------------------------------------------------------
# locvalue tests: end-to-end reconstruction from compiled DWARF fixtures.
#
# The ELF objects under test/locvalue_fixtures are produced from split_pair.c
# and frame_pair.c by clang (see the build script in that directory). The
# assertions here describe the location lists those compilers emit, so the
# tests exercise real register pieces, empty (optimized-out) pieces, frame
# relative stack locations and computed DW_OP_stack_value members.
#
# This code is in the public domain.
#-------------------------------------------------------------------------------
import unittest
from pathlib import Path

from elftools.elf.elffile import ELFFile

from locvalue.engine import DictSnapshot, LimitExceeded, LocationEvaluator
from locvalue.model import ObservationStatus
from locvalue.variables import VariableResolver

FIXTURES = Path(__file__).parent / 'locvalue_fixtures'


class _ResolverCase(unittest.TestCase):
    def _resolver(self, filename, **evaluator_kwargs):
        stream = open(FIXTURES / filename, 'rb')
        self.addCleanup(stream.close)
        elf = ELFFile(stream)
        return VariableResolver(
            elf.get_dwarf_info(), elf.get_machine_arch(),
            LocationEvaluator(
                little_endian=elf.get_dwarf_info().config.little_endian,
                address_size=elf.get_dwarf_info().config.default_address_size,
                machine_arch=elf.get_machine_arch(),
                **evaluator_kwargs))


class SplitPairX64Tests(_ResolverCase):
    def setUp(self):
        self.resolver = self._resolver('split_pair_x64.o')

    def test_object_and_member_layout(self):
        _, die = self.resolver.find_variable_die('local')
        self.assertEqual(self.resolver.variable_size(die), 12)
        layout = {m.name: m for m in self.resolver.member_layout(die)}
        self.assertEqual([layout[name].byte_offset for name in ('a', 'b', 'c')],
                         [0, 4, 8])
        self.assertEqual([layout[name].byte_size for name in ('a', 'b', 'c')],
                         [4, 4, 2])

    def test_first_stop_full_coverage(self):
        # Range 0x1e-0x29: rax piece(a), rdi piece(b), rbx piece(c).
        snap = DictSnapshot(registers={
            0: 0xA0000001, 5: 0xB0000002, 3: 0x000C})
        report = self.resolver.reconstruct('local', 0x20, snap)
        members = {m.name: m for m in report.members}
        self.assertTrue(members['a'].is_fully_observed)
        self.assertTrue(members['b'].is_fully_observed)
        self.assertTrue(members['c'].is_fully_observed)
        self.assertEqual(members['a'].value_bytes.hex(), '010000a0')
        self.assertEqual(members['b'].value_bytes.hex(), '020000b0')
        self.assertEqual(members['c'].value_bytes.hex(), '0c00')
        self.assertEqual(report.observed_bits, 80)
        # Original expression stays available verbatim and as text.
        self.assertIsInstance(report.raw_expression, bytes)
        self.assertIn('DW_OP_piece', report.expression_text)

    def test_first_stop_missing_register_is_not_collected(self):
        snap = DictSnapshot(registers={0: 0xA0000001, 3: 0x000C})
        report = self.resolver.reconstruct('local', 0x20, snap)
        members = {m.name: m for m in report.members}
        self.assertEqual(members['b'].status, ObservationStatus.NOT_COLLECTED)
        self.assertEqual(members['b'].observed_bits, 0)
        self.assertTrue(members['a'].is_fully_observed)
        self.assertEqual(report.observed_bits, 48)

    def test_second_stop_member_optimized_out(self):
        # Range 0x29-0x39 opens with an empty 8-byte piece: a and b gone.
        snap = DictSnapshot(registers={3: 0x000C})
        report = self.resolver.reconstruct('local', 0x30, snap)
        members = {m.name: m for m in report.members}
        self.assertEqual(members['a'].status, ObservationStatus.OPTIMIZED_OUT)
        self.assertEqual(members['b'].status, ObservationStatus.OPTIMIZED_OUT)
        self.assertTrue(members['c'].is_fully_observed)
        self.assertEqual(report.observed_bits, 16)

    def test_same_integer_different_missing_ranges(self):
        # Two stops can print identical surviving integers while proving
        # different amounts; the bit counts make the difference explicit.
        first = self.resolver.reconstruct(
            'local', 0x20,
            DictSnapshot(registers={0: 0x11111111, 5: 0x22222222, 3: 0x3333}))
        second = self.resolver.reconstruct(
            'local', 0x30,
            DictSnapshot(registers={3: 0x3333}))
        self.assertEqual(first.observed_bits, 80)
        self.assertEqual(second.observed_bits, 16)
        first_status = {m.name: m.status for m in first.members}
        second_status = {m.name: m.status for m in second.members}
        self.assertEqual(second_status['a'], ObservationStatus.OPTIMIZED_OUT)
        self.assertEqual(first_status['a'], ObservationStatus.OBSERVED)

    def test_no_location_entry_means_optimized_out(self):
        # Address outside every listed range.
        report = self.resolver.reconstruct(
            'local', 0x9999, DictSnapshot(registers={}))
        self.assertEqual(report.status, ObservationStatus.OPTIMIZED_OUT)
        self.assertEqual(report.observed_bits, 0)


class SplitPairAArch64Tests(_ResolverCase):
    def setUp(self):
        self.resolver = self._resolver('split_pair_aarch64.o')

    def test_cross_register_pieces(self):
        # Range 0x30-0x34: x20 -> a, x0 -> b, x22 -> c.
        snap = DictSnapshot(registers={20: 0xCAFE0001, 0: 0xBEEF0002, 22: 0xD})
        report = self.resolver.reconstruct('local', 0x32, snap)
        members = {m.name: m for m in report.members}
        self.assertEqual(members['a'].value_bytes.hex(), '0100feca')
        self.assertEqual(members['b'].value_bytes.hex(), '0200efbe')
        self.assertTrue(members['c'].is_fully_observed)

    def test_optimized_member_in_later_range(self):
        # Range 0x34-0x4c: middle piece is empty (b optimized out).
        snap = DictSnapshot(registers={20: 1, 22: 2})
        report = self.resolver.reconstruct('local', 0x40, snap)
        members = {m.name: m for m in report.members}
        self.assertEqual(members['b'].status, ObservationStatus.OPTIMIZED_OUT)
        self.assertTrue(members['a'].is_fully_observed)


class FramePairTests(_ResolverCase):
    def test_computed_stack_value_pieces_x64(self):
        resolver = self._resolver('frame_pair_x64.o')
        # Both pieces are breg5-based computations ending in DW_OP_stack_value.
        snap = DictSnapshot(registers={5: 0x12345678})
        report = resolver.reconstruct('local', 0x10, snap)
        members = {m.name: m for m in report.members}
        self.assertTrue(members['a'].is_fully_observed)
        self.assertTrue(members['b'].is_fully_observed)
        # a = (rdi+3) & 0xffffffff; b = ((rdi & mask) - 5).
        self.assertEqual(members['a'].value_bytes.hex(), '7b563412')
        self.assertEqual(members['b'].value_bytes.hex(), '73563412')

    def test_big_endian_target(self):
        resolver = self._resolver('frame_pair_aarch64be.o')
        _, die = resolver.find_variable_die('local')
        self.assertFalse(
            resolver.evaluator.little_endian)
        # The object still parses and reports real sizes regardless of the
        # concrete register allocation of this build.
        self.assertEqual(resolver.variable_size(die), 8)


class LimitEnforcementTests(_ResolverCase):
    def test_caller_object_cap_propagates(self):
        resolver = self._resolver('split_pair_x64.o', max_object_size=8)
        with self.assertRaises(LimitExceeded) as ctx:
            resolver.reconstruct(
                'local', 0x20,
                DictSnapshot(registers={0: 1, 5: 2, 3: 3}))
        self.assertEqual(ctx.exception.requested, 12)
        self.assertEqual(ctx.exception.limit, 8)


if __name__ == '__main__':
    unittest.main()
