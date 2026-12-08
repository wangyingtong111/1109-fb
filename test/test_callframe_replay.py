#-------------------------------------------------------------------------------
# elftools tests
#
# Eli Bendersky (eliben@gmail.com)
# This code is in the public domain
#-------------------------------------------------------------------------------
import gc
import unittest
import weakref
from io import BytesIO
from os.path import join

from elftools.dwarf.callframe import (
    CallFrameInfo,
    DecodedCallFrameTable,
    ReplayStatus,
    SampleMemory,
    UnwindReplay,
    replay_unwind,
)
from elftools.dwarf.structs import DWARFStructs
from elftools.elf.elffile import ELFFile


SPEC_D6_CFI = (
    # CIE
    b'\x20\x00\x00\x00'
    b'\xff\xff\xff\xff'
    b'\x03\x00\x04\x7c'
    b'\x08'
    b'\x0c\x07\x00'
    b'\x08\x00'
    b'\x07\x01'
    b'\x07\x02'
    b'\x07\x03'
    b'\x08\x04'
    b'\x08\x05'
    b'\x08\x06'
    b'\x08\x07'
    b'\x09\x08\x01'
    b'\x00'
    # FDE
    b'\x28\x00\x00\x00'
    b'\x00\x00\x00\x00'
    b'\x44\x33\x22\x11'
    b'\x54\x00\x00\x00'
    b'\x41'
    b'\x0e\x0c' b'\x41'
    b'\x88\x01' b'\x41'
    b'\x86\x02' b'\x41'
    b'\x0d\x06' b'\x41'
    b'\x84\x03' b'\x4b'
    b'\xc4' b'\x41'
    b'\xc6'
    b'\x0d\x07' b'\x41'
    b'\xc8' b'\x41'
    b'\x0e\x00'
    b'\x00\x00'
)


EXPRESSION_CFI = (
    # CIE
    (12).to_bytes(4, 'little') +
    b'\xff\xff\xff\xff'
    b'\x03\x00\x04\x7c'
    b'\x08'
    b'\x0c\x07\x08'
    # FDE
    + (22).to_bytes(4, 'little') +
    b'\x00\x00\x00\x00'
    b'\x00\x10\x00\x00'
    b'\x10\x00\x00\x00'
    b'\x0f\x03\x77\x00\x06'      # CFA = *(rsp)
    b'\x16\x08\x02\x77\x04'      # r8 = rsp + 4
)


class TestCallFrameReplay(unittest.TestCase):
    def _spec_cfi(self):
        structs = DWARFStructs(
            little_endian=True, dwarf_format=32, address_size=4)
        cfi = CallFrameInfo(
            BytesIO(SPEC_D6_CFI), len(SPEC_D6_CFI), 0, structs)
        return cfi

    def test_register_recovery_and_stack_recovery(self):
        cfi = self._spec_cfi()

        # Row at initial_location: CFA=r7+0, return address in r1.
        register_report = cfi.replay(
            pc=0x11223348,
            registers={7: 0x1000, 1: 0xdeadbeef},
            memory={})
        self.assertEqual(register_report.status, ReplayStatus.RECOVERED)
        self.assertEqual(register_report.return_address, 0xdeadbeef)
        self.assertTrue(register_report.from_register)
        self.assertFalse(register_report.from_stack)
        self.assertEqual(register_report.cfa, 0x1000 + 12)

        # The next row switches the same return-address register to CFA-4.
        stack_report = cfi.replay(
            pc=0x1122334c,
            registers={7: 0x1000},
            memory={0x1008: (0xcafebabe).to_bytes(4, 'little')})
        self.assertEqual(stack_report.status, ReplayStatus.RECOVERED)
        self.assertEqual(stack_report.return_address, 0xcafebabe)
        self.assertTrue(stack_report.from_stack)
        self.assertFalse(stack_report.from_register)
        self.assertEqual(stack_report.evidence['address'], 0x1008)
        self.assertEqual(
            stack_report.evidence['sample']['bytes'],
            (0xcafebabe).to_bytes(4, 'little'))

    def test_missing_sample_keeps_confirmed_fields(self):
        cfi = self._spec_cfi()
        report = cfi.replay(
            pc=0x1122334c,
            registers={7: 0x1000},
            memory={})

        self.assertEqual(report.status, ReplayStatus.MISSING_SAMPLE)
        self.assertTrue(report.missing_sample)
        self.assertFalse(report.no_unwind_rule)
        self.assertIsNone(report.return_address)
        self.assertIsNone(report.previous_frame)
        self.assertFalse(report.recovered)

        # Rule lookup still succeeded and is retained in the report.
        self.assertEqual(report.row_pc, 0x1122334c)
        self.assertEqual(report.cfa, 0x100c)
        self.assertEqual(report.cfa_rule.reg, 7)
        self.assertEqual(report.cfa_rule.offset, 12)
        self.assertEqual(report.return_address_rule.type, 'OFFSET')
        self.assertEqual(report.return_address_rule.arg, -4)
        self.assertEqual(
            report.evidence['address'], 0x1008,
            'the computed slot address is evidence, not a recovered pc')

    def test_missing_sample_is_distinct_from_no_rule(self):
        cfi = self._spec_cfi()
        no_rule = cfi.replay(pc=0x99999999, registers={}, memory={})
        self.assertEqual(no_rule.status, ReplayStatus.NO_UNWIND_RULE)
        self.assertTrue(no_rule.no_unwind_rule)
        self.assertFalse(no_rule.missing_sample)
        self.assertEqual(no_rule.missing, [])

    def test_load_bias_maps_to_same_original_location(self):
        cfi = self._spec_cfi()
        registers = {7: 0x1000, 1: 0x1234}
        one = cfi.replay(
            pc=0x11223348 + 0x10000000,
            registers=registers,
            load_bias=0x10000000)
        two = cfi.replay(
            pc=0x11223348 + 0x20000000,
            registers=registers,
            load_bias=0x20000000)
        self.assertNotEqual(one.pc, two.pc)
        self.assertEqual(one.module_pc, 0x11223348)
        self.assertEqual(two.module_pc, 0x11223348)
        self.assertEqual(one.row_pc, two.row_pc)
        self.assertEqual(one.return_address, two.return_address)

    def test_adjacent_rows_have_different_rule_evidence(self):
        test_dir = join('test', 'testfiles_for_readelf')
        with open(join(test_dir, 'cfi_register.o.elf'), 'rb') as f:
            elf = ELFFile(f)
            dwarf_info = elf.get_dwarf_info()
            before = replay_unwind(
                dwarf_info,
                {'pc': 0xa, 'registers': {7: 0x1000, 10: 0x111, 11: 0x222}},
                memory={0x1000: (0x1234).to_bytes(8, 'little')})
            after = replay_unwind(
                dwarf_info,
                {'pc': 0xb, 'registers': {7: 0x1000, 10: 0x111, 11: 0x222}},
                memory={0x1000: (0x1234).to_bytes(8, 'little')})

        self.assertEqual(before.row_pc, 0xa)
        self.assertEqual(after.row_pc, 0xb)
        self.assertEqual(before.row_rules[3]['recovery'], 'register')
        self.assertEqual(before.row_rules[3]['source_register'], 10)
        self.assertEqual(before.row_rules[6]['recovery'], 'register')
        self.assertEqual(before.row_rules[6]['source_register'], 11)
        self.assertNotIn(3, after.row_rules)
        self.assertNotIn(6, after.row_rules)
        self.assertEqual(before.return_address, after.return_address)

    def test_replay_reads_only_required_sample_bytes(self):
        cfi = self._spec_cfi()
        reads = []

        class RecordingMemory:
            def read(self, address, size):
                reads.append((address, size))
                return (0x1234).to_bytes(size, 'little')

        register_report = cfi.replay(
            pc=0x11223348,
            registers={7: 0x1000, 1: 0x1234},
            memory=RecordingMemory())
        self.assertEqual(reads, [])
        self.assertEqual(register_report.return_address, 0x1234)

        stack_report = cfi.replay(
            pc=0x1122334c,
            registers={7: 0x1000},
            memory=RecordingMemory())
        self.assertEqual(reads, [(0x1008, 4)])
        self.assertEqual(stack_report.return_address, 0x1234)

    def test_batch_replay_does_not_retain_context_or_sample(self):
        cfi = self._spec_cfi()
        replay = UnwindReplay(cfi)
        memory = SampleMemory({0x1008: (0x1234).to_bytes(4, 'little')})
        sample_ref = weakref.ref(memory)

        reports = []
        for index in range(200):
            context = {
                'pc': 0x11223348 if index % 2 else 0x1122334c,
                'registers': {7: 0x1000 + index, 1: index},
            }
            reports.append(replay.replay(context, memory))

        # Even while all reports are retained, they keep only the bytes they
        # used, not the sampler or the whole stack.
        del memory
        del context
        gc.collect()
        self.assertIsNone(sample_ref())
        self.assertEqual(len(reports), 200)

        # Repeated stops did not grow any replay-owned collection.
        self.assertEqual(len(replay._entries), 2)
        self.assertEqual(len(replay._index), 1)
        self.assertFalse(hasattr(replay, '_reports'))
        self.assertFalse(hasattr(replay, '_last_context'))

    def test_empty_row_lookup(self):
        table = DecodedCallFrameTable(table=[], reg_order=[])
        self.assertIsNone(table.row_for_pc(10))

    def test_register_names_are_accepted(self):
        cfi = self._spec_cfi()
        report = cfi.replay(
            pc=0x11223344,
            registers={'rsp': 0x1000, 'rdx': 0x1234},
            memory={})
        self.assertEqual(report.status, ReplayStatus.RECOVERED)
        self.assertEqual(report.cfa, 0x1000 + 0)
        self.assertEqual(report.return_address, 0x1234)

    def test_expression_cfa_and_value_expression(self):
        cfi = CallFrameInfo(
            BytesIO(EXPRESSION_CFI), len(EXPRESSION_CFI), 0,
            DWARFStructs(little_endian=True, dwarf_format=32, address_size=4))
        report = cfi.replay(
            pc=0x1000,
            registers={7: 0x2000},
            memory={0x2000: (0x3000).to_bytes(4, 'little')})
        self.assertEqual(report.status, ReplayStatus.RECOVERED)
        self.assertEqual(report.cfa, 0x3000)
        self.assertEqual(report.return_address, 0x2004)
        self.assertEqual(report.return_address_rule.type, 'VAL_EXPRESSION')
        self.assertEqual(report.evidence['recovery'], 'expression')

    def test_missing_cfa_sample_keeps_register_rule(self):
        cfi = CallFrameInfo(
            BytesIO(EXPRESSION_CFI), len(EXPRESSION_CFI), 0,
            DWARFStructs(little_endian=True, dwarf_format=32, address_size=4))
        report = cfi.replay(pc=0x1000, registers={7: 0x2000}, memory={})
        self.assertEqual(report.status, ReplayStatus.MISSING_SAMPLE)
        self.assertIsNone(report.return_address)
        self.assertEqual(report.row_pc, 0x1000)
        self.assertEqual(report.cfa_rule.expr, b'\x77\x00\x06')
        self.assertEqual(report.return_address_rule.type, 'VAL_EXPRESSION')
        self.assertIn(8, report.row_rules)
        self.assertEqual(report.missing[0]['role'], 'cfa')


if __name__ == '__main__':
    unittest.main()
