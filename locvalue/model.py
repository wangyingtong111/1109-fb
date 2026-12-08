"""Status taxonomy and report data structures for locvalue.

The whole point of the package is to keep separate notions that an ordinary
debugger frontend collapses into a single "value unavailable" message:

* a range that the compiled code genuinely no longer represents
  (:data:`ObservationStatus.OPTIMIZED_OUT`);
* a range that the location description points at but whose backing register or
  memory was not included in this particular stop snapshot
  (:data:`ObservationStatus.NOT_COLLECTED`);
* a range described by a DWARF expression construct the evaluator does not
  implement yet (:data:`ObservationStatus.UNSUPPORTED_EXPR`).
"""
from __future__ import annotations

import enum
from dataclasses import dataclass, field


class ObservationStatus(enum.Enum):
    """Lifecycle of a single byte/bit range within a reconstructed object."""

    #: The range is backed by a register or memory read captured in the
    #: snapshot; its value is provably correct.
    OBSERVED = 'observed'

    #: The DWARF location description assigns no storage to this range
    #: (e.g. DW_OP_GNU_uninit, a missing piece, or an empty location list at
    #: the current program point). The compiler has no value to give.
    OPTIMIZED_OUT = 'optimized_out'

    #: Storage exists according to the description, but the snapshot did not
    #: include the required register or did not cover the required memory
    #: interval. Nothing can be claimed about the value.
    NOT_COLLECTED = 'not_collected'

    #: The description uses an expression construct this evaluator cannot
    #: reduce to concrete storage with the available context.
    UNSUPPORTED_EXPR = 'unsupported_expr'


class LocationKind(enum.Enum):
    """Where a resolved piece of an object lives."""

    REGISTER = 'register'
    MEMORY = 'memory'
    IMPLICIT = 'implicit'
    UNKNOWN = 'unknown'


@dataclass(frozen=True)
class SourceInfo:
    """Provenance of a single byte of reconstructed data.

    ``register`` is set for register-backed bytes and ``address`` for
    memory-backed bytes. ``byte_offset`` is the offset of the byte within the
    register value or the absolute runtime address for memory. The location of
    the byte within the reconstructed object is tracked separately by the
    coverage machinery.
    """

    kind: LocationKind
    byte_offset: int
    register: int | None = None
    register_name: str | None = None
    address: int | None = None

    def describe(self) -> str:
        if self.kind is LocationKind.REGISTER:
            if self.register is None:
                return f'computed[{self.byte_offset}]'
            name = self.register_name or f'r{self.register}'
            return f'{name}[{self.byte_offset}]'
        if self.kind is LocationKind.MEMORY:
            return f'*({self.address:#x}+{self.byte_offset})'
        if self.kind is LocationKind.IMPLICIT:
            return f'implicit[{self.byte_offset}]'
        return f'unknown[{self.byte_offset}]'


@dataclass
class MemberReport:
    """Per-member view of what could be proven at one stop.

    ``value_bytes`` holds the raw bytes of the member in target byte order at
    the member's natural object-relative position. Bytes that are not observed
    are zero-filled there, while ``observed_mask`` tells which bits are real,
    so a zero value can never be confused with "not observed".
    """

    name: str
    byte_offset: int
    byte_size: int
    bit_size: int
    observed_bits: int
    total_bits: int
    value_bytes: bytes
    observed_mask: bytes
    status: ObservationStatus
    note: str = ''

    @property
    def missing_bits(self) -> int:
        return self.total_bits - self.observed_bits

    @property
    def is_fully_observed(self) -> bool:
        return self.observed_bits == self.total_bits and self.total_bits > 0

    def provenance_summary(self) -> str:
        return (
            f'{self.name}: {self.observed_bits}/{self.total_bits} bits proven '
            f'({self.status.value})'
        )


@dataclass
class ReconstructionReport:
    """Result of mapping one variable's location onto one stop snapshot."""

    variable_name: str
    program_counter: int
    object_size: int
    total_bits: int
    observed_bits: int
    status: ObservationStatus
    pieces: list = field(default_factory=list)
    members: list[MemberReport] = field(default_factory=list)
    raw_expression: bytes = b''
    expression_text: str = ''
    note: str = ''

    @property
    def missing_bits(self) -> int:
        return self.total_bits - self.observed_bits

    @property
    def is_fully_observed(self) -> bool:
        return self.observed_bits == self.total_bits and self.total_bits > 0

    def provenance_summary(self) -> str:
        return (
            f'{self.variable_name} @ {self.program_counter:#x}: '
            f'{self.observed_bits}/{self.total_bits} bits proven '
            f'({self.status.value})'
        )
