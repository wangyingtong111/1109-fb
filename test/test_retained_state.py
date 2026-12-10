"""Tests for soft-reboot retained-state diagnostics."""

import io
import unittest

from elftools.elf.retained import (
    DEFAULT_MAX_RECORD_BYTES,
    AddressRange,
    BootPhase,
    BudgetError,
    ObservationTrace,
    RecordTooLargeError,
    RetainedPolicy,
    TraceError,
    TraceEvent,
    analyze_retained_state,
    load_trace,
)


ELF = 'test/testfiles_for_unittests/sample_exe64.elf'
BSS = 0x601020
BSS_SECOND = 0x601024
DATA = 0x601008


class TestRetainedState(unittest.TestCase):
    def test_retained_proof_requires_both_sides_and_policy(self):
        trace = {
            'retained': [
                {'address': BSS, 'size': 4, 'label': 'explicit-retained'},
            ],
            'baseline_seconds': 1.0,
            'observed_seconds': 1.5,
            'events': [
                {'type': 'boot', 'seq': 0, 'boot': 'cold'},
                {'type': 'sample', 'seq': 1, 'address': BSS,
                 'data': 'deadbeef'},
                {'type': 'reset', 'seq': 2, 'boot': 'warm'},
                {'type': 'sample', 'seq': 3, 'address': BSS,
                 'data': 'deadbeef'},
                {'type': 'sample', 'seq': 4, 'address': BSS_SECOND,
                 'data': 'cafebabe'},
                {'type': 'init', 'seq': 5, 'address': BSS_SECOND,
                 'size': 4, 'reason': 'normal'},
                {'type': 'sample', 'seq': 6, 'address': BSS_SECOND,
                 'data': 'cafebabe'},
            ],
        }
        report = analyze_retained_state(ELF, trace, elf_name='board.elf')

        self.assertEqual(len(report.retained), 1)
        self.assertEqual(report.retained[0].range, AddressRange(BSS, BSS + 4))
        self.assertEqual(
            report.retained[0].policy, 'explicit-retained')
        self.assertEqual(report.retained[0].before_seq, 1)
        self.assertEqual(report.retained[0].after_seq, 3)
        statuses = {item.seq: item.status for item in report.observations}
        self.assertEqual(statuses[3], 'retained-across-reset')
        self.assertEqual(statuses[4], 'first-observation')
        self.assertEqual(statuses[6], 'current-after-reinit')
        self.assertEqual(report.budget.overhead_ok, True)
        self.assertEqual(report.budget.overhead_fraction, 0.5)
        self.assertNotIn(
            'no complete reboot transition', '\n'.join(report.warnings))

    def test_reinitialization_breaks_same_phase_repeat(self):
        trace = {
            'retained': [{'address': BSS_SECOND, 'size': 4}],
            'events': [
                {'type': 'boot', 'seq': 0, 'boot': 'cold'},
                {'type': 'sample', 'seq': 1, 'address': BSS_SECOND,
                 'data': '01020304'},
                {'type': 'reset', 'seq': 2, 'boot': 'warm'},
                {'type': 'sample', 'seq': 3, 'address': BSS_SECOND,
                 'data': '01020304'},
                {'type': 'init', 'seq': 4, 'address': BSS_SECOND,
                 'data': '01020304', 'reason': 'reinit'},
                {'type': 'sample', 'seq': 5, 'address': BSS_SECOND,
                 'data': '01020304'},
            ],
        }
        report = analyze_retained_state(ELF, trace)

        self.assertEqual(report.same_phase_repeats, [])
        statuses = {item.seq: item.status for item in report.observations}
        self.assertEqual(statuses[3], 'retained-across-reset')
        self.assertEqual(statuses[5], 'current-after-reinit')
        self.assertEqual(len(report.retained), 1)
        self.assertEqual(report.retained[0].after_seq, 3)

    def test_without_init_same_value_is_not_called_current(self):
        trace = {
            'events': [
                {'type': 'boot', 'seq': 0, 'boot': 'cold'},
                {'type': 'observe', 'seq': 1, 'address': BSS_SECOND,
                 'data': '01020304'},
                {'type': 'reset', 'seq': 2, 'boot': 'warm'},
                {'type': 'read', 'seq': 3, 'address': BSS_SECOND,
                 'data': '01020304'},
            ],
        }
        report = analyze_retained_state(ELF, trace)

        self.assertEqual(report.retained, [])
        statuses = {item.seq: item.status for item in report.observations}
        self.assertEqual(
            statuses[3], 'prior-value-not-reinitialized')
        self.assertTrue(any(
            'no range met all retained-state requirements' in warning
            for warning in report.warnings
        ))

    def test_boot_orders_do_not_hide_stale_previous_value(self):
        trace = {
            'events': [
                {'type': 'boot', 'seq': 0, 'boot': 'cold',
                 'order': ['bss', 'noinit']},
                {'type': 'sample', 'seq': 1, 'address': BSS_SECOND,
                 'data': '01020304'},
                {'type': 'reset', 'seq': 2, 'boot': 'first-order',
                 'order': ['bss', 'noinit']},
                {'type': 'init', 'seq': 3, 'address': BSS_SECOND,
                 'size': 4, 'reason': 'normal'},
                {'type': 'sample', 'seq': 4, 'address': BSS_SECOND,
                 'data': '01020304'},
                {'type': 'reset', 'seq': 5, 'boot': 'second-order',
                 'order': ['noinit', 'bss']},
                {'type': 'sample', 'seq': 6, 'address': BSS_SECOND,
                 'data': '01020304'},
            ],
        }
        report = analyze_retained_state(ELF, trace)

        statuses = {item.seq: item.status for item in report.observations}
        self.assertEqual(statuses[4], 'current-after-reinit')
        self.assertEqual(
            statuses[6], 'prior-value-not-reinitialized')
        self.assertEqual(
            [phase.order for phase in report.phases],
            [('bss', 'noinit'), ('bss', 'noinit'), ('noinit', 'bss')],
        )

    def test_reset_can_declare_reinitialized_ranges(self):
        trace = {
            'events': [
                {'type': 'boot', 'seq': 0, 'boot': 'cold'},
                {'type': 'sample', 'seq': 1, 'address': BSS_SECOND,
                 'data': '01020304'},
                {'type': 'reset', 'seq': 2, 'boot': 'warm',
                 'reinitialized': [
                     {'address': BSS_SECOND, 'size': 4, 'label': 'normal'},
                 ]},
                {'type': 'sample', 'seq': 3, 'address': BSS_SECOND,
                 'data': '01020304'},
            ],
        }
        report = analyze_retained_state(ELF, trace)

        self.assertEqual(report.retained, [])
        statuses = {item.seq: item.status for item in report.observations}
        self.assertEqual(statuses[3], 'current-after-reinit')
        self.assertEqual(len(report.changes), 1)
        self.assertEqual(report.changes[0].effect, 'declared-only')
        self.assertEqual(report.changes[0].reason, 'reset')

    def test_single_observation_does_not_confirm_reboot(self):
        trace = {
            'events': [
                {'type': 'boot', 'seq': 0, 'boot': 'cold'},
                {'type': 'reset', 'seq': 1, 'boot': 'warm'},
                {'type': 'sample', 'seq': 2, 'address': BSS,
                 'data': 'aabbccdd'},
            ],
        }
        report = analyze_retained_state(ELF, trace)

        self.assertEqual(report.retained, [])
        self.assertEqual(report.cross_phase, [])
        self.assertTrue(any(
            'no complete reboot transition was confirmed' in warning
            for warning in report.warnings
        ))
        self.assertTrue(any(
            item.name == '.bss' and item.evidence == 'no-static-initial-value'
            for item in report.unobserved
        ))

    def test_full_addresses_keep_low_bit_collisions_apart(self):
        trace = {
            'retained': [
                {'address': 0x100020, 'size': 4},
                {'address': 0x200020, 'size': 4},
            ],
            'events': [
                {'type': 'boot', 'seq': 0, 'boot': 'cold'},
                {'type': 'sample', 'seq': 1, 'address': 0x100020,
                 'data': '11223344'},
                {'type': 'sample', 'seq': 2, 'address': 0x200020,
                 'data': '11223344'},
            ],
        }
        report = analyze_retained_state(ELF, trace, low_address_bits=16)

        self.assertEqual(report.cross_phase, [])
        self.assertEqual(report.retained, [])
        self.assertEqual(len(report.low_bit_collisions), 1)
        self.assertEqual(
            report.low_bit_collisions[0].addresses,
            (0x100020, 0x200020),
        )
        text = report.format_text()
        self.assertIn('0x0000000000100020', text)
        self.assertIn('0x0000000000200020', text)
        self.assertIn('low16=0x20', text)

    def test_short_report_separates_switch_from_same_read(self):
        trace = {
            'retained': [
                {'address': 0x100020, 'size': 4},
                {'address': 0x200020, 'size': 4},
            ],
            'events': [
                {'type': 'boot', 'seq': 0, 'boot': 'cold'},
                {'type': 'sample', 'seq': 1, 'address': 0x100020,
                 'data': '11223344'},
                {'type': 'sample', 'seq': 2, 'address': 0x200020,
                 'data': '55667788'},
                {'type': 'sample', 'seq': 3, 'address': 0x200020,
                 'data': '55667788'},
                {'type': 'reset', 'seq': 4, 'boot': 'warm'},
                {'type': 'sample', 'seq': 5, 'address': 0x100020,
                 'data': '11223344'},
            ],
        }
        report = analyze_retained_state(ELF, trace)
        text = report.format_text()

        self.assertEqual(len(report.cross_phase), 1)
        self.assertEqual(report.cross_phase[0].range,
                         AddressRange(0x100020, 0x100024))
        self.assertEqual(len(report.same_phase_repeats), 1)
        self.assertEqual(report.same_phase_repeats[0].range,
                         AddressRange(0x200020, 0x200024))
        self.assertIn('0x0000000000100020', text)
        self.assertIn('cold#1 -> warm#5 switch', text)
        self.assertIn('0x0000000000200020..0x0000000000200024 '
                      'cold #2..#3', text)

    def test_partial_capture_marks_only_the_gap_unobserved(self):
        trace = {
            'events': [
                {'type': 'boot', 'seq': 0, 'boot': 'cold'},
                {'type': 'sample', 'seq': 1, 'address': BSS,
                 'data': '01020304'},
            ],
        }
        report = analyze_retained_state(ELF, trace)

        bss = [item for item in report.unobserved if item.name == '.bss']
        self.assertEqual(len(bss), 1)
        self.assertEqual(bss[0].range, AddressRange(BSS_SECOND, BSS + 0x10))
        data = [item for item in report.file_only if item.name == '.data']
        self.assertEqual(len(data), 1)
        self.assertEqual(data[0].range, AddressRange(DATA, DATA + 0x14))

    def test_runtime_write_is_not_file_only_evidence(self):
        trace = {
            'events': [
                {'type': 'boot', 'seq': 0, 'boot': 'cold'},
                {'type': 'write', 'seq': 1, 'address': DATA,
                 'data': '01020304'},
            ],
        }
        report = analyze_retained_state(ELF, trace)

        self.assertFalse(any(
            item.name == '.data' for item in report.file_only
        ))
        data_gaps = [item for item in report.unobserved if item.name == '.data']
        self.assertEqual(len(data_gaps), 1)
        self.assertEqual(
            data_gaps[0].range, AddressRange(DATA + 4, DATA + 0x14))

    def test_record_limit_is_a_hard_one_mib(self):
        phase = BootPhase('cold', 0, 1)
        event = TraceEvent(
            kind='sample',
            seq=2,
            time_ns=2,
            phase='cold',
            address=BSS,
            data=b'x' * (DEFAULT_MAX_RECORD_BYTES + 1),
            size=DEFAULT_MAX_RECORD_BYTES + 1,
        )
        trace = ObservationTrace(events=[event], phases=[phase])
        with self.assertRaises(RecordTooLargeError):
            analyze_retained_state(ELF, trace)
        with self.assertRaises(BudgetError):
            analyze_retained_state(
                ELF, trace, max_record_bytes=DEFAULT_MAX_RECORD_BYTES + 1)

    def test_declared_range_is_not_a_captured_record(self):
        trace = {
            'events': [
                {'type': 'boot', 'seq': 0, 'boot': 'cold'},
                {'type': 'reset', 'seq': 1, 'boot': 'warm',
                 'reinitialized': [
                     {'address': BSS, 'size': DEFAULT_MAX_RECORD_BYTES + 1},
                 ]},
                {'type': 'sample', 'seq': 2, 'address': BSS,
                 'data': '01020304'},
            ],
        }
        report = analyze_retained_state(ELF, trace)

        self.assertEqual(report.budget.largest_record_bytes, 4)
        self.assertEqual(report.changes[0].range.size,
                         DEFAULT_MAX_RECORD_BYTES + 1)

    def test_overhead_over_baseline_is_reported(self):
        trace = {
            'baseline_seconds': 1.0,
            'observed_seconds': 2.01,
            'events': [
                {'type': 'boot', 'seq': 0, 'boot': 'cold'},
                {'type': 'sample', 'seq': 1, 'address': BSS,
                 'data': '01020304'},
            ],
        }
        report = analyze_retained_state(ELF, trace)

        self.assertEqual(report.budget.overhead_ok, False)
        self.assertGreater(report.budget.overhead_fraction or 0, 1.0)
        self.assertTrue(any(
            'overhead exceeds' in warning for warning in report.warnings))

    def test_trace_loader_accepts_jsonl_and_rejects_bad_size(self):
        source = io.StringIO(
            '{"type":"boot","seq":0,"boot":"cold"}\n'
            '{"type":"sample","seq":1,"address":"0x1000",'
            '"data":"AQID","encoding":"base64"}\n'
        )
        trace = load_trace(source)

        self.assertEqual(trace.events[1].data, b'\x01\x02\x03')
        with self.assertRaises(TraceError):
            load_trace(io.StringIO(
                '{"events":[{"type":"sample","seq":1,'
                '"address":4096,"size":2,"data":"0102"},'
                '{"type":"sample","seq":2,"address":4098,'
                '"size":2,"data":"01"}]}'
            ))

    def test_retained_section_name_can_declare_policy(self):
        trace = {
            'events': [
                {'type': 'boot', 'seq': 0, 'boot': 'cold'},
                {'type': 'sample', 'seq': 1, 'address': BSS,
                 'data': '01020304'},
                {'type': 'reset', 'seq': 2, 'boot': 'warm'},
                {'type': 'sample', 'seq': 3, 'address': BSS,
                 'data': '01020304'},
            ],
        }
        report = analyze_retained_state(
            ELF, trace, retained_sections=['bss'])

        self.assertEqual(len(report.retained), 1)
        self.assertEqual(report.retained[0].policy, 'elf-section:.bss')


if __name__ == '__main__':
    unittest.main()
