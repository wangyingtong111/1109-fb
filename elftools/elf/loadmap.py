#-------------------------------------------------------------------------------
# elftools: elf/loadmap.py
#
# Physical load placement mapping.
#
# The program headers of an ELF file describe where each loadable segment is
# *declared* to live (p_vaddr/p_paddr) and which file bytes back it
# (p_offset/p_filesz). On embedded targets the actual physical placement of a
# firmware image may differ between board types and between boots: the loader
# emits a per-segment "load record" with the destination range that was really
# used. This module keeps such runtime load records next to the static ELF
# metadata and answers physical-address queries for short sampling windows.
#
# Design points:
#   * Only the (small) segment headers and the load records are kept in
#     memory. File bytes are read lazily, and only for the ranges a query
#     actually touches, so the extra state stays small even for huge images.
#   * Load records are per segment and per boot. Two boots of the same ELF
#     get independent maps; segments placed at the same destination share
#     the same declared source, while segments relocated independently get
#     their own mapping.
#   * Overlapping destination ranges and incomplete load records are legal.
#     A query then returns every attribution that remains possible, each
#     marked as verified or merely still possible, instead of guessing.
#
# This code is in the public domain
#-------------------------------------------------------------------------------
from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from ..common.exceptions import ELFError
from ..common.utils import stream_read

if TYPE_CHECKING:
    from collections.abc import Iterable, Iterator

    from .elffile import ELFFile
    from .segments import Segment


class LoadEvidence:
    """ How strongly an attribution is supported by the available records.
    """
    #: The address is inside a single non-overlapping recorded destination.
    VERIFIED = 'verified'
    #: Several recorded destinations cover the address; none can be ruled out.
    AMBIGUOUS = 'ambiguous'
    #: No load record covers the address; the segment's declared p_paddr is
    #: the only hint available and is therefore unverified.
    UNVERIFIED = 'unverified'


@dataclass(frozen=True)
class _Range:
    """ Half-open physical address range [start, start + size).
    """
    start: int
    size: int

    @property
    def end(self) -> int:
        return self.start + self.size

    def contains(self, address: int) -> bool:
        return self.start <= address < self.end

    def overlaps(self, other: _Range) -> bool:
        return self.start < other.end and other.start < self.end


@dataclass(frozen=True)
class LoadPlacement:
    """ One entry of a boot's load record: a segment and the physical
        destination range into which its file bytes were actually placed.

        Attributes:
            segment_index: index of the segment in the program header table.
            physical_start: first physical address occupied at runtime.
            physical_size: number of physical addresses occupied. Defaults to
                the segment's p_filesz when the record omits it.
            source_offset: file offset of the first byte placed (p_offset).
            source_size: number of file bytes placed (p_filesz).
            vaddr: declared virtual start of the segment (p_vaddr).
            declared_paddr: declared physical start (p_paddr).
    """
    segment_index: int
    physical_start: int
    physical_size: int
    source_offset: int
    source_size: int
    vaddr: int
    declared_paddr: int

    @property
    def physical_end(self) -> int:
        return self.physical_start + self.physical_size

    @property
    def physical_range(self) -> _Range:
        return _Range(self.physical_start, self.physical_size)

    def contains(self, address: int) -> bool:
        return self.physical_start <= address < self.physical_end


@dataclass(frozen=True)
class LoadAttribution:
    """ Result of attributing one physical address to ELF contents.

        Attributes:
            address: the queried physical address.
            evidence: one of the LoadEvidence constants.
            segment_index: program header index of the attributed segment.
            file_offset: file offset backing the address, or None when the
                address falls in the zero-filled tail (p_memsz > p_filesz).
            vaddr: virtual address corresponding to the physical address.
            physical_start: start of the recorded destination range.
            physical_size: size of the recorded destination range.
            source_size_remaining: file-backed bytes still available from
                this address up to the segment's p_filesz boundary (0 inside
                the zero-filled tail).
            complete: whether the owning load map had a record for every
                loadable segment; False flags incomplete evidence.
    """
    address: int
    evidence: str
    segment_index: int
    file_offset: int | None
    vaddr: int
    physical_start: int
    physical_size: int
    source_size_remaining: int
    complete: bool

    @property
    def is_verified(self) -> bool:
        return self.evidence == LoadEvidence.VERIFIED

    @property
    def physical_end(self) -> int:
        return self.physical_start + self.physical_size

    def read_bytes(self, stream: Any, size: int = 1) -> bytes:
        """ Read up to |size| file bytes backing this attribution.

            Bytes past the segment's file-backed portion (its zero-filled
            BSS tail) are returned as zero bytes, mirroring what the loader
            places in memory. Only the requested file range is read.
        """
        if size <= 0:
            raise ValueError('size must be positive')
        if self.file_offset is None:
            return b'\x00' * size
        take = min(size, self.source_size_remaining)
        data = stream_read(stream, self.file_offset, take)
        if take < size:
            data += b'\x00' * (size - take)
        return data


def _coerce_record(record: Any, segment: Segment, index: int) -> LoadPlacement:
    """ Build a LoadPlacement from user-supplied record data.

        The record may be:
          * an int giving only the destination start;
          * a (start, size) pair/tuple;
          * a mapping with physical_start (aliases paddr, physical_address,
            start) and an optional physical_size (alias size).

        The destination size defaults to the segment's p_filesz, which is the
        amount of file bytes a loader actually copies.
    """
    if isinstance(record, int):
        physical_start = record
        physical_size = segment['p_filesz']
    elif isinstance(record, (tuple, list)):
        values = tuple(record)
        if not values:
            raise ELFError(
                f'Load record for segment {index} lacks a physical start')
        physical_start = values[0]
        physical_size = (values[1] if len(values) > 1
                         else segment['p_filesz'])
    elif hasattr(record, 'items'):
        get = record.get
        physical_start = get('physical_start',
                             get('paddr',
                                 get('physical_address',
                                     get('start'))))
        if physical_start is None:
            raise ELFError(
                f'Load record for segment {index} lacks a physical start')
        physical_size = get('physical_size',
                            get('size', segment['p_filesz']))
    else:
        raise ELFError(
            f'Unsupported load record {record!r} for segment {index}')

    if not isinstance(physical_start, int) or physical_start < 0:
        raise ELFError(
            f'Invalid physical start {physical_start!r} for segment {index}')
    if not isinstance(physical_size, int) or physical_size < 0:
        raise ELFError(
            f'Invalid physical size {physical_size!r} for segment {index}')

    return LoadPlacement(
        segment_index=index,
        physical_start=physical_start,
        physical_size=physical_size,
        source_offset=segment['p_offset'],
        source_size=segment['p_filesz'],
        vaddr=segment['p_vaddr'],
        declared_paddr=segment['p_paddr'])


class LoadMap:
    """ The load placement of one ELF image during one local boot.

        A LoadMap binds the PT_LOAD segments of an ELFFile to the physical
        destination ranges recorded by the loader for a single boot. Create
        one map per boot; keep several maps side by side to compare board
        types or boots.

        Args:
            elffile: the ELFFile the records belong to.
            records: per-segment load records, either an iterable following
                the PT_LOAD segment order or a mapping keyed by segment
                index. Each entry is a destination start address, a
                (start, size) pair, or a mapping - see _coerce_record.
                None means no load record is available at all.
            strict: when True, a record pointing at a non-PT_LOAD index
                raises ELFError. When False (the default) such records are
                tolerated and the map is flagged incomplete, so query results
                carry the evidence limitation.
    """

    def __init__(
        self,
        elffile: ELFFile,
        records: Iterable[Any] | dict[int, Any] | None = None,
        *,
        strict: bool = False,
    ) -> None:
        self.elffile = elffile
        self._strict = strict
        self._placements: dict[int, LoadPlacement] = {}
        self._loadable_indices = [i for i, _ in self._load_segments()]
        self._complete = len(self._loadable_indices) == 0
        self._load_records(records)

    #-- construction -------------------------------------------------------

    def _load_segments(self) -> Iterator[tuple[int, Segment]]:
        for i in range(self.elffile.num_segments()):
            segment = self.elffile.get_segment(i)
            if segment['p_type'] == 'PT_LOAD':
                yield i, segment

    def _load_records(
            self, records: Iterable[Any] | dict[int, Any] | None) -> None:
        if records is None:
            self._complete = False
            return

        if isinstance(records, dict):
            indexed: Iterable[tuple[int, Any]] = records.items()
        else:
            # Positional records follow the order of PT_LOAD segments.
            indexed = zip(self._loadable_indices, records, strict=False)

        seen: set[int] = set()
        for index, record in indexed:
            if index not in self._loadable_indices:
                if self._strict:
                    raise ELFError(
                        f'No PT_LOAD segment at index {index}')
                continue
            seen.add(index)
            segment = self.elffile.get_segment(index)
            self._placements[index] = _coerce_record(record, segment, index)

        self._complete = seen.issuperset(self._loadable_indices)

    #-- introspection ------------------------------------------------------

    @property
    def complete(self) -> bool:
        """ True when every PT_LOAD segment has a load record.
        """
        return self._complete

    @property
    def placements(self) -> tuple[LoadPlacement, ...]:
        """ All recorded placements, in segment-index order.
        """
        return tuple(self._placements[i]
                     for i in sorted(self._placements))

    def placement_for_segment(
            self, segment_index: int) -> LoadPlacement | None:
        """ The recorded placement of a segment, or None if the load record
            for that segment is missing.
        """
        return self._placements.get(segment_index)

    def has_overlapping_ranges(self) -> bool:
        """ Whether any two recorded destination ranges overlap.
        """
        ranges = sorted((p.physical_range for p in self._placements.values()),
                        key=lambda r: r.start)
        return any(ranges[i].overlaps(ranges[i + 1])
                   for i in range(len(ranges) - 1))

    def index_size(self) -> int:
        """ Conservative upper bound on the bytes of index/observation state
            held by this map (one machine word per stored dataclass field).
            Segment headers themselves live in the ELFFile and are shared
            with the regular parser.
        """
        return sum(len(LoadPlacement.__dataclass_fields__) * 8
                   for _ in self._placements)

    #-- address queries ----------------------------------------------------

    def physical_to_virtual(self, physical_address: int) -> int | None:
        """ Translate a runtime physical address to its virtual address via
            the recorded placements. None if no recorded destination covers
            the address.
        """
        for placement in self._candidate_placements(physical_address):
            offset = physical_address - placement.physical_start
            return placement.vaddr + offset
        return None

    def physical_to_file_offset(self, physical_address: int) -> int | None:
        """ File offset backing a physical address, or None when the address
            lies in a zero-filled (BSS) tail or is not covered by any record.
        """
        for placement in self._candidate_placements(physical_address):
            offset = physical_address - placement.physical_start
            if offset < placement.source_size:
                return placement.source_offset + offset
            return None
        return None

    def lookup_physical(
            self, physical_address: int) -> tuple[LoadAttribution, ...]:
        """ Attribute one physical address to ELF contents.

            Returns one LoadAttribution per segment whose recorded
            destination (or, failing that, declared p_paddr range) covers the
            address:

            * A unique recorded hit is LoadEvidence.VERIFIED.
            * Overlapping recorded destinations produce one AMBIGUOUS
              attribution per candidate; all are retained.
            * With no recorded hit, segments whose declared p_paddr range
              covers the address are returned as UNVERIFIED.
            * An address in an alignment gap yields an empty tuple.
        """
        candidates = self._candidate_placements(physical_address)
        if candidates:
            evidence = (LoadEvidence.VERIFIED if len(candidates) == 1
                        else LoadEvidence.AMBIGUOUS)
            return tuple(self._make_attribution(physical_address, placement,
                                                evidence)
                         for placement in candidates)

        # Fall back to the static p_paddr declarations - the only evidence
        # left when the load record is absent or incomplete for this area.
        # The occupied span follows p_memsz; file backing still ends at
        # p_filesz and the BSS tail is reported with a None file offset.
        fallback = []
        for index in self._loadable_indices:
            segment = self.elffile.get_segment(index)
            start = segment['p_paddr']
            if start <= physical_address < start + segment['p_memsz']:
                pseudo = LoadPlacement(
                    segment_index=index,
                    physical_start=start,
                    physical_size=segment['p_memsz'],
                    source_offset=segment['p_offset'],
                    source_size=segment['p_filesz'],
                    vaddr=segment['p_vaddr'],
                    declared_paddr=start)
                fallback.append(self._make_attribution(
                    physical_address, pseudo, LoadEvidence.UNVERIFIED))
        return tuple(fallback)

    def lookup_window(
            self, start: int, size: int) -> tuple[LoadAttribution, ...]:
        """ Attribute every address of a short sampling window.

            The window is walked from one destination-range boundary to the
            next, so entering or leaving an overlapping range starts a fresh
            attribution. Within one such stretch the attributions are
            constant and are emitted once at the stretch's first address,
            which keeps small repeated windows cheap. Alignment gaps are
            skipped.
        """
        if size <= 0:
            raise ValueError('window size must be positive')
        window_end = start + size
        boundaries = sorted({
            value
            for placement in self._placements.values()
            for value in (placement.physical_start, placement.physical_end)
            if start < value < window_end})
        boundaries.append(window_end)

        results: list[LoadAttribution] = []
        address = start
        for boundary in boundaries:
            if address >= boundary:
                continue
            attributions = self.lookup_physical(address)
            if attributions:
                results.extend(attributions)
            address = boundary
        return tuple(results)

    def read_physical(self, physical_address: int, size: int) -> bytes:
        """ Read the file bytes the loader placed at a physical range.

            The amount read from the ELF stream is proportional to |size|,
            not to the image size. Bytes in alignment gaps or zero-filled
            BSS tails are returned as zero without touching the stream.
            Ambiguous ranges use the first recorded candidate, matching
            lookup_physical's candidate order.
        """
        if size <= 0:
            raise ValueError('size must be positive')
        chunks: list[bytes] = []
        address = physical_address
        remaining = size
        while remaining:
            candidates = self._candidate_placements(address)
            if not candidates:
                gap = self._gap_length(address, remaining)
                chunks.append(b'\x00' * gap)
                address += gap
                remaining -= gap
                continue
            placement = candidates[0]
            offset_in_seg = address - placement.physical_start
            contiguous = min(remaining,
                             placement.physical_size - offset_in_seg)
            backed = max(0, min(contiguous,
                                placement.source_size - offset_in_seg))
            if backed:
                chunks.append(stream_read(
                    self.elffile.stream,
                    placement.source_offset + offset_in_seg, backed))
            if backed < contiguous:
                chunks.append(b'\x00' * (contiguous - backed))
            address += contiguous
            remaining -= contiguous
        return b''.join(chunks)

    #-- internals ----------------------------------------------------------

    def _candidate_placements(
            self, physical_address: int) -> list[LoadPlacement]:
        return [p for p in self._placements.values()
                if p.contains(physical_address)]

    def _make_attribution(
            self,
            physical_address: int,
            placement: LoadPlacement,
            evidence: str) -> LoadAttribution:
        offset_in_seg = physical_address - placement.physical_start
        file_offset = (placement.source_offset + offset_in_seg
                       if offset_in_seg < placement.source_size else None)
        return LoadAttribution(
            address=physical_address,
            evidence=evidence,
            segment_index=placement.segment_index,
            file_offset=file_offset,
            vaddr=placement.vaddr + offset_in_seg,
            physical_start=placement.physical_start,
            physical_size=placement.physical_size,
            source_size_remaining=(
                max(0, placement.source_size - offset_in_seg)
                if file_offset is not None else 0),
            complete=self._complete)

    def _next_range_start(self, address: int) -> int | None:
        starts = (p.physical_start for p in self._placements.values()
                  if p.physical_start > address)
        return min(starts, default=None)

    def _gap_length(self, address: int, max_length: int) -> int:
        nxt = self._next_range_start(address)
        if nxt is None:
            return max_length
        return min(max_length, nxt - address)


class LoadSession:
    """ Independent LoadMaps for several local boots of the same ELF.

        Each boot gets its own map under a caller-chosen label (e.g. a board
        type or boot sequence number). A session runs the same physical query
        against every boot so the maintenance tool can report the real
        attribution per boot and spot ranges whose placement changed.
    """

    def __init__(self, elffile: ELFFile) -> None:
        self.elffile = elffile
        self._maps: dict[Any, LoadMap] = {}

    def add_boot(
            self,
            label: Any,
            records: Iterable[Any] | dict[int, Any] | None = None,
            *,
            strict: bool = False) -> LoadMap:
        """ Record the load map of one boot under |label| and return it.
        """
        if label in self._maps:
            raise ELFError(f'Boot label {label!r} is already recorded')
        load_map = LoadMap(self.elffile, records, strict=strict)
        self._maps[label] = load_map
        return load_map

    @property
    def boot_labels(self) -> tuple[Any, ...]:
        return tuple(self._maps)

    def get_boot(self, label: Any) -> LoadMap:
        return self._maps[label]

    def lookup_physical(
            self, physical_address: int
    ) -> dict[Any, tuple[LoadAttribution, ...]]:
        """ Run LoadMap.lookup_physical in every boot's map.
        """
        return {label: load_map.lookup_physical(physical_address)
                for label, load_map in self._maps.items()}

    def lookup_window(
            self, start: int, size: int
    ) -> dict[Any, tuple[LoadAttribution, ...]]:
        """ Run LoadMap.lookup_window in every boot's map.
        """
        return {label: load_map.lookup_window(start, size)
                for label, load_map in self._maps.items()}
