#!/usr/bin/env python
#-------------------------------------------------------------------------------
# locvalue demo: reconstruct one variable at one debugger stop from a sparse
# register/stack snapshot and report exactly which bits are provable.
#
# The snapshot is supplied as JSON so the same code path works against a
# GDB/MI or LLDB driver that only collects the active registers and stack
# window. Example snapshot file:
#
# {
#   "registers": {"0": 2684354561, "5": 2952790018, "3": 12},
#   "memory": {"140737488347136": "0102030405060708"},
#   "frame_base": 140737488347160,
#   "program_counter": 32
# }
#
# Memory keys are base addresses; values are hex byte strings. No full process
# image is ever read.
#
# This code is in the public domain.
#-------------------------------------------------------------------------------
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from elftools.elf.elffile import ELFFile

from locvalue.engine import DictSnapshot, LimitExceeded, LocationEvaluator
from locvalue.model import ObservationStatus
from locvalue.variables import VariableResolver


def _load_snapshot(payload: dict) -> tuple[DictSnapshot, int]:
    registers = {int(number): int(value)
                 for number, value in payload.get('registers', {}).items()}
    memory = {int(address): bytes.fromhex(hex_blob)
              for address, hex_blob in payload.get('memory', {}).items()}
    snapshot = DictSnapshot(
        registers=registers,
        memory_segments=memory,
        frame_base_value=payload.get('frame_base'),
        cfa_value=payload.get('cfa'),
    )
    return snapshot, int(payload['program_counter'])


def _print_report(report) -> None:
    print(report.provenance_summary())
    print(f'  object size : {report.object_size} bytes')
    print(f'  proven bits : {report.observed_bits}/{report.total_bits} '
          f'({report.observed_bits * 100 // max(1, report.total_bits)}%)')
    print(f'  expression  : {report.expression_text}')
    print(f'  raw bytes   : {report.raw_expression.hex() or "<none>"}')
    if report.note:
        print(f'  note        : {report.note}')
    if report.members:
        print('  members:')
        for member in report.members:
            print(f'    - {member.name:<8} {member.observed_bits:>3}/'
                  f'{member.total_bits:<3} bits  '
                  f'status={member.status.value:<16} '
                  f'value={member.value_bytes.hex()} '
                  f'mask={member.observed_mask.hex()}')
    print('  pieces:')
    for piece in report.pieces:
        ev = piece.evidence
        print(f'    - piece {piece.piece_index}: '
              f'{ev.kind.value:<8} {ev.observed_bits}/{ev.bit_size} bits '
              f'{ev.status.value}'
              + (f' ({ev.detail})' if ev.detail else ''))


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('elf', help='ELF file with DWARF debug info')
    parser.add_argument('variable', help='source variable name')
    parser.add_argument('snapshot', help='JSON stop snapshot')
    parser.add_argument('--max-object-size', type=int, default=4096)
    args = parser.parse_args()

    with open(args.snapshot, 'rb') as handle:
        payload = json.load(handle)
    snapshot, program_counter = _load_snapshot(payload)

    with open(args.elf, 'rb') as stream:
        elf = ELFFile(stream)
        if not elf.has_dwarf_info():
            print('error: ELF file has no DWARF info', file=sys.stderr)
            return 2
        dwarfinfo = elf.get_dwarf_info()
        evaluator = LocationEvaluator(
            little_endian=dwarfinfo.config.little_endian,
            address_size=dwarfinfo.config.default_address_size,
            machine_arch=elf.get_machine_arch(),
            max_object_size=args.max_object_size,
        )
        resolver = VariableResolver(dwarfinfo, elf.get_machine_arch(),
                                    evaluator)
        try:
            report = resolver.reconstruct(
                args.variable, program_counter, snapshot)
        except LimitExceeded as exc:
            print(f'error: {exc}', file=sys.stderr)
            return 3
        _print_report(report)
        return 0 if report.status is ObservationStatus.OBSERVED else 1


if __name__ == '__main__':
    raise SystemExit(main())
