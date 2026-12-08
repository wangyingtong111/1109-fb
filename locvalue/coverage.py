"""Byte- and bit-level coverage tracking with full provenance.

A :class:`CoverageMap` represents the reconstructed object as a sequence of
:class:`ObservedByte` slots. Each slot independently remembers whether it is
observed, why it is missing if it is not, and exactly which register or memory
read produced it. Partial pieces (:dfn:`DW_OP_bit_piece`) mark only the
relevant bits, preserving partial precision instead of rounding up to whole
bytes.

Two source shapes are modelled, matching the two ways DWARF location
expressions deliver data:

* integer sources - registers and ``DW_OP_stack_value`` results - addressed by
  bit index from the least-significant bit of the source value;
* byte sources - memory reads and ``DW_OP_implicit_value`` blobs - addressed by
  byte offset, with bit 0 being the least-significant bit of the lowest
  addressed byte (DWARF v5 bit-piece semantics).
"""
from __future__ import annotations

from dataclasses import dataclass, field

from .model import LocationKind, ObservationStatus, SourceInfo


@dataclass
class ObservedByte:
    """One byte slot of the reconstructed object.

    ``value`` is only meaningful for bits set in ``observed_bitmask``
    (bit 0 is the least-significant bit). Missing bits stay zero and their
    reason is recorded in ``status``. A register that genuinely reads zero is
    indistinguishable in ``value`` from an unobserved byte, but its presence is
    established by the mask, never by ``value != 0``.
    """

    object_offset: int
    value: int = 0
    observed_bitmask: int = 0x00
    status: ObservationStatus = ObservationStatus.NOT_COLLECTED
    sources: list[SourceInfo] = field(default_factory=list)

    def is_fully_observed(self) -> bool:
        return self.observed_bitmask == 0xFF

    def observed_bit_count(self) -> int:
        return self.observed_bitmask.bit_count()


@dataclass
class PieceEvidence:
    """Outcome of evaluating one DW_OP_piece / DW_OP_bit_piece segment."""

    piece_index: int
    object_bit_offset: int
    bit_size: int
    observed_bits: int
    status: ObservationStatus
    kind: LocationKind
    detail: str = ''
    sources: tuple[SourceInfo, ...] = ()


@dataclass
class ResolvedPiece:
    """A resolved piece with its raw value bytes and per-bit provenance."""

    piece_index: int
    object_byte_offset: int
    object_bit_offset: int
    bit_size: int
    value_bytes: bytes
    observed_mask: bytes
    evidence: PieceEvidence


class CoverageMap:
    """Accumulates piece writes into one object, retaining provenance."""

    def __init__(self, size_bytes: int) -> None:
        if size_bytes < 0:
            raise ValueError('object size must be non-negative')
        self._size = size_bytes
        self._slots = [ObservedByte(object_offset=i) for i in range(size_bytes)]

    @property
    def size_bytes(self) -> int:
        return self._size

    def slots(self) -> list[ObservedByte]:
        return self._slots

    def _slot(self, object_byte_offset: int) -> ObservedByte:
        if not 0 <= object_byte_offset < self._size:
            raise IndexError(
                f'piece byte offset {object_byte_offset} falls outside the '
                f'{self._size}-byte object')
        return self._slots[object_byte_offset]

    def mark_missing(
        self,
        object_bit_offset: int,
        bit_size: int,
        status: ObservationStatus,
    ) -> None:
        """Record a range that has no provable value, with the reason.

        Already-observed bits are never overwritten. A stronger reason
        (optimized-out / unsupported) is never downgraded to a weaker one.
        """
        if status is ObservationStatus.OBSERVED:
            raise ValueError('mark_missing requires a non-observed status')
        for bit in range(object_bit_offset, object_bit_offset + bit_size):
            byte_index, bit_in_byte = divmod(bit, 8)
            slot = self._slot(byte_index)
            if slot.observed_bitmask & (1 << bit_in_byte):
                continue
            # OBSERVED slots are skipped above. Among missing states, never
            # downgrade a stronger reason: only a plain NOT_COLLECTED slot is
            # overwritten, and a NOT_COLLECTED mark never replaces a stronger
            # one.
            if slot.status is ObservationStatus.NOT_COLLECTED:
                slot.status = status

    def record_integer_piece(
        self,
        object_bit_offset: int,
        bit_size: int,
        value: int,
        source_bit_start: int,
        kind: LocationKind,
        piece_index: int,
        register_number: int | None = None,
        register_name: str | None = None,
    ) -> PieceEvidence:
        """Record a piece whose source is an integer (register / stack value).

        Bit ``k`` of the piece is bit ``source_bit_start + k`` of ``value``,
        counted from the least-significant bit.
        """
        self._check_range(object_bit_offset, bit_size)
        observed = 0
        used_sources: list[SourceInfo] = []
        for k in range(bit_size):
            source_bit = source_bit_start + k
            bit_value = (value >> source_bit) & 1
            evidence = self._write_bit(object_bit_offset + k, bit_value)
            source = SourceInfo(
                kind=kind,
                byte_offset=source_bit // 8,
                register=register_number,
                register_name=register_name,
            )
            self._attach_source(evidence, source, used_sources)
            observed += 1
        return PieceEvidence(
            piece_index=piece_index,
            object_bit_offset=object_bit_offset,
            bit_size=bit_size,
            observed_bits=observed,
            status=ObservationStatus.OBSERVED,
            kind=kind,
            sources=tuple(used_sources),
        )

    def record_bytes_piece(
        self,
        object_bit_offset: int,
        bit_size: int,
        source_bytes: bytes,
        source_bit_start: int,
        kind: LocationKind,
        piece_index: int,
        base_address: int | None = None,
    ) -> PieceEvidence:
        """Record a piece whose source is a byte string (memory / implicit).

        Bit 0 of the source is the least-significant bit of its lowest
        addressed byte, matching DWARF v5 bit-piece addressing.
        """
        self._check_range(object_bit_offset, bit_size)
        observed = 0
        used_sources: list[SourceInfo] = []
        for k in range(bit_size):
            source_bit = source_bit_start + k
            source_byte_index, bit_in_byte = divmod(source_bit, 8)
            if source_byte_index >= len(source_bytes):
                break
            bit_value = (source_bytes[source_byte_index] >> bit_in_byte) & 1
            self._write_bit(object_bit_offset + k, bit_value)
            if kind is LocationKind.MEMORY:
                source = SourceInfo(
                    kind=LocationKind.MEMORY,
                    byte_offset=source_byte_index,
                    address=(base_address or 0) + source_byte_index,
                )
            else:
                source = SourceInfo(
                    kind=LocationKind.IMPLICIT,
                    byte_offset=source_byte_index,
                )
            slot = self._slot((object_bit_offset + k) // 8)
            if source not in slot.sources:
                slot.sources.append(source)
            if source not in used_sources:
                used_sources.append(source)
            observed += 1

        status = (
            ObservationStatus.OBSERVED
            if observed == bit_size
            else ObservationStatus.NOT_COLLECTED
        )
        if observed < bit_size:
            self.mark_missing(
                object_bit_offset + observed,
                bit_size - observed,
                ObservationStatus.NOT_COLLECTED,
            )
        return PieceEvidence(
            piece_index=piece_index,
            object_bit_offset=object_bit_offset,
            bit_size=bit_size,
            observed_bits=observed,
            status=status,
            kind=kind,
            sources=tuple(used_sources),
        )

    def _check_range(self, object_bit_offset: int, bit_size: int) -> None:
        if bit_size <= 0:
            raise ValueError('a piece must cover at least one bit')
        end_bit = object_bit_offset + bit_size
        if end_bit > self._size * 8:
            raise IndexError(
                f'piece ending at bit {end_bit} exceeds object of '
                f'{self._size * 8} bits')

    def _write_bit(self, global_bit: int, bit_value: int) -> ObservedByte:
        byte_index, bit_in_byte = divmod(global_bit, 8)
        slot = self._slot(byte_index)
        mask = 1 << bit_in_byte
        slot.value = (slot.value & ~mask) | (bit_value << bit_in_byte)
        slot.observed_bitmask |= mask
        slot.status = ObservationStatus.OBSERVED
        return slot

    @staticmethod
    def _attach_source(
        slot: ObservedByte,
        source: SourceInfo,
        used_sources: list[SourceInfo],
    ) -> None:
        if source not in slot.sources:
            slot.sources.append(source)
        if source not in used_sources:
            used_sources.append(source)

    def observed_bits(self) -> int:
        return sum(slot.observed_bit_count() for slot in self._slots)

    def total_bits(self) -> int:
        return self._size * 8

    def value_bytes(self) -> bytes:
        """Observed values with unobserved bits zero-filled."""
        return bytes(slot.value for slot in self._slots)

    def observed_mask_bytes(self) -> bytes:
        """Per-byte bitmask of proven bits, lowest object offset first."""
        return bytes(slot.observed_bitmask for slot in self._slots)

    def piece_bytes(self, object_bit_offset: int, bit_size: int) -> tuple[bytes, bytes]:
        """Slice value and mask for one object-relative bit range."""
        values = bytearray()
        masks = bytearray()
        start_byte = object_bit_offset // 8
        end_byte = (object_bit_offset + bit_size + 7) // 8
        for byte_index in range(start_byte, end_byte):
            slot = self._slot(byte_index)
            values.append(slot.value)
            masks.append(slot.observed_bitmask)
        return bytes(values), bytes(masks)

    def overall_status(self) -> ObservationStatus:
        if not self._slots:
            return ObservationStatus.OPTIMIZED_OUT
        if all(slot.is_fully_observed() for slot in self._slots):
            return ObservationStatus.OBSERVED
        if all(
            slot.observed_bitmask == 0
            and slot.status is ObservationStatus.OPTIMIZED_OUT
            for slot in self._slots
        ):
            return ObservationStatus.OPTIMIZED_OUT
        if all(
            slot.observed_bitmask == 0
            and slot.status is ObservationStatus.UNSUPPORTED_EXPR
            for slot in self._slots
        ):
            return ObservationStatus.UNSUPPORTED_EXPR
        return ObservationStatus.NOT_COLLECTED


def coverage_from_bytes(size_bytes: int, value: bytes) -> CoverageMap:
    """Build a fully-observed map from raw bytes (mainly used by tests)."""
    if len(value) != size_bytes:
        raise ValueError('value length must match size_bytes')
    map_ = CoverageMap(size_bytes)
    for offset, byte in enumerate(value):
        slot = map_.slots()[offset]
        slot.value = byte
        slot.observed_bitmask = 0xFF
        slot.status = ObservationStatus.OBSERVED
        slot.sources.append(
            SourceInfo(kind=LocationKind.IMPLICIT, byte_offset=offset))
    return map_
