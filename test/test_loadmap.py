#-------------------------------------------------------------------------------
# elftools tests
#
# Tests for the physical load placement mapping (elf/loadmap.py).
#
# The fixture sample_exe64.elf has two PT_LOAD segments which, like the
# firmware in the field scenario, are declared at different aligned addresses
# and may actually be relocated - independently - by the loader:
#
#   index 2: p_offset=0x000  p_vaddr/p_paddr=0x400000  p_filesz=0x6c4
#   index 3: p_offset=0xe18  p_vaddr/p_paddr=0x600e18  p_filesz=0x204
#            p_memsz=0x218 (a 0x14-byte zero-filled BSS tail)
#
# This code is in the public domain
#-------------------------------------------------------------------------------
import os
import unittest

from elftools.common.exceptions import ELFError
from elftools.elf.elffile import ELFFile
from elftools.elf.loadmap import (
    LoadAttribution,
    LoadEvidence,
    LoadMap,
    LoadSession,
)


SAMPLE = os.path.join('test', 'testfiles_for_unittests', 'sample_exe64.elf')

# Declared layout of the two PT_LOAD segments.
SEG2 = dict(index=2, offset=0x000, vaddr=0x400000, paddr=0x400000,
            filesz=0x6c4, memsz=0x6c4)
SEG3 = dict(index=3, offset=0xe18, vaddr=0x600e18, paddr=0x600e18,
            filesz=0x204, memsz=0x218)


class LoadMapTestBase(unittest.TestCase):
    def setUp(self):
        # The same stream is opened per test; ELFFile owns it for the test.
        self.stream = open(SAMPLE, 'rb')
        self.addCleanup(self.stream.close)
        self.elf = ELFFile(self.stream)


class TestBasicMapping(LoadMapTestBase):
    def test_placements_recorded_per_segment(self):
        load_map = LoadMap(self.elf, [0x410000, 0x620e18])

        self.assertTrue(load_map.complete)
        self.assertEqual(len(load_map.placements), 2)

        first, second = load_map.placements
        self.assertEqual(first.segment_index, SEG2['index'])
        self.assertEqual(first.physical_start, 0x410000)
        self.assertEqual(first.physical_size, SEG2['filesz'])
        self.assertEqual(first.source_offset, SEG2['offset'])
        self.assertEqual(first.declared_paddr, SEG2['paddr'])
        self.assertEqual(second.segment_index, SEG3['index'])
        self.assertEqual(second.physical_start, 0x620e18)

    def test_positional_and_mapping_records_are_equivalent(self):
        positional = LoadMap(self.elf, [0x410000, 0x620e18])
        by_index = LoadMap(self.elf, {2: 0x410000, 3: 0x620e18})
        pairs = LoadMap(self.elf, [(0x410000, 0x6c4),
                                   (0x620e18, 0x204)])
        keywords = LoadMap(self.elf, [
            {'physical_start': 0x410000},
            {'paddr': 0x620e18, 'size': 0x204}])

        for candidate in (by_index, pairs, keywords):
            self.assertEqual([p.physical_start for p in candidate.placements],
                             [p.physical_start for p in positional.placements])
            self.assertEqual([p.physical_size for p in candidate.placements],
                             [p.physical_size for p in positional.placements])

    def test_explicit_physical_size_overrides_filesz(self):
        load_map = LoadMap(self.elf, [(0x410000, 0x100), (0x620e18, 0x10)])
        first, second = load_map.placements
        self.assertEqual(first.physical_size, 0x100)
        self.assertEqual(second.physical_size, 0x10)

    def test_invalid_records_raise(self):
        with self.assertRaises(ELFError):
            LoadMap(self.elf, [(-1, 4)])
        with self.assertRaises(ELFError):
            LoadMap(self.elf, [{'size': 4}])
        with self.assertRaises(ELFError):
            LoadMap(self.elf, [object()])

    def test_strict_mode_rejects_unknown_segment_index(self):
        with self.assertRaises(ELFError):
            LoadMap(self.elf, {7: 0x500000}, strict=True)

        # Lenient mode ignores the stray record and flags incompleteness.
        load_map = LoadMap(self.elf, {7: 0x500000})
        self.assertFalse(load_map.complete)


class TestPhysicalLookup(LoadMapTestBase):
    def setUp(self):
        super().setUp()
        # Both segments moved; the second one by a different delta, which is
        # exactly why a single whole-image translation is wrong.
        self.load_map = LoadMap(self.elf, [0x410000, 0x620e18])

    def test_verified_attribution_reports_segment_file_and_vaddr(self):
        result = self.load_map.lookup_physical(0x410010)
        self.assertEqual(len(result), 1)
        attr = result[0]
        self.assertIsInstance(attr, LoadAttribution)
        self.assertEqual(attr.evidence, LoadEvidence.VERIFIED)
        self.assertTrue(attr.is_verified)
        self.assertEqual(attr.segment_index, SEG2['index'])
        self.assertEqual(attr.address, 0x410010)
        # Physical offset 0x10 maps onto file offset 0x10 and vaddr 0x400010.
        self.assertEqual(attr.file_offset, 0x10)
        self.assertEqual(attr.vaddr, 0x400010)
        self.assertEqual(attr.physical_start, 0x410000)
        self.assertTrue(attr.complete)

    def test_second_segment_uses_its_own_mapping(self):
        attr = self.load_map.lookup_physical(0x620e20)[0]
        self.assertEqual(attr.segment_index, SEG3['index'])
        self.assertEqual(attr.file_offset, SEG3['offset'] + 8)
        self.assertEqual(attr.vaddr, SEG3['vaddr'] + 8)

    def test_address_offsets_query_still_works_alongside(self):
        # The pre-existing virtual-address API must remain usable.
        self.assertEqual(
            tuple(self.elf.address_offsets(0x400010)), (0x10,))
        self.assertEqual(
            tuple(self.elf.address_offsets(0x600e18)), (SEG3['offset'],))

    def test_physical_to_virtual_and_file_offset_helpers(self):
        self.assertEqual(self.load_map.physical_to_virtual(0x410010),
                         0x400010)
        self.assertEqual(self.load_map.physical_to_file_offset(0x410010),
                         0x10)
        self.assertIsNone(self.load_map.physical_to_virtual(0xdeadbeef))
        self.assertIsNone(
            self.load_map.physical_to_file_offset(0xdeadbeef))

    def test_alignment_gap_is_not_attributed_to_any_segment(self):
        # 0x4106c4 (end of segment 2) up to 0x620e18 (start of segment 3)
        # is an alignment gap under this placement.
        self.assertEqual(self.load_map.lookup_physical(0x4106c4), ())
        self.assertEqual(self.load_map.lookup_physical(0x500000), ())
        self.assertEqual(self.load_map.lookup_physical(0x620e17), ())

    def test_last_byte_of_segment_is_inclusive(self):
        attr = self.load_map.lookup_physical(0x410000 + SEG2['filesz'] - 1)[0]
        self.assertEqual(attr.segment_index, SEG2['index'])
        self.assertEqual(attr.file_offset, SEG2['filesz'] - 1)
        self.assertEqual(attr.source_size_remaining, 1)

    def test_zero_filled_bss_tail_has_no_file_offset(self):
        # Segment 3 has memsz 0x218 but filesz 0x204. The loader occupies the
        # full memsz, so the load record gives physical_size = memsz while the
        # file-backed portion stays filesz.
        load_map = LoadMap(self.elf, [
            (0x410000, SEG2['memsz']),
            (0x620e18, SEG3['memsz'])])
        bss_address = 0x620e18 + SEG3['filesz']
        attr = load_map.lookup_physical(bss_address)[0]
        self.assertEqual(attr.segment_index, SEG3['index'])
        self.assertIsNone(attr.file_offset)
        self.assertEqual(attr.source_size_remaining, 0)
        self.assertEqual(attr.vaddr, SEG3['vaddr'] + SEG3['filesz'])
        # Reading there yields zeroes without requiring file backing.
        self.assertEqual(attr.read_bytes(self.stream, 4), b'\x00' * 4)


class TestOverlapAndAmbiguity(LoadMapTestBase):
    def test_overlapping_ranges_keep_all_attributions(self):
        # Both segments are recorded at destinations that overlap on
        # [0x500080, 0x500100).
        load_map = LoadMap(self.elf, {2: (0x500000, 0x100),
                                      3: (0x500080, 0x100)})
        self.assertTrue(load_map.has_overlapping_ranges())

        result = load_map.lookup_physical(0x500090)
        self.assertEqual(len(result), 2)
        self.assertEqual({a.segment_index for a in result}, {2, 3})
        self.assertTrue(
            all(a.evidence == LoadEvidence.AMBIGUOUS for a in result))
        # Each candidate still carries its own declared source, so the same
        # query can explain either provenance.
        by_segment = {a.segment_index: a for a in result}
        self.assertEqual(by_segment[2].file_offset, 0x90)
        self.assertEqual(by_segment[3].file_offset, SEG3['offset'] + 0x10)

    def test_non_overlapping_addresses_stay_verified(self):
        load_map = LoadMap(self.elf, {2: (0x500000, 0x100),
                                      3: (0x500080, 0x100)})
        only_first = load_map.lookup_physical(0x500010)
        self.assertEqual(len(only_first), 1)
        self.assertEqual(only_first[0].evidence, LoadEvidence.VERIFIED)
        self.assertEqual(only_first[0].segment_index, 2)

    def test_window_entering_overlap_emits_fresh_attributions(self):
        # A window that starts in the first segment's exclusive area and
        # reaches into the overlap must report both stretches: the verified
        # exclusive part first, then both segments as ambiguous.
        load_map = LoadMap(self.elf, {2: (0x700000, 0x100),
                                      3: (0x700080, 0x100)})
        window = load_map.lookup_window(0x700010, 0xa0)
        self.assertEqual(
            [(a.segment_index, a.address, a.evidence) for a in window],
            [(2, 0x700010, LoadEvidence.VERIFIED),
             (2, 0x700080, LoadEvidence.AMBIGUOUS),
             (3, 0x700080, LoadEvidence.AMBIGUOUS)])

    def test_identical_byte_values_do_not_merge_attributions(self):
        # Even if the observed byte at two adjacent target addresses happens
        # to be equal, attribution follows ranges rather than values: the two
        # addresses are reported with their respective segments. Find such a
        # pair dynamically from the real file contents.
        load_map = LoadMap(self.elf, {2: (0x500000, 0x80),
                                      3: (0x500080, 0x80)})
        boundary = 0x500080
        left_addr = boundary - 1
        # The byte just before the boundary comes from segment 2's last byte;
        # search segment 3's beginning for an equal value to construct the
        # "two adjacent samples happen to match" condition.
        left_byte = load_map.read_physical(left_addr, 1)
        right_data = load_map.read_physical(boundary, 0x80)
        offset = right_data.find(left_byte)
        self.assertGreaterEqual(offset, 0)
        right_addr = boundary + offset

        left = load_map.lookup_physical(left_addr)[0]
        right = load_map.lookup_physical(right_addr)[0]
        self.assertEqual(left.segment_index, 2)
        self.assertEqual(right.segment_index, 3)
        self.assertEqual(left.read_bytes(self.stream),
                         right.read_bytes(self.stream))


class TestIncompleteRecords(LoadMapTestBase):
    def test_missing_record_marks_map_incomplete(self):
        load_map = LoadMap(self.elf, [0x410000])  # segment 3 unrecorded
        self.assertFalse(load_map.complete)
        self.assertIsNone(load_map.placement_for_segment(3))
        self.assertIsNotNone(load_map.placement_for_segment(2))

    def test_verified_and_unverified_evidence_coexist(self):
        load_map = LoadMap(self.elf, [0x410000])
        # The recorded segment is still verified on its own evidence.
        verified = load_map.lookup_physical(0x410010)
        self.assertEqual(verified[0].evidence, LoadEvidence.VERIFIED)
        self.assertFalse(verified[0].complete)

        # The unrecorded segment can only be located via its declared p_paddr.
        unverified = load_map.lookup_physical(SEG3['paddr'])
        self.assertEqual(len(unverified), 1)
        attr = unverified[0]
        self.assertEqual(attr.evidence, LoadEvidence.UNVERIFIED)
        self.assertFalse(attr.is_verified)
        self.assertEqual(attr.segment_index, SEG3['index'])
        self.assertEqual(attr.file_offset, SEG3['offset'])
        self.assertFalse(attr.complete)

    def test_no_records_at_all_falls_back_to_declared_paddr(self):
        load_map = LoadMap(self.elf, None)
        self.assertFalse(load_map.complete)
        self.assertEqual(load_map.placements, ())
        attr = load_map.lookup_physical(SEG2['paddr'] + 4)
        self.assertEqual(attr[0].evidence, LoadEvidence.UNVERIFIED)
        self.assertEqual(attr[0].file_offset, 4)

    def test_gap_remains_empty_even_with_static_paddr(self):
        load_map = LoadMap(self.elf, None)
        # An address in neither declared p_paddr range cannot be attributed.
        self.assertEqual(load_map.lookup_physical(0x100), ())


class TestWindowAndReads(LoadMapTestBase):
    def setUp(self):
        super().setUp()
        self.load_map = LoadMap(self.elf, [0x410000, 0x620e18])

    def test_window_within_one_segment_is_collapsed(self):
        window = self.load_map.lookup_window(0x410000, 0x100)
        self.assertEqual(len(window), 1)
        self.assertEqual(window[0].address, 0x410000)
        self.assertEqual(window[0].segment_index, SEG2['index'])

    def test_window_spanning_gap_reports_both_segments(self):
        start = 0x4106c0
        size = (0x620e18 + 8) - start
        window = self.load_map.lookup_window(start, size)
        self.assertEqual([a.segment_index for a in window], [2, 3])
        self.assertEqual([a.address for a in window],
                         [0x4106c0, 0x620e18])
        self.assertTrue(all(a.evidence == LoadEvidence.VERIFIED
                            for a in window))

    def test_window_fully_in_gap_is_empty(self):
        self.assertEqual(self.load_map.lookup_window(0x500000, 16), ())

    def test_window_rejects_non_positive_size(self):
        with self.assertRaises(ValueError):
            self.load_map.lookup_window(0x410000, 0)

    def test_read_physical_matches_actual_file_bytes(self):
        # First bytes of the image are the ELF magic at file offset 0.
        self.assertEqual(self.load_map.read_physical(0x410000, 4),
                         b'\x7fELF')
        self.assertEqual(
            self.load_map.read_physical(0x620e18, 4),
            self.stream_read(SEG3['offset'], 4))

    def test_read_physical_zero_fills_gaps_and_bss(self):
        data = self.load_map.read_physical(0x4106c2, 8)  # 2 bytes + 6 gap
        self.assertEqual(data[:2], self.stream_read(0x6c2, 2))
        self.assertEqual(data[2:], b'\x00' * 6)

        bss = self.load_map.read_physical(0x620e18 + SEG3['filesz'], 8)
        self.assertEqual(bss, b'\x00' * 8)

    def test_reads_are_bounded_by_the_requested_window(self):
        # Reading one byte must touch exactly one byte of the underlying
        # file range and never the whole (large) segment.
        from unittest.mock import Mock

        tracked = Mock(wraps=self.stream)
        self.elf.stream = tracked
        self.load_map.read_physical(0x410040, 1)
        read_calls = [call for call in tracked.method_calls
                      if call[0] == 'read']
        self.assertEqual(sum(call.args[0] for call in read_calls), 1)

    def test_read_rejects_non_positive_size(self):
        with self.assertRaises(ValueError):
            self.load_map.read_physical(0x410000, 0)

    def stream_read(self, offset, size):
        saved = self.stream.tell()
        self.stream.seek(offset)
        data = self.stream.read(size)
        self.stream.seek(saved)
        return data


class TestSession(LoadMapTestBase):
    def test_two_boots_keep_independent_mappings(self):
        session = LoadSession(self.elf)
        board_a = session.add_boot('boardA', [0x410000, 0x620e18])
        board_b = session.add_boot('boardB', [0x420000, 0x630e18])

        self.assertEqual(session.boot_labels, ('boardA', 'boardB'))
        self.assertIs(session.get_boot('boardA'), board_a)

        # Same address resolves in boot A but is a gap under boot B.
        results = session.lookup_physical(0x410010)
        self.assertEqual(results['boardA'][0].segment_index, SEG2['index'])
        self.assertEqual(results['boardA'][0].evidence,
                         LoadEvidence.VERIFIED)
        self.assertEqual(results['boardB'], ())

    def test_partly_shared_destination_ranges(self):
        # Segment 2 lands at the same destination in both boots; segment 3 is
        # moved independently. The shared range keeps the same source.
        session = LoadSession(self.elf)
        session.add_boot('boot1', [0x500000, 0x700000])
        session.add_boot('boot2', [0x500000, 0x720000])

        first = session.lookup_physical(0x500010)
        self.assertEqual(first['boot1'][0].file_offset,
                         first['boot2'][0].file_offset)
        self.assertEqual(first['boot1'][0].segment_index,
                         first['boot2'][0].segment_index)

        second = session.lookup_physical(0x700010)
        self.assertEqual(second['boot1'][0].segment_index, SEG3['index'])
        self.assertEqual(second['boot2'], ())

    def test_duplicate_boot_label_rejected(self):
        session = LoadSession(self.elf)
        session.add_boot('boot', [0x410000, 0x620e18])
        with self.assertRaises(ELFError):
            session.add_boot('boot', [0x420000, 0x630e18])

    def test_session_window_query(self):
        session = LoadSession(self.elf)
        session.add_boot('boot1', [0x410000, 0x620e18])
        windows = session.lookup_window(0x410000, 8)
        self.assertEqual(len(windows['boot1']), 1)


class Test32BitEmbeddedImage(unittest.TestCase):
    """ The mapping is word-size agnostic; check it on a 32-bit ARM image
        whose second PT_LOAD segment carries a BSS tail (memsz > filesz).
    """
    PATH = os.path.join('test', 'testfiles_for_unittests',
                        'simple_gcc.elf.arm')

    def setUp(self):
        self.stream = open(self.PATH, 'rb')
        self.addCleanup(self.stream.close)
        self.elf = ELFFile(self.stream)
        self.assertEqual(self.elf.elfclass, 32)
        load_indices = [i for i in range(self.elf.num_segments())
                        if self.elf.get_segment(i)['p_type'] == 'PT_LOAD']
        self.assertEqual(load_indices, [0, 1])

    def test_independent_placement_and_bss(self):
        # Move each segment to its own destination, both differing from the
        # declared p_paddr. The second record spans memsz so its BSS tail is
        # part of the occupied destination.
        load_map = LoadMap(self.elf, {
            0: (0x20008000, 0xa8),
            1: (0x200100a8, 0x14)})
        self.assertTrue(load_map.complete)

        first = load_map.lookup_physical(0x20008000)[0]
        self.assertEqual(first.segment_index, 0)
        self.assertEqual(first.file_offset, 0x8000)
        self.assertEqual(first.evidence, LoadEvidence.VERIFIED)

        # The second segment's file-backed part and its 4-byte BSS tail.
        backed = load_map.lookup_physical(0x200100a8 + 0xf)[0]
        self.assertEqual(backed.file_offset, 0x80a8 + 0xf)
        tail = load_map.lookup_physical(0x200100a8 + 0x10)[0]
        self.assertIsNone(tail.file_offset)
        self.assertEqual(tail.read_bytes(self.stream, 2), b'\x00\x00')

    def test_unverified_fallback_covers_bss_tail(self):
        # Without any load record the declared p_paddr range (spanning
        # memsz) still locates the BSS tail, marked unverified.
        load_map = LoadMap(self.elf, None)
        tail = load_map.lookup_physical(0x100a8 + 0x10)
        self.assertEqual(len(tail), 1)
        self.assertEqual(tail[0].evidence, LoadEvidence.UNVERIFIED)
        self.assertIsNone(tail[0].file_offset)


class TestIndexFootprint(LoadMapTestBase):
    def test_extra_state_stays_well_under_one_mib(self):
        load_map = LoadMap(self.elf, [0x410000, 0x620e18])
        self.assertLess(load_map.index_size(), 1 << 20)
        # The footprint depends on the number of records, not file size.
        sparse = LoadMap(self.elf, [0x410000])
        self.assertLessEqual(sparse.index_size(), load_map.index_size())


if __name__ == '__main__':
    unittest.main()
