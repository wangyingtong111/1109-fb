#-------------------------------------------------------------------------------
# elftools: elf/runtime.py
#
# Runtime memory views for ELF sections.
#
# An ELF file describes the size and address of SHT_NOBITS sections, but it
# does not contain their bytes.  The classes in this module keep those file
# facts separate from bytes observed in a running target (for example a core
# dump or a gdb memory dump).  Runtime memory is read lazily from its backing
# stream: constructing a view never copies the ELF image.
#
#-------------------------------------------------------------------------------
from __future__ import annotations

import bisect
import json
import os
import threading
import time
from dataclasses import dataclass, field
from typing import IO, TYPE_CHECKING, Any, Callable, Iterable, Iterator, Mapping

from ..common.exceptions import ELFError, ELFParseError
from ..common.utils import check_file_range, stream_read

if TYPE_CHECKING:
    from .elffile import ELFFile
    from .sections import Section


class RuntimeMemoryError(ELFError):
    """Raised when a runtime memory source cannot be read."""


class UnobservedMemoryError(RuntimeMemoryError):
    """Raised when a strict read touches a range that was never captured."""

    def __init__(self, message: str, unobserved: list[MemoryRange]) -> None:
        super().__init__(message)
        self.unobserved = unobserved


@dataclass(frozen=True)
class MemoryRange:
    """A half-open virtual-address range ``[address, address + size)``."""

    address: int
    size: int

    def __post_init__(self) -> None:
        if self.address < 0:
            raise ValueError('address must be non-negative')
        if self.size < 0:
            raise ValueError('size must be non-negative')

    @property
    def end(self) -> int:
        return self.address + self.size

    def contains(self, address: int, size: int = 1) -> bool:
        return address >= self.address and address + size <= self.end

    def to_dict(self) -> dict[str, Any]:
        return {'address': hex(self.address), 'size': self.size}


# A descriptive alias used by callers that model observations as ranges.
AddressRange = MemoryRange


@dataclass
class MemoryRegion:
    """A contiguous range of runtime memory backed by a stream or bytes.

    ``stream`` and ``offset`` describe where the bytes live.  The stream is
    not read during construction.  ``data`` provides an in-memory alternative
    for small synthetic snapshots.
    """

    address: int
    size: int
    stream: IO[bytes] | None = None
    offset: int = 0
    data: bytes | None = None
    reader: Callable[[int, int], bytes] | None = None
    source: str = 'runtime'
    captured_at: float | None = None
    first_touch: float | None = None
    name: str | None = None

    def __post_init__(self) -> None:
        if self.address < 0 or self.size < 0:
            raise ValueError('memory region address and size must be non-negative')
        if self.data is not None:
            if self.stream is not None or self.reader is not None:
                raise ValueError(
                    'a memory region cannot combine data with a stream or reader')
            if not isinstance(self.data, bytes):
                self.data = bytes(self.data)
            if len(self.data) < self.size:
                raise ValueError('memory region data is shorter than its size')
        elif self.stream is not None and self.reader is not None:
            raise ValueError(
                'a memory region cannot have both a stream and a reader')
        elif self.stream is None and self.reader is None:
            raise ValueError(
                'a memory region needs data, a stream, or a reader')
        if self.offset < 0:
            raise ValueError('memory region offset must be non-negative')

    @property
    def end(self) -> int:
        return self.address + self.size

    @property
    def range(self) -> MemoryRange:
        return MemoryRange(self.address, self.size)

    def contains(self, address: int, size: int = 1) -> bool:
        return address >= self.address and address + size <= self.end

    def read(self, address: int, size: int) -> bytes:
        if size < 0 or not self.contains(address, size):
            raise RuntimeMemoryError(
                f'range {address:#x}+{size:#x} is outside memory region '
                f'{self.address:#x}+{self.size:#x}')
        if size == 0:
            return b''
        relative = address - self.address
        if self.data is not None:
            return self.data[relative:relative + size]
        if self.reader is not None:
            try:
                result = self.reader(address, size)
            except Exception as error:
                raise RuntimeMemoryError(
                    f'cannot read {size:#x} bytes at {address:#x} from '
                    f'{self.source!r}') from error
            if len(result) != size:
                actual = len(result)
                raise RuntimeMemoryError(
                    f'reader returned {actual:#x} bytes for a {size:#x} '
                    f'byte request at {address:#x}')
            return result
        assert self.stream is not None
        try:
            return stream_read(self.stream, self.offset + relative, size)
        except (ELFParseError, OSError, ValueError) as error:
            raise RuntimeMemoryError(
                f'cannot read {size:#x} bytes at {address:#x} from '
                f'{self.source!r}') from error

    def to_dict(self) -> dict[str, Any]:
        result: dict[str, Any] = {
            'address': hex(self.address),
            'size': self.size,
            'source': self.source,
        }
        if self.name is not None:
            result['name'] = self.name
        if self.captured_at is not None:
            result['captured_at'] = self.captured_at
        if self.first_touch is not None:
            result['first_touch'] = self.first_touch
        return result


@dataclass
class ObservedBytes:
    """A contiguous run of bytes observed at runtime."""

    address: int
    data: bytes
    source: str
    region: MemoryRegion
    first_touch: float | None

    @property
    def size(self) -> int:
        return len(self.data)

    def to_dict(self, *, include_value: bool = True) -> dict[str, Any]:
        result: dict[str, Any] = {
            'address': hex(self.address),
            'size': self.size,
            'source': self.source,
            'observed': True,
        }
        if include_value:
            result['value'] = self.data.hex()
        if self.first_touch is not None:
            result['first_touch'] = self.first_touch
        return result


@dataclass
class MemoryRead:
    """The result of reading a runtime range, including holes.

    ``data`` is populated only when every byte in the requested range was
    observed.  ``observed`` and ``unobserved`` always preserve the exact
    evidence, so a caller can distinguish an observed zero byte from a range
    that was never captured.
    """

    address: int
    size: int
    observed: list[ObservedBytes] = field(default_factory=list)
    unobserved: list[MemoryRange] = field(default_factory=list)

    @property
    def complete(self) -> bool:
        return not self.unobserved

    @property
    def data(self) -> bytes | None:
        if not self.complete:
            return None
        return b''.join(piece.data for piece in self.observed)

    @property
    def first_touch(self) -> float | None:
        times = [piece.first_touch for piece in self.observed
                 if piece.first_touch is not None]
        return min(times) if times else None

    def to_dict(self, *, include_values: bool = True) -> dict[str, Any]:
        data = self.data
        return {
            'address': hex(self.address),
            'size': self.size,
            'observed': self.complete,
            'complete': self.complete,
            'value': data.hex() if data is not None else None,
            'ranges': [piece.to_dict(include_value=include_values)
                       for piece in self.observed],
            'unobserved': [gap.to_dict() for gap in self.unobserved],
        }


class RuntimeMemory:
    """A lazy, read-only view of memory captured from a running target.

    Regions can be built from a core dump, a raw memory dump, or explicit
    bytes.  Reads never synthesize zeroes: an address that is not covered by
    an observed region is reported as unobserved instead.

    ``load_time`` and ``captured_at`` are optional wall-clock timestamps.  A
    region's first touch is never earlier than ``load_time`` and remains
    stable after the first read, so repeatedly inspecting the same cold boot
    cannot move the first-touch time back before loading.
    """

    def __init__(
        self,
        regions: Iterable[MemoryRegion] = (),
        *,
        load_time: float | None = None,
        captured_at: float | None = None,
        name: str | None = None,
    ) -> None:
        self.name = name
        self.captured_at = captured_at
        self.load_time = (load_time if load_time is not None
                          else captured_at if captured_at is not None
                          else time.time())
        self._regions = sorted(regions, key=lambda region: region.address)
        self._starts = [region.address for region in self._regions]
        self._lock = threading.RLock()
        self._owned_streams: list[IO[bytes]] = []
        for region in self._regions:
            if region.captured_at is None:
                region.captured_at = captured_at
            if region.first_touch is None and region.captured_at is not None:
                region.first_touch = max(region.captured_at, self.load_time)

    @classmethod
    def from_core(
        cls,
        core: ELFFile | str | bytes | os.PathLike[str] | IO[bytes],
        *,
        load_time: float | None = None,
        captured_at: float | None = None,
        name: str | None = None,
    ) -> RuntimeMemory:
        """Build a memory view from the ``PT_LOAD`` segments of a core file.

        Only ``p_filesz`` bytes are considered observed.  A core dump often
        has a larger ``p_memsz`` because unmodified pages were omitted; those
        missing bytes remain unobserved rather than becoming zeroes.
        """
        # Imported here to avoid a cycle at module import time.
        from .elffile import ELFFile

        if isinstance(core, ELFFile):
            core_elf = core
            owned = False
        elif hasattr(core, 'read') and hasattr(core, 'seek'):
            core_elf = ELFFile(core)
            owned = False
        else:
            core_elf = ELFFile.load_from_path(core)
            owned = True

        regions: list[MemoryRegion] = []
        try:
            for index, segment in enumerate(core_elf.iter_segments('PT_LOAD')):
                filesz = segment['p_filesz']
                if filesz <= 0:
                    continue
                offset = segment['p_offset']
                check_file_range(offset, filesz, core_elf.stream_len)
                regions.append(MemoryRegion(
                    address=segment['p_vaddr'],
                    size=filesz,
                    stream=core_elf.stream,
                    offset=offset,
                    source=f'core:segment{index}',
                    captured_at=captured_at,
                    name=f'PT_LOAD[{index}]',
                ))
        except Exception:
            if owned:
                core_elf.close()
            raise

        memory = cls(regions, load_time=load_time, captured_at=captured_at,
                     name=name)
        if owned:
            memory._owned_streams.append(core_elf.stream)
        return memory

    @classmethod
    def from_elf_core(
        cls,
        core: ELFFile | str | bytes | os.PathLike[str] | IO[bytes],
        *,
        load_time: float | None = None,
        captured_at: float | None = None,
        name: str | None = None,
    ) -> RuntimeMemory:
        """Alias for :meth:`from_core`."""
        return cls.from_core(
            core, load_time=load_time, captured_at=captured_at, name=name)

    @classmethod
    def from_raw(
        cls,
        data: bytes | bytearray | memoryview | str | os.PathLike[str] | IO[bytes],
        address: int,
        *,
        load_time: float | None = None,
        captured_at: float | None = None,
        source: str = 'runtime',
        name: str | None = None,
    ) -> RuntimeMemory:
        """Build a memory view from a raw byte dump starting at ``address``."""
        if isinstance(data, (bytes, bytearray, memoryview)):
            region = MemoryRegion(
                address=address, size=len(data), data=bytes(data),
                source=source, captured_at=captured_at, name=name)
            return cls([region], load_time=load_time, captured_at=captured_at,
                       name=name)

        if isinstance(data, (str, os.PathLike)):
            stream = open(data, 'rb')
            size = os.fstat(stream.fileno()).st_size
        else:
            stream = data
            current = stream.tell()
            stream.seek(0, os.SEEK_END)
            size = stream.tell()
            stream.seek(current)

        try:
            region = MemoryRegion(
                address=address, size=size, stream=stream, offset=0,
                source=source, captured_at=captured_at, name=name)
            memory = cls([region], load_time=load_time, captured_at=captured_at,
                         name=name)
            if isinstance(data, (str, os.PathLike)):
                memory._owned_streams.append(stream)
            return memory
        except Exception:
            if isinstance(data, (str, os.PathLike)):
                stream.close()
            raise

    # Common spellings used by debuggers and memory-dump tools.
    from_gdb_dump = from_raw
    from_binary_file = from_raw

    @classmethod
    def from_mapping(
        cls,
        ranges: dict[int, bytes],
        *,
        load_time: float | None = None,
        captured_at: float | None = None,
        name: str | None = None,
    ) -> RuntimeMemory:
        regions = [
            MemoryRegion(address=address, size=len(data), data=data,
                         captured_at=captured_at)
            for address, data in sorted(ranges.items())
        ]
        return cls(regions, load_time=load_time, captured_at=captured_at,
                   name=name)

    @classmethod
    def from_json(
        cls,
        source: str | os.PathLike[str] | Mapping[str, Any] | list[Any],
        *,
        load_time: float | None = None,
        captured_at: float | None = None,
        name: str | None = None,
    ) -> RuntimeMemory:
        """Build a view from a JSON memory map.

        Supported shapes are a mapping of address to hexadecimal data, a list
        of ``{"address": ..., "data": "..."}`` records, or an object with a
        ``regions`` list of those records.  Missing regions stay unobserved.
        """
        if isinstance(source, (str, os.PathLike)):
            with open(source, encoding='utf-8') as stream:
                payload = json.load(stream)
        else:
            payload = source

        def to_int(value: Any) -> int:
            if isinstance(value, int):
                return value
            return int(str(value), 0)

        items: list[tuple[int, bytes]]
        if isinstance(payload, dict):
            raw_regions = payload.get('regions')
            if raw_regions is None:
                items = [
                    (to_int(address),
                     bytes.fromhex(str(value).removeprefix('0x')))
                    for address, value in payload.items()
                    if value is not None
                ]
            else:
                payload = raw_regions
                items = []
        else:
            items = []

        if not isinstance(payload, dict):
            for item in payload:
                if isinstance(item, (list, tuple)) and len(item) == 2:
                    address, value = item
                else:
                    address = item.get('address', item.get('base'))
                    value = item.get('data', item.get('bytes',
                                                      item.get('value')))
                if address is None:
                    raise ValueError('JSON memory region needs an address')
                if value is None:
                    continue
                if isinstance(value, str):
                    value = bytes.fromhex(value.removeprefix('0x'))
                items.append((to_int(address), bytes(value)))

        regions = [
            MemoryRegion(address=address, size=len(data), data=data,
                         captured_at=captured_at)
            for address, data in sorted(items)
        ]
        return cls(regions, load_time=load_time, captured_at=captured_at,
                   name=name)

    @classmethod
    def coerce(
        cls,
        source: Any,
        *,
        load_time: float | None = None,
        captured_at: float | None = None,
        name: str | None = None,
    ) -> RuntimeMemory | None:
        """Turn common memory descriptions into a RuntimeMemory.

        Accepted forms are an existing RuntimeMemory, a mapping of address to
        bytes, an ELF core file/ELFFile, or an object with a
        ``read(address, size)`` or ``read_partial(address, size)`` method.
        """
        if source is None or isinstance(source, RuntimeMemory):
            return source
        if isinstance(source, dict):
            return cls.from_mapping(
                source, load_time=load_time, captured_at=captured_at, name=name)
        if (isinstance(source, tuple) and len(source) == 2 and
                isinstance(source[1], int)):
            return cls.from_raw(
                source[0], source[1], load_time=load_time,
                captured_at=captured_at, name=name)
        if (isinstance(source, (list, tuple)) and
                all(isinstance(item, MemoryRegion) for item in source)):
            return cls(source, load_time=load_time, captured_at=captured_at,
                       name=name)
        if (isinstance(source, (list, tuple)) and source and
                all(isinstance(item, tuple) and len(item) == 2
                    for item in source)):
            return cls.from_mapping(
                dict(source), load_time=load_time, captured_at=captured_at,
                name=name)
        if isinstance(source, (str, os.PathLike)) and \
                str(source).lower().endswith('.json'):
            return cls.from_json(
                source, load_time=load_time, captured_at=captured_at, name=name)
        if isinstance(source, (str, bytes, os.PathLike)):
            return cls.from_core(
                source, load_time=load_time, captured_at=captured_at, name=name)
        if hasattr(source, 'read_partial'):
            return source
        if hasattr(source, 'iter_segments'):
            return cls.from_core(
                source, load_time=load_time, captured_at=captured_at, name=name)
        if (hasattr(source, 'read') and hasattr(source, 'seek') and
                hasattr(source, 'tell')):
            position = source.tell()
            try:
                source.seek(0)
                magic = source.read(4)
            finally:
                source.seek(position)
            if magic == b'\x7fELF':
                return cls.from_core(
                    source, load_time=load_time, captured_at=captured_at,
                    name=name)
        reader = None
        for attribute in ('read_memory', 'read', 'read_at'):
            candidate = getattr(source, attribute, None)
            if callable(candidate):
                reader = candidate
                break
        if reader is None:
            raise TypeError(
                'memory must be RuntimeMemory, a mapping, a core file, or an '
                'object with a read(address, size) method')
        region = MemoryRegion(
            address=0, size=1 << 64, reader=reader, captured_at=captured_at,
            source=name or type(source).__name__)
        # A reader is address-driven, so use a full address-space cover.  The
        # region's nominal size is only used for membership checks.
        return cls([region], load_time=load_time, captured_at=captured_at,
                   name=name)

    def close(self) -> None:
        for stream in self._owned_streams:
            stream.close()
        self._owned_streams.clear()

    def __del__(self) -> None:
        try:
            self.close()
        except Exception:
            pass

    def __enter__(self) -> RuntimeMemory:
        return self

    def __exit__(self, exc_type: object, exc: object, tb: object) -> None:
        self.close()

    def __len__(self) -> int:
        return len(self._regions)

    def iter_regions(self) -> Iterator[MemoryRegion]:
        yield from self._regions

    def _candidate_regions(self, address: int, size: int) -> list[MemoryRegion]:
        # The number of regions in a core dump is small.  Start with a binary
        # search to skip regions that end before the request, then scan until
        # the regions begin past it.
        index = bisect.bisect_left(self._starts, address + size)
        candidates: list[MemoryRegion] = []
        for region in self._regions[:index]:
            if region.end > address:
                candidates.append(region)
        return candidates

    def _pieces(self, address: int, size: int) -> tuple[list[ObservedBytes],
                                                        list[MemoryRange]]:
        if size < 0:
            raise ValueError('size must be non-negative')
        if size == 0:
            return [], []

        end = address + size
        candidates = self._candidate_regions(address, size)
        boundaries = {address, end}
        for region in candidates:
            boundaries.add(max(address, region.address))
            boundaries.add(min(end, region.end))
        points = sorted(boundaries)

        observed: list[ObservedBytes] = []
        unobserved: list[MemoryRange] = []
        for start, stop in zip(points, points[1:]):
            if start == stop:
                continue
            covering = [region for region in candidates
                        if region.contains(start, stop - start)]
            if not covering:
                if unobserved and unobserved[-1].end == start:
                    previous = unobserved[-1]
                    unobserved[-1] = MemoryRange(previous.address,
                                                 previous.size + stop - start)
                else:
                    unobserved.append(MemoryRange(start, stop - start))
                continue

            # Later regions override earlier ones, matching a simple
            # copy-on-write overlay where a newer snapshot is authoritative.
            region = covering[-1]
            data = region.read(start, stop - start)
            if region.first_touch is None:
                region.first_touch = max(time.time(), self.load_time)
            piece = ObservedBytes(start, data, region.source, region,
                                  region.first_touch)
            if (observed and observed[-1].region is region and
                    observed[-1].address + observed[-1].size == start):
                previous = observed[-1]
                observed[-1] = ObservedBytes(
                    previous.address, previous.data + data, previous.source,
                    region, previous.first_touch)
            else:
                observed.append(piece)
        return observed, unobserved

    def read_partial(self, address: int, size: int) -> MemoryRead:
        """Read a range while preserving observed pieces and holes."""
        if address < 0 or size < 0:
            raise ValueError('address and size must be non-negative')
        with self._lock:
            observed, unobserved = self._pieces(address, size)
        return MemoryRead(address, size, observed, unobserved)

    def read(self, address: int, size: int) -> bytes | None:
        """Return the bytes at ``address`` only if the whole range was observed.

        ``None`` means at least some bytes were never captured.  An observed
        all-zero range returns ``bytes`` whose length is ``size``.
        """
        result = self.read_partial(address, size)
        return result.data

    def read_at(self, address: int, size: int) -> bytes | None:
        """Alias for :meth:`read`."""
        return self.read(address, size)

    def read_bytes(self, address: int, size: int) -> bytes | None:
        """Alias for :meth:`read`."""
        return self.read(address, size)

    def read_strict(self, address: int, size: int) -> bytes:
        """Return bytes at ``address`` or raise if any byte was unobserved."""
        result = self.read_partial(address, size)
        if not result.complete:
            raise UnobservedMemoryError(
                f'{size:#x} bytes at {address:#x} include unobserved ranges',
                result.unobserved)
        assert result.data is not None
        return result.data

    def snapshot(self, address: int, size: int) -> MemoryRead:
        """Alias for :meth:`read_partial`."""
        return self.read_partial(address, size)

    def is_observed(self, address: int, size: int = 1) -> bool:
        return self.read_partial(address, size).complete

    def observed_ranges(self, address: int, size: int) -> list[ObservedBytes]:
        return self.read_partial(address, size).observed

    def unobserved_ranges(self, address: int, size: int) -> list[MemoryRange]:
        return self.read_partial(address, size).unobserved

    def coverage(self, address: int, size: int) -> tuple[
            list[MemoryRange], list[MemoryRange]]:
        """Return observed and unobserved ranges without reading their bytes.

        This is useful for describing a large SHT_NOBITS section without
        pulling the whole runtime region into memory.
        """
        if address < 0 or size < 0:
            raise ValueError('address and size must be non-negative')
        if size == 0:
            return [], []
        end = address + size
        candidates = self._candidate_regions(address, size)
        boundaries = {address, end}
        for region in candidates:
            boundaries.add(max(address, region.address))
            boundaries.add(min(end, region.end))
        points = sorted(boundaries)
        observed: list[MemoryRange] = []
        unobserved: list[MemoryRange] = []
        for start, stop in zip(points, points[1:]):
            if start == stop:
                continue
            if any(region.contains(start, stop - start)
                   for region in candidates):
                if observed and observed[-1].end == start:
                    previous = observed[-1]
                    observed[-1] = MemoryRange(previous.address,
                                               previous.size + stop - start)
                else:
                    observed.append(MemoryRange(start, stop - start))
            else:
                if unobserved and unobserved[-1].end == start:
                    previous = unobserved[-1]
                    unobserved[-1] = MemoryRange(previous.address,
                                                 previous.size + stop - start)
                else:
                    unobserved.append(MemoryRange(start, stop - start))
        return observed, unobserved

    def first_touch(self, address: int, size: int = 1) -> float | None:
        """Return the stable first-touch time for a range, if observed."""
        return self.read_partial(address, size).first_touch

    def read_section(self, section: Section, size: int | None = None) -> bytes | None:
        """Read a section's runtime contents by its ELF virtual address."""
        return self.read(section['sh_addr'],
                         section.data_size if size is None else size)

    section_data = read_section

    def watch(
        self,
        points: Iterable[WatchPoint | int | tuple[int, int] |
                         tuple[int, int, str]] = (),
        *,
        elf: ELFFile | None = None,
        run_id: str | None = None,
    ) -> WatchWindow:
        return WatchWindow(points, elf=elf, memory=self, run_id=run_id)

    def to_dict(self) -> dict[str, Any]:
        result: dict[str, Any] = {
            'load_time': self.load_time,
            'regions': [region.to_dict() for region in self._regions],
        }
        if self.name is not None:
            result['name'] = self.name
        if self.captured_at is not None:
            result['captured_at'] = self.captured_at
        return result


@dataclass
class SectionEvidence:
    """Static file facts and runtime bytes for one ELF section."""

    section: Section
    address: int
    size: int
    section_type: str | int
    file_offset: int
    file_size: int
    file_backed: bool
    runtime: MemoryRead | None = None
    file_data: bytes | None = None

    @property
    def name(self) -> str:
        return self.section.name

    @property
    def runtime_complete(self) -> bool:
        return self.runtime is not None and self.runtime.complete

    @property
    def first_touch(self) -> float | None:
        return self.runtime.first_touch if self.runtime is not None else None

    def to_dict(self, *, include_file_data: bool = False) -> dict[str, Any]:
        result: dict[str, Any] = {
            'name': self.name,
            'type': self.section_type,
            'address': hex(self.address),
            'address_int': self.address,
            'size': self.size,
            'present_in_file': self.file_backed,
            'sh_addr': hex(self.address),
            'sh_size': self.size,
            'sh_offset': self.file_offset,
            'sh_type': self.section_type,
            'file': {
                'present': self.file_backed,
                'offset': self.file_offset,
                'size': self.file_size,
            },
        }
        if include_file_data and self.file_data is not None:
            result['file']['value'] = self.file_data.hex()
        if self.runtime is not None:
            result['runtime'] = self.runtime.to_dict()
            result['runtime_only'] = (not self.file_backed and
                                      self.runtime.complete)
        if self.file_backed:
            if self.runtime_complete:
                result['source'] = 'runtime'
            elif self.runtime is not None and self.runtime.observed:
                result['source'] = 'mixed'
            else:
                result['source'] = 'file'
        elif self.runtime_complete:
            result['source'] = 'runtime'
        elif self.runtime is not None and self.runtime.observed:
            result['source'] = 'mixed'
        else:
            result['source'] = 'unobserved'
        if self.first_touch is not None:
            result['first_touch'] = self.first_touch
        return result


SectionSnapshot = SectionEvidence


class RuntimeView:
    """Combine an ELF file with a runtime memory snapshot.

    The view reads file-backed data from the ELF stream and overlays only the
    runtime ranges that were actually observed.  It never creates a second
    resident copy of the ELF image.
    """

    def __init__(
        self,
        elf: ELFFile,
        memory: RuntimeMemory | None = None,
        *,
        runtime: RuntimeMemory | None = None,
        core: RuntimeMemory | None = None,
    ) -> None:
        if memory is None:
            memory = runtime if runtime is not None else core
        self.elf = elf
        selected = memory if memory is not None else elf.memory
        self.memory = RuntimeMemory.coerce(
            selected, load_time=getattr(elf, 'load_time', None))

    def _memory(self, memory: RuntimeMemory | None) -> RuntimeMemory | None:
        return memory if memory is not None else self.memory

    def read_runtime(self, address: int, size: int,
                     memory: RuntimeMemory | None = None) -> MemoryRead | None:
        source = self._memory(memory)
        if source is None:
            return None
        return source.read_partial(address, size)

    def section_evidence(self, section: Section | str,
                         memory: RuntimeMemory | None = None,
                         *,
                         include_file_data: bool = False) -> SectionEvidence:
        if isinstance(section, str):
            found = self.elf.get_section_by_name(section)
            if found is None:
                raise KeyError(f'no such section: {section!r}')
            section = found

        file_backed = section.has_file_data
        file_data = None
        if include_file_data and file_backed:
            file_data = section.file_data()
        runtime = self.read_runtime(section['sh_addr'], section.data_size,
                                    memory)
        return SectionEvidence(
            section=section,
            address=section['sh_addr'],
            size=section.data_size,
            section_type=section['sh_type'],
            file_offset=section['sh_offset'],
            file_size=section['sh_size'],
            file_backed=file_backed,
            runtime=runtime,
            file_data=file_data,
        )

    def section_data(self, section: Section | str,
                     memory: RuntimeMemory | None = None) -> bytes | None:
        evidence = self.section_evidence(section, memory)
        runtime = evidence.runtime
        if evidence.file_backed:
            file_bytes = evidence.section.file_data()
            if runtime is None or not runtime.observed:
                return file_bytes
            if runtime.complete and runtime.data is not None:
                return runtime.data
            # Sparse runtime evidence still overrides the corresponding file
            # bytes; unobserved file-backed bytes remain valid file data.
            result = bytearray(file_bytes)
            for piece in runtime.observed:
                start = piece.address - evidence.address
                result[start:start + piece.size] = piece.data
            return bytes(result)

        # SHT_NOBITS has no bytes in the file.  Do not fill holes with zeroes.
        return runtime.data if runtime is not None else None

    data = section_data
    evidence = section_evidence


RuntimeImage = RuntimeView


@dataclass(frozen=True)
class WatchPoint:
    """One address to observe in a snapshot."""

    address: int
    size: int = 1
    name: str | None = None
    section: str | None = None
    offset: int | None = None

    def __post_init__(self) -> None:
        if self.address < 0 or self.size < 0:
            raise ValueError('watch point address and size must be non-negative')

    @classmethod
    def from_spec(cls, spec: str, elf: ELFFile | None = None) -> WatchPoint:
        """Parse ``ADDRESS[:SIZE][@NAME]`` or ``SECTION:OFFSET[:SIZE][@NAME]``."""
        body = spec
        name = None
        if '@' in body:
            body, name = body.rsplit('@', 1)
        fields = body.split(':')

        def to_int(value: str) -> int:
            try:
                return int(value, 0)
            except ValueError:
                return int(value, 16)

        def is_int(value: str) -> bool:
            try:
                to_int(value)
            except ValueError:
                return False
            return True

        if is_int(fields[0]):
            address = to_int(fields[0])
            size = to_int(fields[1]) if len(fields) > 1 else 1
            return cls(address, size, name)
        if len(fields) < 2:
            raise ValueError(f'watch point {spec!r} needs a section offset')
        if elf is None:
            raise ValueError('section-relative watch points need an ELFFile')
        section = elf.get_section_by_name(fields[0])
        if section is None:
            raise ValueError(f'no such section: {fields[0]!r}')
        offset = to_int(fields[1])
        size = to_int(fields[2]) if len(fields) > 2 else 1
        return cls(section['sh_addr'] + offset, size, name, fields[0], offset)


@dataclass
class WatchObservation:
    """A compact record of a set of watch points."""

    timestamp: float
    run_id: str | None
    records: list[dict[str, Any]]

    def to_dict(self) -> dict[str, Any]:
        result: dict[str, Any] = {
            'timestamp': self.timestamp,
            'records': self.records,
        }
        if self.run_id is not None:
            result['run'] = self.run_id
        return result


class WatchWindow:
    """A bounded local observation window over selected addresses.

    The window records only the requested bytes.  For eighty ordinary watch
    points the resulting JSON is a few kilobytes, well below the one-megabyte
    reporting budget.
    """

    def __init__(
        self,
        points: Iterable[WatchPoint | int | tuple[int, int] | tuple[int, int, str]] = (),
        *,
        elf: ELFFile | None = None,
        memory: RuntimeMemory | None = None,
        run_id: str | None = None,
    ) -> None:
        self.elf = elf
        self.memory = memory
        self.run_id = run_id
        self._points: list[WatchPoint] = []
        self.first_touch: dict[tuple[int, int], float] = {}
        if isinstance(points, (int, WatchPoint)) or (
                isinstance(points, tuple) and points and
                isinstance(points[0], int)):
            points = [points]  # type: ignore[list-item]
        for point in points:
            self.add(point)

    @classmethod
    def from_file(
        cls,
        path: str,
        *,
        elf: ELFFile | None = None,
        memory: RuntimeMemory | None = None,
        run_id: str | None = None,
    ) -> WatchWindow:
        """Load one watch point per non-comment line from ``path``."""
        points: list[WatchPoint] = []
        with open(path, encoding='utf-8') as stream:
            for line in stream:
                line = line.split('#', 1)[0].strip()
                if not line:
                    continue
                fields = line.replace(',', ' ').split()
                if len(fields) >= 2 and not fields[0].startswith(
                        ('0x', '0X')) and not fields[0].isdigit():
                    spec = f'{fields[0]}:{fields[1]}'
                    if len(fields) >= 3 and fields[2].isdigit():
                        spec += f':{fields[2]}'
                        if len(fields) >= 4:
                            spec += f'@{fields[3]}'
                    elif len(fields) >= 3:
                        spec += f'@{fields[2]}'
                else:
                    spec = fields[0]
                    if len(fields) >= 2:
                        spec += f':{fields[1]}'
                    if len(fields) >= 3:
                        spec += f'@{fields[2]}'
                points.append(WatchPoint.from_spec(spec, elf))
        return cls(points, elf=elf, memory=memory, run_id=run_id)

    @property
    def points(self) -> tuple[WatchPoint, ...]:
        return tuple(self._points)

    def add(self, point: WatchPoint | int | tuple[int, int] |
            tuple[int, int, str]) -> WatchPoint:
        if isinstance(point, int):
            point = WatchPoint(point)
        elif isinstance(point, tuple) and not isinstance(point, WatchPoint):
            if len(point) == 2:
                point = WatchPoint(point[0], point[1])
            elif len(point) == 3:
                point = WatchPoint(point[0], point[1], point[2])
            else:
                raise ValueError('watch point tuples must have 2 or 3 items')
        assert isinstance(point, WatchPoint)
        self._points.append(point)
        return point

    def _read_file(self, address: int, size: int) -> bytes | None:
        if self.elf is None or size < 0:
            return None
        from ..common.utils import stream_read
        for offset in self.elf.address_offsets(address, size):
            try:
                return stream_read(self.elf.stream, offset, size)
            except (ELFParseError, ValueError, OSError):
                return None
        return None

    def observe(
        self,
        memory: RuntimeMemory | None = None,
        *,
        at: float | None = None,
        run_id: str | None = None,
    ) -> WatchObservation:
        source = memory if memory is not None else self.memory
        if source is None and self.elf is not None:
            source = self.elf.memory
        timestamp = time.time() if at is None else at
        records: list[dict[str, Any]] = []

        for point in self._points:
            file_value = self._read_file(point.address, point.size)
            runtime = (source.read_partial(point.address, point.size)
                       if source is not None else None)
            runtime_complete = runtime is not None and runtime.complete

            record: dict[str, Any] = {
                'address': hex(point.address),
                'address_int': point.address,
                'size': point.size,
                'file_value': (file_value.hex()
                               if file_value is not None else None),
                'present_in_file': file_value is not None,
            }
            if run_id is not None:
                record['run'] = run_id
            elif self.run_id is not None:
                record['run'] = self.run_id
            if point.name is not None:
                record['name'] = point.name
            if point.section is not None:
                record['section'] = point.section
            if point.offset is not None:
                record['offset'] = point.offset

            if runtime_complete:
                value = runtime.data
                record.update({
                    'value': value.hex() if value is not None else None,
                    'runtime_value': (value.hex()
                                      if value is not None else None),
                    'observed': True,
                    'source': 'runtime',
                    'sampled_at': timestamp,
                    'runtime_only': file_value is None,
                })
                if runtime is not None:
                    record['runtime'] = runtime.to_dict()
                    record['unobserved'] = []
                if runtime.first_touch is not None:
                    record['first_touch'] = runtime.first_touch
            elif file_value is not None:
                record.update({
                    'value': file_value.hex(),
                    'runtime_value': None,
                    'observed': True,
                    'source': 'file',
                    'runtime_only': False,
                })
                if runtime is not None:
                    record['runtime'] = runtime.to_dict()
            else:
                record.update({
                    'value': None,
                    'runtime_value': None,
                    'observed': False,
                    'source': 'unobserved',
                    'sampled_at': timestamp,
                    'runtime_only': False,
                })
                if runtime is not None:
                    record['runtime'] = runtime.to_dict()
                    record['unobserved'] = [
                        gap.to_dict() for gap in runtime.unobserved]

            if record.get('observed') and record.get('source') == 'runtime':
                key = (point.address, point.size)
                candidate = record.get('first_touch', timestamp)
                if source is not None:
                    candidate = max(float(candidate), source.load_time)
                if key not in self.first_touch:
                    self.first_touch[key] = float(candidate)
                record['first_touch'] = self.first_touch[key]

            raw_value = (runtime.data if runtime_complete else file_value)
            record['value_bytes'] = (list(raw_value)
                                     if raw_value is not None else None)
            if (raw_value is not None and point.size and point.size <= 8 and
                    self.elf is not None):
                byteorder = 'little' if self.elf.little_endian else 'big'
                record['value_uint'] = int.from_bytes(raw_value, byteorder)
            elif point.size and point.size <= 8 and self.elf is not None:
                record['value_uint'] = None

            records.append(record)

        return WatchObservation(timestamp, run_id if run_id is not None
                                else self.run_id, records)

    def to_dict(self) -> dict[str, Any]:
        return {
            'run': self.run_id,
            'first_touch': {
                f'{address:#x}+{size:#x}': timestamp
                for (address, size), timestamp in self.first_touch.items()
            },
            'points': [
                {
                    'address': hex(point.address),
                    'size': point.size,
                    **({'name': point.name} if point.name is not None else {}),
                    **({'section': point.section}
                       if point.section is not None else {}),
                    **({'offset': point.offset}
                       if point.offset is not None else {}),
                }
                for point in self._points
            ],
        }


ObservationWindow = WatchWindow
LocalObservationWindow = WatchWindow
ProbeWindow = WatchWindow


@dataclass
class RuntimeRun:
    """Runtime observations belonging to one cold boot."""

    id: str
    elf: ELFFile | None
    memory: RuntimeMemory | None
    load_time: float
    samples: list[WatchObservation] = field(default_factory=list)
    first_touch: dict[tuple[int, int], float] = field(default_factory=dict)

    @classmethod
    def from_memory(cls, id: str, elf: ELFFile,
                    memory: RuntimeMemory,
                    *, load_time: float | None = None) -> RuntimeRun:
        return cls(id, elf, memory,
                   memory.load_time if load_time is None else load_time)

    @classmethod
    def from_core(cls, id: str, elf: ELFFile,
                  core: ELFFile | str | bytes | os.PathLike[str] | IO[bytes],
                  *, load_time: float | None = None,
                  captured_at: float | None = None) -> RuntimeRun:
        memory = RuntimeMemory.from_core(
            core, load_time=load_time, captured_at=captured_at, name=id)
        return cls(id, elf, memory,
                   memory.load_time if load_time is None else load_time)

    def observe(
        self,
        points: Iterable[WatchPoint | int | tuple[int, int] | tuple[int, int, str]],
        *,
        at: float | None = None,
    ) -> WatchObservation:
        window = WatchWindow(points, elf=self.elf, memory=self.memory,
                             run_id=self.id)
        observation = window.observe(at=at, run_id=self.id)
        for point, record in zip(window.points, observation.records):
            key = (point.address, point.size)
            candidate = record.get('first_touch', at)
            if candidate is None:
                continue
            first = self.first_touch.get(key)
            candidate = max(float(candidate), self.load_time)
            if first is None:
                self.first_touch[key] = candidate
            record['first_touch'] = self.first_touch[key]
        self.samples.append(observation)
        return observation

    def to_dict(self) -> dict[str, Any]:
        return {
            'id': self.id,
            'load_time': self.load_time,
            'first_touch': {
                f'{address:#x}+{size:#x}': timestamp
                for (address, size), timestamp in self.first_touch.items()
            },
            'memory': (self.memory.to_dict()
                       if self.memory is not None else None),
            'samples': [sample.to_dict() for sample in self.samples],
        }


def section_evidence(
    elf: ELFFile,
    section: Section | str,
    memory: RuntimeMemory | None = None,
    *,
    include_file_data: bool = False,
) -> SectionEvidence:
    """Convenience wrapper for :meth:`RuntimeView.section_evidence`."""
    return RuntimeView(elf, memory).section_evidence(
        section, include_file_data=include_file_data)


def read_section(
    elf: ELFFile,
    section: Section | str,
    memory: RuntimeMemory | None = None,
) -> bytes | None:
    """Read effective section bytes with runtime values overlaid."""
    return RuntimeView(elf, memory).section_data(section)


# Descriptive aliases for embedders that model the same concepts with
# different vocabulary.
RuntimeRegion = MemoryRegion
MemoryImage = RuntimeMemory
MemorySnapshot = RuntimeMemory
CoreMemory = RuntimeMemory
ProcessMemory = RuntimeMemory
RuntimeMemoryView = RuntimeView
RuntimeSection = SectionEvidence
SectionData = SectionEvidence
Observation = WatchObservation
Watch = WatchWindow
MemoryView = RuntimeMemory
ElfCoreMemory = RuntimeMemory

# Small convenience aliases on RuntimeMemory itself.
__all__ = [
    'AddressRange',
    'CoreMemory',
    'ElfCoreMemory',
    'LocalObservationWindow',
    'MemoryImage',
    'MemoryRange',
    'MemoryRead',
    'MemoryRegion',
    'MemorySnapshot',
    'MemoryView',
    'Observation',
    'ObservationWindow',
    'ObservedBytes',
    'ProbeWindow',
    'ProcessMemory',
    'RuntimeImage',
    'RuntimeMemory',
    'RuntimeMemoryError',
    'RuntimeMemoryView',
    'RuntimeRegion',
    'RuntimeRun',
    'RuntimeSection',
    'RuntimeView',
    'SectionData',
    'SectionEvidence',
    'SectionSnapshot',
    'UnobservedMemoryError',
    'Watch',
    'WatchObservation',
    'WatchPoint',
    'WatchWindow',
    'read_section',
    'section_evidence',
]

