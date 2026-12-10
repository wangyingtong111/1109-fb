"""Build structured evidence reports for ELF runtime memory.

This is the library form of ``scripts/runtime_report.py``.  It accepts already
opened objects or paths and keeps each run's observations separate.
"""
from __future__ import annotations

from typing import Any, Iterable, Mapping, Sequence

from .elffile import ELFFile
from .runtime import MemoryRegion, RuntimeMemory, WatchPoint, WatchWindow
from .sections import Section


def _as_elf(value: ELFFile | str) -> tuple[ELFFile, bool]:
    if isinstance(value, ELFFile):
        return value, False
    return ELFFile.load_from_path(value), True


def _as_point(point: WatchPoint | int | tuple[Any, ...] | str,
              elf: ELFFile) -> WatchPoint:
    if isinstance(point, WatchPoint):
        return point
    if isinstance(point, str):
        return WatchPoint.from_spec(point, elf)
    if isinstance(point, int):
        return WatchPoint(point)
    return WatchWindow([point]).points[0]


def _snapshots(source: Any) -> list[Any]:
    """Split a run value into one or more memory snapshots."""
    if isinstance(source, tuple) and len(source) == 2 and isinstance(source[1], int):
        return [source]
    if (isinstance(source, (list, tuple)) and source and
            all(isinstance(item, tuple) and len(item) == 2
                for item in source)):
        return [source]
    if (isinstance(source, (list, tuple)) and
            all(isinstance(item, MemoryRegion) for item in source)):
        return [source]
    if isinstance(source, (list, tuple)):
        return list(source)
    return [source]


def section_records(
    elf: ELFFile,
    sections: Iterable[Section | str] | None,
    memory: RuntimeMemory | None,
) -> list[dict[str, Any]]:
    if sections is None:
        selected = [section for section in elf.iter_sections()
                    if section['sh_type'] == 'SHT_NOBITS']
    else:
        selected = []
        for item in sections:
            if isinstance(item, str):
                section = elf.get_section_by_name(item)
                if section is None:
                    raise KeyError(f'no such section: {item!r}')
                selected.append(section)
            else:
                selected.append(item)

    records = []
    for section in selected:
        record: dict[str, Any] = {
            'name': section.name,
            'type': section['sh_type'],
            'address': hex(section['sh_addr']),
            'address_int': section['sh_addr'],
            'size': section.data_size,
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
                record['source'] = ('runtime' if not unobserved else
                                    'mixed' if observed else 'file')
            else:
                record['source'] = ('runtime' if not unobserved else
                                    'mixed' if observed else 'unobserved')
        elif section.has_file_data:
            record['source'] = 'file'
        else:
            record['source'] = 'unobserved'
        records.append(record)
    return records


def build_report(
    elf: ELFFile | str,
    runs: Mapping[str, Any],
    probes: Iterable[WatchPoint | int | tuple[Any, ...] | str] = (),
    *,
    sections: Iterable[Section | str] | None = None,
    load_times: Mapping[str, float] | None = None,
    captured_times: Mapping[str, float] | None = None,
    sample_at: float | None = None,
    sample_times: Mapping[str, Sequence[float]] | None = None,
) -> dict[str, Any]:
    """Return a compact, JSON-friendly report with one entry per run."""
    elf_file, owned = _as_elf(elf)
    try:
        if not isinstance(runs, Mapping):
            runs = dict(runs)
        point_list = [_as_point(point, elf_file) for point in probes]
        static = section_records(elf_file, sections, None)
        result: dict[str, Any] = {
            'format': 'elf-runtime-evidence',
            'version': 1,
            'elf': {
                'class': elf_file.elfclass,
                'little_endian': elf_file.little_endian,
                'machine': elf_file['e_machine'],
                'type': elf_file['e_type'],
            },
            'static_sections': static,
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
                for segment in elf_file.iter_segments()
            ],
            'runs': [],
        }
        summary = {'runs': 0, 'probes': len(point_list), 'records': 0,
                   'observed': 0, 'unobserved': 0, 'zero': 0}
        for run_id, source in runs.items():
            snapshots = _snapshots(source)
            run: dict[str, Any] = {
                'id': run_id,
                'load_time': (load_times or {}).get(run_id),
                'captured_at': (captured_times or {}).get(run_id),
                'memory': None,
                'static_sections': [],
                'samples': [],
            }
            first_memory = None
            first_touches: dict[tuple[int, int], float] = {}
            try:
                for index, snapshot in enumerate(snapshots):
                    memory = RuntimeMemory.coerce(
                        snapshot,
                        load_time=(load_times or {}).get(run_id),
                        captured_at=(captured_times or {}).get(run_id),
                        name=run_id)
                    assert memory is not None
                    if first_memory is None:
                        first_memory = memory
                        run['load_time'] = memory.load_time
                        run['captured_at'] = memory.captured_at
                        run['static_sections'] = section_records(
                            elf_file, sections, memory)
                    if point_list:
                        times = (sample_times or {}).get(run_id)
                        at = times[index] if times and index < len(times) else sample_at
                        observation = WatchWindow(
                            point_list, elf=elf_file, memory=memory,
                            run_id=run_id).observe(
                                at=at, run_id=run_id)
                        for point, record in zip(point_list,
                                                 observation.records):
                            if not record.get('observed'):
                                continue
                            key = (point.address, point.size)
                            candidate = record.get('first_touch', at)
                            if candidate is None:
                                continue
                            candidate = max(float(candidate),
                                            memory.load_time)
                            if key not in first_touches:
                                first_touches[key] = candidate
                            record['first_touch'] = first_touches[key]
                        run['samples'].append(observation.to_dict())
                        for record in observation.records:
                            summary['records'] += 1
                            if record['observed']:
                                summary['observed'] += 1
                                value = record.get('value')
                                if value is not None and not any(
                                        byte != '0' for byte in value):
                                    summary['zero'] += 1
                            else:
                                summary['unobserved'] += 1
                    if memory is not first_memory:
                        memory.close()
            finally:
                if first_memory is not None:
                    first_memory.close()
            result['runs'].append(run)
            summary['runs'] += 1
        result['summary'] = summary
        return result
    finally:
        if owned:
            elf_file.close()


runtime_evidence = build_report
diagnose = build_report

