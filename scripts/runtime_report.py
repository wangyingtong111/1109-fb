#!/usr/bin/env python
#-------------------------------------------------------------------------------
# scripts/runtime_report.py
#
# Report static ELF facts and runtime-only section evidence.
#
# Runtime memory can come from a core dump or a raw gdb memory dump.  The
# report keeps observations from each cold boot separate and never fills an
# unobserved address with zeroes.
#
#-------------------------------------------------------------------------------
from __future__ import annotations

import argparse
import json
import os
import sys
from typing import Any

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from elftools.elf.elffile import ELFFile  # noqa: E402
from elftools.elf.runtime import (  # noqa: E402
    RuntimeMemory,
    WatchPoint,
    WatchWindow,
)
from elftools.elf.sections import Section  # noqa: E402


DEFAULT_MAX_OUTPUT = 1024 * 1024 - 1


def parse_int(value: str) -> int:
    try:
        return int(value, 0)
    except ValueError:
        return int(value, 16)


def looks_like_int(value: str) -> bool:
    try:
        parse_int(value)
    except ValueError:
        return False
    return True


def parse_probe(
    spec: str,
    elf: ELFFile,
    *,
    default_size: int = 1,
) -> WatchPoint:
    """Parse ADDRESS[:SIZE][@NAME] or SECTION:OFFSET[:SIZE][@NAME]."""
    body = spec
    name = None
    if '@' in body:
        body, name = body.rsplit('@', 1)

    fields = body.split(':')
    if not fields:
        raise ValueError(f'invalid probe: {spec!r}')

    if looks_like_int(fields[0]):
        address = parse_int(fields[0])
        size = parse_int(fields[1]) if len(fields) > 1 else default_size
    else:
        if len(fields) < 2:
            raise ValueError(f'probe {spec!r} needs a section offset')
        section_name = fields[0]
        section = elf.get_section_by_name(section_name)
        if section is None:
            raise ValueError(f'no such section: {section_name!r}')
        offset = parse_int(fields[1])
        size = parse_int(fields[2]) if len(fields) > 2 else default_size
        address = section['sh_addr'] + offset
        return WatchPoint(address, size, name, section_name, offset)

    return WatchPoint(address, size, name)


def parse_probe_file(path: str, elf: ELFFile) -> list[WatchPoint]:
    points: list[WatchPoint] = []
    with open(path, encoding='utf-8') as stream:
        for lineno, line in enumerate(stream, 1):
            line = line.split('#', 1)[0].strip()
            if not line:
                continue
            fields = line.replace(',', ' ').split()
            if not looks_like_int(fields[0]):
                if len(fields) < 2:
                    raise ValueError(
                        f'{path}:{lineno}: section probe needs an offset')
                spec = f'{fields[0]}:{fields[1]}'
                name_index = 2
                if len(fields) >= 3 and looks_like_int(fields[2]):
                    spec += f':{fields[2]}'
                    name_index = 3
                if len(fields) > name_index:
                    spec += f'@{fields[name_index]}'
            else:
                spec = fields[0]
                if len(fields) >= 2 and looks_like_int(fields[1]):
                    spec += f':{fields[1]}'
                    if len(fields) >= 3:
                        spec += f'@{fields[2]}'
                elif len(fields) >= 2:
                    spec += f'@{fields[1]}'
            try:
                points.append(parse_probe(spec, elf))
            except ValueError as error:
                raise ValueError(f'{path}:{lineno}: {error}') from error
    return points


def split_run_spec(spec: str) -> tuple[str, str, int | None]:
    if '=' not in spec:
        raise ValueError(
            f'run {spec!r} must have the form ID=PATH or ID=PATH@ADDRESS')
    run_id, path = spec.split('=', 1)
    run_id = run_id.strip()
    if not run_id:
        raise ValueError('run id cannot be empty')

    address = None
    head, separator, tail = path.rpartition('@')
    if separator and head and looks_like_int(tail):
        address = parse_int(tail)
        path = head
    return run_id, path, address


def parse_id_value(spec: str) -> tuple[str, float]:
    if '=' not in spec:
        raise ValueError(f'{spec!r} must have the form ID=VALUE')
    key, value = spec.split('=', 1)
    return key.strip(), float(value)


def is_elf(path: str) -> bool:
    try:
        with open(path, 'rb') as stream:
            return stream.read(4) == b'\x7fELF'
    except OSError:
        return False


def load_run_memory(
    run_id: str,
    path: str,
    address: int | None,
    *,
    load_time: float | None,
    captured_at: float | None,
) -> RuntimeMemory:
    if path.lower().endswith('.json'):
        return RuntimeMemory.from_json(
            path, load_time=load_time, captured_at=captured_at, name=run_id)
    if is_elf(path):
        return RuntimeMemory.from_core(
            path, load_time=load_time, captured_at=captured_at, name=run_id)
    if address is None:
        raise ValueError(
            f'run {run_id!r} points at a raw dump; append @ADDRESS to the path')
    return RuntimeMemory.from_raw(
        path, address, load_time=load_time, captured_at=captured_at,
        source=f'raw:{os.path.basename(path)}', name=run_id)


def selected_sections(elf: ELFFile, names: list[str], all_sections: bool,
                      no_sections: bool) -> list[Section]:
    if no_sections:
        return []
    if names:
        result = []
        for name in names:
            section = elf.get_section_by_name(name)
            if section is None:
                raise ValueError(f'no such section: {name!r}')
            result.append(section)
        return result
    if all_sections:
        return list(elf.iter_sections())
    return [section for section in elf.iter_sections()
            if section['sh_type'] == 'SHT_NOBITS']


def section_record(section: Section, memory: RuntimeMemory | None,
                   *, include_file_data: bool = False) -> dict[str, Any]:
    record: dict[str, Any] = {
        'name': section.name,
        'type': section['sh_type'],
        'address': hex(section['sh_addr']),
        'address_int': section['sh_addr'],
        'size': section.data_size,
        'size_hex': hex(section.data_size),
        'sh_addr': hex(section['sh_addr']),
        'sh_size': section['sh_size'],
        'sh_offset': section['sh_offset'],
        'sh_type': section['sh_type'],
        'file': {
            'present': section.has_file_data,
            'offset': section['sh_offset'],
            'size': section['sh_size'],
        },
    }
    if memory is not None and section.data_size:
        observed, unobserved = memory.coverage(
            section['sh_addr'], section.data_size)
        record['runtime'] = {
            'complete': not unobserved,
            'observed_ranges': [item.to_dict() for item in observed],
            'unobserved_ranges': [item.to_dict() for item in unobserved],
        }
        if section.has_file_data:
            record['source'] = 'runtime' if not unobserved else (
                'mixed' if observed else 'file')
        else:
            if not unobserved:
                record['source'] = 'runtime'
            elif observed:
                record['source'] = 'mixed'
            else:
                record['source'] = 'unobserved'
    elif section.has_file_data:
        record['source'] = 'file'
    else:
        record['source'] = 'unobserved'
    if include_file_data and section.has_file_data:
        data = section.file_data()
        record['file']['value'] = data[:4096].hex()
        record['file']['truncated'] = len(data) > 4096
    return record


def build_report(args: argparse.Namespace) -> dict[str, Any]:
    elf = ELFFile.load_from_path(args.elf)
    try:
        global_load_time = args.load_time
        global_captured_at = args.captured_at
        run_load_times = dict(parse_id_value(item) for item in args.run_load_time)
        run_capture_times = dict(
            parse_id_value(item) for item in args.run_captured_at)

        run_specs: list[tuple[str, str, int | None]] = []
        for index, spec in enumerate(args.run, 1):
            run_id, path, address = split_run_spec(spec)
            run_specs.append((run_id, path, address))
        for index, path in enumerate(args.core, len(run_specs) + 1):
            run_specs.append((f'run{index}', path, None))

        points: list[WatchPoint] = []
        for spec in args.probe:
            points.append(parse_probe(spec, elf))
        for path in args.probes:
            points.extend(parse_probe_file(path, elf))
        for spec in args.probe_section:
            section_name, _, offset_and_size = spec.partition(':')
            fields = [section_name, *offset_and_size.split(':')]
            points.append(parse_probe(':'.join(fields), elf))

        sections = selected_sections(
            elf, args.section, args.all_sections, args.no_sections)

        report: dict[str, Any] = {
            'format': 'elf-runtime-evidence',
            'version': 1,
            'elf': {
                'path': os.path.abspath(args.elf),
                'class': elf.elfclass,
                'little_endian': elf.little_endian,
                'machine': elf['e_machine'],
                'type': elf['e_type'],
            },
            'static_sections': [
                section_record(section, None,
                               include_file_data=args.include_file_data)
                for section in sections],
            'static_segments': [
                {
                    'type': segment['p_type'],
                    'address': hex(segment['p_vaddr']),
                    'memory_size': segment['p_memsz'],
                    'file_size': segment['p_filesz'],
                    'offset': segment['p_offset'],
                    'p_vaddr': hex(segment['p_vaddr']),
                    'p_memsz': segment['p_memsz'],
                    'p_filesz': segment['p_filesz'],
                    'p_offset': segment['p_offset'],
                }
                for segment in elf.iter_segments()
            ],
            'runs': [],
        }

        summary = {
            'runs': 0,
            'probes': len(points),
            'records': 0,
            'observed': 0,
            'unobserved': 0,
            'zero': 0,
        }

        grouped_runs: dict[str, list[tuple[str, int | None]]] = {}
        for run_id, path, address in run_specs:
            grouped_runs.setdefault(run_id, []).append((path, address))

        for run_id, snapshots in grouped_runs.items():
            load_time = run_load_times.get(run_id, global_load_time)
            captured_at = run_capture_times.get(run_id, global_captured_at)
            run_record: dict[str, Any] = {
                'id': run_id,
                'load_time': load_time,
                'captured_at': captured_at,
                'memory': None,
                'static_sections': [],
                'samples': [],
            }
            first_memory: RuntimeMemory | None = None
            first_touches: dict[tuple[int, int], float] = {}

            for path, address in snapshots:
                memory = load_run_memory(
                    run_id, path, address,
                    load_time=load_time, captured_at=captured_at)
                try:
                    if first_memory is None:
                        first_memory = memory
                        run_record['load_time'] = memory.load_time
                        run_record['captured_at'] = memory.captured_at
                        run_record['memory'] = {
                            'regions': [region.to_dict()
                                        for region in memory.iter_regions()],
                        }
                        if sections:
                            run_record['static_sections'] = [
                                section_record(
                                    section, memory,
                                    include_file_data=args.include_file_data)
                                for section in sections]
                    if points:
                        at = args.sample_at
                        if at is not None and run_id in run_capture_times:
                            at = run_capture_times[run_id]
                        observation = WatchWindow(
                            points, elf=elf, memory=memory, run_id=run_id
                        ).observe(at=at, run_id=run_id)
                        for point, record in zip(points, observation.records):
                            if not record.get('observed'):
                                continue
                            key = (point.address, point.size)
                            candidate = record.get('first_touch', at)
                            if candidate is None:
                                continue
                            candidate = max(float(candidate), memory.load_time)
                            if key not in first_touches:
                                first_touches[key] = candidate
                            record['first_touch'] = first_touches[key]
                        sample = observation.to_dict()
                        sample['memory'] = {
                            'regions': [region.to_dict()
                                        for region in memory.iter_regions()],
                        }
                        run_record['samples'].append(sample)
                        for record in sample['records']:
                            summary['records'] += 1
                            if record['observed']:
                                summary['observed'] += 1
                                value = record.get('value')
                                if value is not None and not any(
                                        byte != '0' for byte in value):
                                    summary['zero'] += 1
                            else:
                                summary['unobserved'] += 1
                finally:
                    if memory is not first_memory:
                        memory.close()

            if first_memory is not None:
                first_memory.close()
            report['runs'].append(run_record)
            summary['runs'] += 1

        report['summary'] = summary
        report['notes'] = [
            'SHT_NOBITS has a declared size and address in the ELF file but '
            'no file bytes.',
            'null values mean the range was not observed; they are not zeroes.',
            'observations are kept separate for each run id.',
        ]
        return report
    finally:
        elf.close()


def compact_report(report: dict[str, Any], limit: int) -> str:
    text = json.dumps(report, separators=(',', ':'), ensure_ascii=False)
    if len(text.encode('utf-8')) <= limit:
        return text

    # Preserve values and unobserved ranges first; trim descriptive bulk.
    for run in report.get('runs', []):
        run.get('memory', {}).pop('regions', None)
        for sample in run.get('samples', []):
            sample.get('memory', {}).pop('regions', None)
            for record in sample.get('records', []):
                runtime = record.get('runtime')
                if isinstance(runtime, dict):
                    runtime.pop('ranges', None)
    text = json.dumps(report, separators=(',', ':'), ensure_ascii=False)
    if len(text.encode('utf-8')) <= limit:
        return text

    # Last resort: drop static section runtime range detail but keep the
    # original section size/address and every observed value.
    for run in report.get('runs', []):
        for section in run.get('static_sections', []):
            runtime = section.get('runtime')
            if isinstance(runtime, dict):
                runtime.pop('observed_ranges', None)
                runtime.pop('unobserved_ranges', None)
            section.get('file', {}).pop('value', None)
    for section in report.get('static_sections', []):
        section.get('file', {}).pop('value', None)
    text = json.dumps(report, separators=(',', ':'), ensure_ascii=False)
    if len(text.encode('utf-8')) <= limit:
        return text

    raise ValueError(
        f'report is {len(text.encode("utf-8"))} bytes, over the {limit} byte '
        'budget')


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description='Report static ELF facts and runtime-only section bytes.')
    parser.add_argument('--elf', required=True,
                        help='ELF image shared by the runtime runs')
    parser.add_argument('--run', action='append', default=[],
                        metavar='ID=PATH[@ADDRESS]',
                        help='runtime core dump (ELF) or raw memory dump; '
                             'repeat the same ID to add samples to one run')
    parser.add_argument('--core', action='append', default=[],
                        help='core dump; creates runN if no --run id is given')
    parser.add_argument('--load-time', type=float, default=None,
                        help='wall-clock time at which the image was loaded')
    parser.add_argument('--captured-at', type=float, default=None,
                        help='wall-clock time at which memory was captured')
    parser.add_argument('--run-load-time', action='append', default=[],
                        metavar='ID=VALUE')
    parser.add_argument('--run-captured-at', action='append', default=[],
                        metavar='ID=VALUE')
    parser.add_argument('--sample-at', type=float, default=None,
                        help='timestamp recorded for the observation')
    parser.add_argument('--section', action='append', default=[],
                        help='section to describe (default: SHT_NOBITS)')
    parser.add_argument('--all-sections', action='store_true')
    parser.add_argument('--no-sections', action='store_true')
    parser.add_argument('--probe', action='append', default=[],
                        metavar='ADDRESS[:SIZE][@NAME]')
    parser.add_argument('--probe-section', action='append', default=[],
                        metavar='SECTION:OFFSET[:SIZE][@NAME]')
    parser.add_argument('--probes', action='append', default=[],
                        metavar='FILE')
    parser.add_argument('--include-file-data', action='store_true',
                        help='include file-backed probe bytes in the report')
    parser.add_argument('--max-output-bytes', type=int,
                        default=DEFAULT_MAX_OUTPUT)
    parser.add_argument('--output', '-o', default=None)
    parser.add_argument('--pretty', action='store_true')
    parser.add_argument('--fail-on-unobserved', action='store_true')
    args = parser.parse_args(argv)

    try:
        report = build_report(args)
        text = compact_report(report, args.max_output_bytes)
        if args.pretty:
            text = json.dumps(json.loads(text), indent=2, ensure_ascii=False)
            if len(text.encode('utf-8')) > args.max_output_bytes:
                text = compact_report(report, args.max_output_bytes)
        if args.output:
            with open(args.output, 'w', encoding='utf-8', newline='\n') as stream:
                stream.write(text)
                stream.write('\n')
        else:
            print(text)
    except (OSError, ValueError) as error:
        print(f'runtime_report: {error}', file=sys.stderr)
        return 2

    if args.fail_on_unobserved and report['summary']['unobserved']:
        return 3
    return 0


if __name__ == '__main__':
    sys.exit(main())

