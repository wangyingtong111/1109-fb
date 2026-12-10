"""Tests for runtime-only ELF section evidence."""

import json
import os
import subprocess
import sys
import unittest
from unittest.mock import Mock

from elftools.elf.elffile import ELFFile
from elftools.elf.runtime import (
    MemoryRange,
    MemoryRegion,
    RuntimeRun,
    RuntimeMemory,
    WatchWindow,
    section_evidence,
)


ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ELF_PATH = os.path.join(
    ROOT, 'test', 'testfiles_for_readelf', 'exe_simple64.elf')
CORE_PATH = os.path.join(
    ROOT, 'test', 'testfiles_for_unittests', 'core_linux64.elf')


class RuntimeSectionTest(unittest.TestCase):
    def setUp(self):
        self.elf = ELFFile.load_from_path(ELF_PATH)

    def tearDown(self):
        self.elf.close()

    def test_nobits_has_size_but_no_file_bytes(self):
        section = self.elf.get_section_by_name('.bss')
        self.assertTrue(section.is_nobits)
        self.assertFalse(section.has_file_data)
        self.assertEqual(section['sh_size'], 0x10)
        self.assertEqual(section['sh_addr'], 0x601020)
        self.assertEqual(section.file_data(), b'')
        # Historical API keeps its zero-filled placeholder.
        self.assertEqual(section.data(), bytes(0x10))

    def test_segment_runtime_only_tail_matches_static_segment_facts(self):
        tails = list(self.elf.iter_runtime_only_ranges())
        self.assertTrue(any(
            tail.address <= 0x601020 < tail.end for tail in tails))
        load = next(segment for segment in self.elf.iter_segments('PT_LOAD')
                    if segment['p_vaddr'] <= 0x601020 <
                    segment['p_vaddr'] + segment['p_memsz'])
        self.assertEqual(load.memory_range().end,
                         load['p_vaddr'] + load['p_memsz'])
        self.assertEqual(load.file_range().size, load['p_filesz'])

    def test_core_bytes_are_runtime_evidence(self):
        section = self.elf.get_section_by_name('.bss')
        with RuntimeMemory.from_core(
                CORE_PATH, load_time=100.0, captured_at=50.0) as memory:
            data = section.data(memory)
            self.assertIsNotNone(data)
            self.assertEqual(len(data), section['sh_size'])
            self.assertEqual(data, memory.read(section['sh_addr'],
                                               section['sh_size']))

            evidence = section.evidence(memory)
            self.assertTrue(evidence.file_backed is False)
            self.assertTrue(evidence.runtime_complete)
            self.assertEqual(evidence.to_dict()['source'], 'runtime')
            self.assertEqual(evidence.first_touch, 100.0)

    def test_observed_zero_is_not_unobserved(self):
        base = 0x5000
        memory = RuntimeMemory.from_mapping({base: b'\x00\x00\x00\x00'})
        observed = memory.read_partial(base, 4)
        self.assertTrue(observed.complete)
        self.assertEqual(observed.data, b'\x00\x00\x00\x00')

        hole = memory.read_partial(base + 4, 4)
        self.assertFalse(hole.complete)
        self.assertIsNone(hole.data)
        self.assertEqual(hole.unobserved,
                         [MemoryRange(base + 4, 4)])

    def test_partial_read_preserves_observed_piece(self):
        base = 0x6000
        memory = RuntimeMemory.from_mapping({base: b'\x11\x22'})
        result = memory.read_partial(base - 1, 4)
        self.assertFalse(result.complete)
        self.assertIsNone(result.data)
        self.assertEqual([(piece.address, piece.data) for piece in result.observed],
                         [(base, b'\x11\x22')])
        self.assertEqual([(gap.address, gap.size) for gap in result.unobserved],
                         [(base - 1, 1), (base + 2, 1)])

    def test_runtime_overlay_for_file_backed_section(self):
        section = self.elf.get_section_by_name('.data')
        self.assertTrue(section.has_file_data)
        original = section.data()
        address = section['sh_addr']
        memory = RuntimeMemory.from_mapping({address + 1: b'\xaa\xbb'})
        overlaid = section.data(memory)
        self.assertEqual(overlaid[0], original[0])
        self.assertEqual(overlaid[1:3], b'\xaa\xbb')
        self.assertEqual(overlaid[3:], original[3:])

    def test_section_evidence_keeps_static_size_and_offset(self):
        section = self.elf.get_section_by_name('.bss')
        memory = RuntimeMemory.from_mapping({0x602000: b'\x00'})
        evidence = evidence_for(self.elf, section, memory)
        report = evidence.to_dict()
        self.assertEqual(report['size'], section['sh_size'])
        self.assertEqual(report['address'], hex(section['sh_addr']))
        self.assertEqual(report['file']['offset'], section['sh_offset'])
        self.assertFalse(report['file']['present'])
        self.assertEqual(report['source'], 'unobserved')
        self.assertEqual(report['runtime']['unobserved'],
                         [{'address': hex(section['sh_addr']), 'size': 0x10}])


class FirstTouchTest(unittest.TestCase):
    def test_first_touch_is_not_before_load(self):
        memory = RuntimeMemory.from_mapping(
            {0x1000: b'abcd'}, load_time=100.0, captured_at=50.0)
        self.assertEqual(memory.first_touch(0x1000, 4), 100.0)
        self.assertEqual(memory.first_touch(0x1000, 4), 100.0)

    def test_repeated_reads_do_not_move_first_touch(self):
        region = MemoryRegion(0x2000, 4, data=b'abcd')
        memory = RuntimeMemory([region], load_time=100.0)
        # A read timestamp before the load is clamped to load_time.
        self.assertEqual(memory.read(0x2000, 4), b'abcd')
        first = memory.first_touch(0x2000, 4)
        self.assertGreaterEqual(first, 100.0)
        self.assertEqual(memory.read(0x2000, 4), b'abcd')
        self.assertEqual(memory.first_touch(0x2000, 4), first)

    def test_reused_window_keeps_first_touch(self):
        memory = RuntimeMemory.from_mapping({0x3000: b'ab'}, load_time=10.0)
        window = WatchWindow([(0x3000, 2, 'x')], memory=memory)
        first = window.observe(memory, at=50.0)
        second = window.observe(memory, at=500.0)
        self.assertEqual(second.records[0]['first_touch'],
                         first.records[0]['first_touch'])
        self.assertGreaterEqual(first.records[0]['first_touch'], 10.0)


class RunSeparationTest(unittest.TestCase):
    def test_two_runs_keep_their_own_values(self):
        elf = ELFFile.load_from_path(ELF_PATH)
        self.addCleanup(elf.close)
        address = elf.get_section_by_name('.bss')['sh_addr']
        run1 = RuntimeMemory.from_mapping({address: b'\x00\x00'}, name='run1')
        run2 = RuntimeMemory.from_mapping({address: b'\x12\x34'}, name='run2')

        one = WatchWindow([(address, 2, 'record')], elf=elf,
                          memory=run1, run_id='run1').observe(at=10.0)
        two = WatchWindow([(address, 2, 'record')], elf=elf,
                          memory=run2, run_id='run2').observe(at=20.0)
        self.assertEqual(one.records[0]['value'], '0000')
        self.assertEqual(two.records[0]['value'], '1234')
        self.assertEqual(one.run_id, 'run1')
        self.assertEqual(two.run_id, 'run2')

    def test_one_run_can_hold_early_and_late_samples(self):
        elf = ELFFile.load_from_path(ELF_PATH)
        self.addCleanup(elf.close)
        address = elf.get_section_by_name('.bss')['sh_addr']
        early = RuntimeMemory.from_mapping(
            {address: b'\x00\x00'}, load_time=100.0, captured_at=100.0)
        late = RuntimeMemory.from_mapping(
            {address: b'\x00\x09'}, load_time=100.0, captured_at=300.0)
        run = RuntimeRun('cold-1', elf, early, 100.0)
        first = run.observe([(address, 2, 'record')], at=100.0)
        # The same cold boot can be observed again with a later snapshot; the
        # observations stay grouped under one run.
        run.memory = late
        second = run.observe([(address, 2, 'record')], at=300.0)
        self.assertIs(run.samples[0], first)
        self.assertIs(run.samples[1], second)
        self.assertEqual(first.records[0]['value'], '0000')
        self.assertEqual(second.records[0]['value'], '0009')
        self.assertEqual(second.records[0]['first_touch'],
                         first.records[0]['first_touch'])
        self.assertEqual(len(run.to_dict()['samples']), 2)


class ReportBudgetTest(unittest.TestCase):
    def test_eighty_probes_fit_in_one_mib(self):
        elf = ELFFile.load_from_path(ELF_PATH)
        self.addCleanup(elf.close)
        address = elf.get_section_by_name('.bss')['sh_addr']
        points = [(address + index % 16, 1, f'p{index}') for index in range(80)]
        memory = RuntimeMemory.from_mapping(
            {address: bytes(range(16))}, load_time=1.0, captured_at=1.0)
        observation = WatchWindow(points, elf=elf, memory=memory,
                                  run_id='cold').observe(at=2.0)
        text = json.dumps(observation.to_dict(), separators=(',', ':'))
        self.assertLess(len(text.encode('utf-8')), 1024 * 1024)
        self.assertEqual(len(observation.records), 80)

    def test_cli_keeps_runs_separate_and_holes_null(self):
        probe = f'{hex(0x601020 + 0x1000)}:4@gap'
        command = [
            sys.executable,
            os.path.join(ROOT, 'scripts', 'runtime_report.py'),
            '--elf', ELF_PATH,
            '--run', f'run1={CORE_PATH}',
            '--run', f'run2={CORE_PATH}',
            '--section', '.bss',
            '--probe', '.bss:0:4@early',
            '--probe', probe,
            '--max-output-bytes', str(1024 * 1024),
        ]
        completed = subprocess.run(
            command, cwd=ROOT, check=True, capture_output=True, text=True)
        report = json.loads(completed.stdout)
        self.assertEqual([run['id'] for run in report['runs']],
                         ['run1', 'run2'])
        for run in report['runs']:
            records = run['samples'][0]['records']
            self.assertEqual(records[0]['source'], 'runtime')
            self.assertEqual(len(records[0]['value']), 8)
            self.assertIsNone(records[1]['value'])
            self.assertFalse(records[1]['observed'])
            self.assertEqual(records[1]['source'], 'unobserved')
        self.assertEqual(report['summary']['runs'], 2)
        self.assertGreater(report['summary']['observed'], 0)
        self.assertGreater(report['summary']['unobserved'], 0)

    def test_readelf_core_dump_uses_runtime_bytes(self):
        command = [
            sys.executable,
            os.path.join(ROOT, 'scripts', 'readelf.py'),
            '-x', '.bss',
            '--core', CORE_PATH,
            ELF_PATH,
        ]
        completed = subprocess.run(
            command, cwd=ROOT, check=True, capture_output=True, text=True)
        self.assertIn('40e73c59', completed.stdout)
        self.assertNotIn('has no data to dump', completed.stdout)

        static = subprocess.run(
            [sys.executable, os.path.join(ROOT, 'scripts', 'readelf.py'),
             '-x', '.bss', ELF_PATH],
            cwd=ROOT, check=True, capture_output=True, text=True)
        self.assertIn('has no data to dump', static.stdout)

    def test_coverage_does_not_read_stream_data(self):
        stream = Mock()
        stream.read.side_effect = AssertionError('must not read during coverage')
        memory = RuntimeMemory([MemoryRegion(0x1000, 0x100, stream=stream)])
        observed, unobserved = memory.coverage(0x1000, 0x100)
        self.assertEqual(observed, [MemoryRange(0x1000, 0x100)])
        self.assertEqual(unobserved, [])
        stream.read.assert_not_called()

    def test_json_snapshot_keeps_missing_ranges_missing(self):
        memory = RuntimeMemory.from_json({
            'regions': [
                {'address': '0x1000', 'data': '00ff'},
            ],
        })
        self.assertEqual(memory.read(0x1000, 2), b'\x00\xff')
        self.assertIsNone(memory.read(0x1002, 1))

    def test_report_groups_multiple_snapshots_under_one_run(self):
        from elftools.elf.runtime_report import build_report
        elf = ELFFile.load_from_path(ELF_PATH)
        self.addCleanup(elf.close)
        address = elf.get_section_by_name('.bss')['sh_addr']
        early = RuntimeMemory.from_mapping(
            {address: bytes(4)}, load_time=10.0, captured_at=10.0)
        late = RuntimeMemory.from_mapping(
            {address: b'\x01\x02\x03\x04'}, load_time=10.0,
            captured_at=20.0)
        report = build_report(
            elf, {'boot1': [early, late]}, ['.bss:0:4@record'],
            sections=['.bss'], sample_times={'boot1': [10.0, 20.0]})
        self.assertEqual(len(report['runs']), 1)
        samples = report['runs'][0]['samples']
        self.assertEqual([sample['records'][0]['value'] for sample in samples],
                         ['00000000', '01020304'])
        self.assertEqual(samples[0]['records'][0]['first_touch'],
                         samples[1]['records'][0]['first_touch'])


def evidence_for(elf, section, memory):
    return section_evidence(elf, section, memory)


if __name__ == '__main__':
    unittest.main()

