"""Snapshot model and the DWARF location expression evaluator.

A :class:`Snapshot` is the narrow runtime surface the evaluator needs: register
values and byte-granular memory reads captured at one debugger stop. It is
intentionally sparse - callers hand over exactly the registers and stack
segments they collected, never the whole process image - and every read is
bounded, so analysing thousands of stops with small active variables never
materialises more memory than the descriptions actually reference.
"""
from __future__ import annotations

import abc
from dataclasses import dataclass, field

from elftools.dwarf.descriptions import describe_reg_name
from elftools.dwarf.dwarf_expr import DWARFExprOp

from .coverage import CoverageMap, PieceEvidence, ResolvedPiece
from .model import LocationKind, ObservationStatus


class LimitExceeded(Exception):
    """Raised when a reconstruction would exceed a caller-imposed bound."""

    def __init__(self, kind: str, requested: int, limit: int) -> None:
        super().__init__(
            f'{kind} {requested} exceeds the configured limit of {limit}')
        self.kind = kind
        self.requested = requested
        self.limit = limit


class Snapshot(abc.ABC):
    """Abstract runtime state captured at a single debugger stop."""

    @abc.abstractmethod
    def register_value(self, register_number: int) -> int | None:
        """Return the register value or ``None`` if it was not collected."""

    @abc.abstractmethod
    def has_register(self, register_number: int) -> bool:
        """Whether the snapshot contains a reading for this register."""

    @abc.abstractmethod
    def read_memory(self, address: int, size: int) -> bytes | None:
        """Return exactly ``size`` bytes from ``address``.

        Implementations return ``None`` when the requested interval is not
        fully covered by the captured segments, rather than padding or
        reading the live process.
        """

    @abc.abstractmethod
    def frame_base(self) -> int | None:
        """Canonical frame base (``DW_AT_frame_base`` result), if known."""

    @abc.abstractmethod
    def cfa(self) -> int | None:
        """Call-frame address for ``DW_OP_call_frame_cfa``, if known."""


@dataclass
class DictSnapshot(Snapshot):
    """Snapshot backed by dictionaries and sparse memory segments.

    ``registers`` maps DWARF register numbers to integer values. A register
    present in the mapping with value ``0`` is still an observed zero - the
    distinction between "read as zero" and "not read" is membership, not the
    value itself.

    ``memory_segments`` maps a base address to the bytes captured there. Reads
    must lie entirely inside one segment; anything else reports ``None``. The
    class never reaches outside the provided segments.
    """

    registers: dict[int, int]
    memory_segments: dict[int, bytes] = field(default_factory=dict)
    frame_base_value: int | None = None
    cfa_value: int | None = None

    def register_value(self, register_number: int) -> int | None:
        return self.registers.get(register_number)

    def has_register(self, register_number: int) -> bool:
        return register_number in self.registers

    def read_memory(self, address: int, size: int) -> bytes | None:
        if size < 0:
            raise ValueError('memory read size must be non-negative')
        if size == 0:
            return b''
        for base, blob in self.memory_segments.items():
            end = base + len(blob)
            if base <= address and address + size <= end:
                start = address - base
                return blob[start:start + size]
        return None

    def frame_base(self) -> int | None:
        return self.frame_base_value

    def cfa(self) -> int | None:
        return self.cfa_value


class _UnsupportedExpression(Exception):
    """The expression uses a construct this evaluator does not implement."""

    def __init__(self, op_name: str, reason: str) -> None:
        super().__init__(f'{op_name}: {reason}')
        self.op_name = op_name
        self.reason = reason


class _NotCollected(Exception):
    """A needed register or memory interval is absent from the snapshot."""

    def __init__(self, detail: str) -> None:
        super().__init__(detail)
        self.detail = detail


class _OptimizedOut(Exception):
    """A piece (or the whole variable) has no location at this point."""

    def __init__(self, detail: str) -> None:
        super().__init__(detail)
        self.detail = detail


class _StackEntry:
    """One evaluated DWARF stack value with provenance."""

    __slots__ = ('value', 'kind', 'register', 'address')

    def __init__(
        self,
        value: int,
        kind: LocationKind,
        register: int | None = None,
        address: int | None = None,
    ) -> None:
        self.value = value
        self.kind = kind
        self.register = register
        self.address = address


# Opcodes the arithmetic stack can reduce. Register producers and the piece
# separators are intercepted directly in the piece evaluator.
_SUPPORTED_STACK_OPS = frozenset({
    'DW_OP_addr', 'DW_OP_const1u', 'DW_OP_const1s', 'DW_OP_const2u',
    'DW_OP_const2s', 'DW_OP_const4u', 'DW_OP_const4s', 'DW_OP_const8u',
    'DW_OP_const8s', 'DW_OP_constu', 'DW_OP_consts', 'DW_OP_plus_uconst',
    'DW_OP_plus', 'DW_OP_minus', 'DW_OP_dup', 'DW_OP_drop',
    'DW_OP_deref', 'DW_OP_deref_size', 'DW_OP_nop',
    'DW_OP_call_frame_cfa', 'DW_OP_fbreg', 'DW_OP_bregx',
    'DW_OP_stack_value', 'DW_OP_implicit_value',
} | {f'DW_OP_lit{i}' for i in range(32)}
  | {f'DW_OP_breg{i}' for i in range(32)})

_REG_OPS = frozenset({f'DW_OP_reg{i}' for i in range(32)})
_BREG_OPS = frozenset({f'DW_OP_breg{i}' for i in range(32)})


def _arithmetic_shift_right(value: int, amount: int) -> int:
    if amount == 0:
        return value
    if value >= 0:
        return value >> amount
    sign_mask = -1 << max(1, value.bit_length())
    return (value >> amount) | (sign_mask & ~((-1) >> amount))


class LocationEvaluator:
    """Evaluates location expressions against one captured snapshot.

    Stateless across calls: construct once with the target description and
    reuse it for many stops, passing a fresh snapshot each time.

    ``little_endian`` selects the target byte order used when interpreting
    memory and register widths. ``machine_arch`` only feeds register-name
    decoration via pyelftools' ``describe_reg_name``; pass ``None`` to keep
    numeric register identifiers.
    """

    def __init__(
        self,
        little_endian: bool,
        address_size: int,
        machine_arch: str | None = None,
        max_object_size: int = 4096,
        max_memory_read: int = 4096,
    ) -> None:
        if address_size not in (1, 2, 4, 8):
            raise ValueError('address_size must be 1, 2, 4 or 8')
        if max_object_size <= 0 or max_memory_read <= 0:
            raise ValueError('limits must be positive')
        self.little_endian = little_endian
        self.address_size = address_size
        self.machine_arch = machine_arch
        self.max_object_size = max_object_size
        self.max_memory_read = max_memory_read

    # ------------------------------------------------------------------ #
    # Capability query
    # ------------------------------------------------------------------ #
    def supports_expression(self, parsed: list[DWARFExprOp]) -> bool:
        """Whether every opcode in ``parsed`` is implemented here."""
        return all(self._op_support(op) is None for op in parsed)

    def _op_support(self, op: DWARFExprOp) -> tuple[str, str] | None:
        name = op.op_name
        if (name in ('DW_OP_GNU_uninit', 'DW_OP_piece',
                     'DW_OP_bit_piece', 'DW_OP_regx')
                or name in _REG_OPS or name in _SUPPORTED_STACK_OPS):
            return None
        return (name, 'opcode is not implemented by locvalue')

    # ------------------------------------------------------------------ #
    # Public entry point
    # ------------------------------------------------------------------ #
    def evaluate(
        self,
        parsed: list[DWARFExprOp],
        snapshot: Snapshot,
        object_size: int,
    ) -> tuple[CoverageMap, list[ResolvedPiece], list[PieceEvidence]]:
        """Reconstruct an ``object_size``-byte object from one snapshot.

        Missing ranges are recorded in the coverage map with a precise status
        rather than raised, so partially observable objects still yield usable
        results. Only bound violations (:class:`LimitExceeded`) propagate.
        """
        if object_size > self.max_object_size:
            raise LimitExceeded('object size', object_size, self.max_object_size)

        coverage = CoverageMap(object_size)
        resolved: list[ResolvedPiece] = []
        evidence: list[PieceEvidence] = []

        if any(op.op_name == 'DW_OP_GNU_uninit' for op in parsed):
            coverage.mark_missing(
                0, object_size * 8, ObservationStatus.OPTIMIZED_OUT)
            return coverage, resolved, evidence

        cursor = 0
        for piece_index, plan in enumerate(self._split_pieces(parsed)):
            piece_evidence = self._evaluate_piece(
                plan, piece_index, cursor, snapshot, coverage, object_size)
            if piece_evidence is None:
                continue
            evidence.append(piece_evidence)
            values, masks = coverage.piece_bytes(
                piece_evidence.object_bit_offset, piece_evidence.bit_size)
            resolved.append(ResolvedPiece(
                piece_index=piece_index,
                object_byte_offset=piece_evidence.object_bit_offset // 8,
                object_bit_offset=piece_evidence.object_bit_offset,
                bit_size=piece_evidence.bit_size,
                value_bytes=values,
                observed_mask=masks,
                evidence=piece_evidence,
            ))
            cursor = piece_evidence.object_bit_offset + piece_evidence.bit_size

        if cursor == 0:
            coverage.mark_missing(
                0, object_size * 8, ObservationStatus.OPTIMIZED_OUT)
        elif cursor < object_size * 8:
            coverage.mark_missing(
                cursor, object_size * 8 - cursor,
                ObservationStatus.OPTIMIZED_OUT)
        return coverage, resolved, evidence

    # ------------------------------------------------------------------ #
    # Piece splitting and geometry
    # ------------------------------------------------------------------ #
    def _split_pieces(self, parsed: list[DWARFExprOp]) -> list[list[DWARFExprOp]]:
        """Group ops into pieces, keeping the separator op with its piece."""
        pieces: list[list[DWARFExprOp]] = []
        current: list[DWARFExprOp] = []
        for op in parsed:
            if op.op_name in ('DW_OP_piece', 'DW_OP_bit_piece'):
                current.append(op)
                pieces.append(current)
                current = []
            else:
                current.append(op)
        if current:
            pieces.append(current)
        return pieces

    def _piece_geometry(
        self,
        ops: list[DWARFExprOp],
        cursor: int,
        object_size: int,
    ) -> tuple[int, int, int]:
        """Return (object_bit_offset, source_bit_start, bit_size).

        A piece without an explicit separator describes the remainder of the
        object from the current cursor, which covers single-location register
        and memory variables.
        """
        last = ops[-1]
        if last.op_name == 'DW_OP_piece':
            return cursor, 0, last.args[0] * 8
        if last.op_name == 'DW_OP_bit_piece':
            source_bit_start, bit_size = last.args
            return cursor, source_bit_start, bit_size
        remaining = max(0, object_size * 8 - cursor)
        return cursor, 0, remaining

    # ------------------------------------------------------------------ #
    # Stack machine for one piece
    # ------------------------------------------------------------------ #
    def _evaluate_piece(
        self,
        ops: list[DWARFExprOp],
        piece_index: int,
        cursor: int,
        snapshot: Snapshot,
        coverage: CoverageMap,
        object_size: int,
    ) -> PieceEvidence | None:
        object_bit_offset, source_bit_start, bit_size = self._piece_geometry(
            ops, cursor, object_size)
        if bit_size <= 0:
            return None

        # First figure out what storage/value this piece describes. The two
        # structural shapes are a bare register producer or an expression that
        # computes an address (optionally dereferenced / made implicit).
        try:
            location = self._resolve_location(ops, snapshot)
        except _OptimizedOut:
            coverage.mark_missing(
                object_bit_offset, bit_size,
                ObservationStatus.OPTIMIZED_OUT)
            return PieceEvidence(
                piece_index=piece_index,
                object_bit_offset=object_bit_offset,
                bit_size=bit_size,
                observed_bits=0,
                status=ObservationStatus.OPTIMIZED_OUT,
                kind=LocationKind.UNKNOWN,
                detail='no location expression for this piece',
            )
        except _NotCollected as exc:
            coverage.mark_missing(
                object_bit_offset, bit_size,
                ObservationStatus.NOT_COLLECTED)
            return PieceEvidence(
                piece_index=piece_index,
                object_bit_offset=object_bit_offset,
                bit_size=bit_size,
                observed_bits=0,
                status=ObservationStatus.NOT_COLLECTED,
                kind=LocationKind.UNKNOWN,
                detail=exc.detail,
            )
        except _UnsupportedExpression as exc:
            coverage.mark_missing(
                object_bit_offset, bit_size,
                ObservationStatus.UNSUPPORTED_EXPR)
            return PieceEvidence(
                piece_index=piece_index,
                object_bit_offset=object_bit_offset,
                bit_size=bit_size,
                observed_bits=0,
                status=ObservationStatus.UNSUPPORTED_EXPR,
                kind=LocationKind.UNKNOWN,
                detail=exc.reason,
            )

        kind = location[0]
        if kind is LocationKind.REGISTER:
            _, register_number, register_name, value = location
            if value is None:
                coverage.mark_missing(
                    object_bit_offset, bit_size,
                    ObservationStatus.NOT_COLLECTED)
                return PieceEvidence(
                    piece_index=piece_index,
                    object_bit_offset=object_bit_offset,
                    bit_size=bit_size,
                    observed_bits=0,
                    status=ObservationStatus.NOT_COLLECTED,
                    kind=LocationKind.REGISTER,
                    detail=f'register {register_name} not in snapshot',
                )
            evidence = coverage.record_integer_piece(
                object_bit_offset=object_bit_offset,
                bit_size=bit_size,
                value=value,
                source_bit_start=source_bit_start,
                kind=LocationKind.REGISTER,
                piece_index=piece_index,
                register_number=register_number,
                register_name=register_name,
            )
            evidence.detail = register_name
            return evidence

        if kind is LocationKind.IMPLICIT:
            _, payload = location
            if isinstance(payload, (bytes, bytearray)):
                evidence = coverage.record_bytes_piece(
                    object_bit_offset=object_bit_offset,
                    bit_size=bit_size,
                    source_bytes=bytes(payload),
                    source_bit_start=source_bit_start,
                    kind=LocationKind.IMPLICIT,
                    piece_index=piece_index,
                )
            else:
                evidence = coverage.record_integer_piece(
                    object_bit_offset=object_bit_offset,
                    bit_size=bit_size,
                    value=int(payload),
                    source_bit_start=source_bit_start,
                    kind=LocationKind.IMPLICIT,
                    piece_index=piece_index,
                )
            return evidence

        # Memory location: dereference the computed address lazily and only for
        # the exact byte span this piece needs.
        _, address = location
        byte_start = source_bit_start // 8
        needed_bytes = (source_bit_start + bit_size + 7) // 8 - byte_start
        if needed_bytes > self.max_memory_read:
            raise LimitExceeded(
                'memory read', needed_bytes, self.max_memory_read)
        blob = snapshot.read_memory(address + byte_start, needed_bytes)
        if blob is None:
            coverage.mark_missing(
                object_bit_offset, bit_size,
                ObservationStatus.NOT_COLLECTED)
            return PieceEvidence(
                piece_index=piece_index,
                object_bit_offset=object_bit_offset,
                bit_size=bit_size,
                observed_bits=0,
                status=ObservationStatus.NOT_COLLECTED,
                kind=LocationKind.MEMORY,
                detail=f'memory [{address + byte_start:#x}..'
                       f'{address + byte_start + needed_bytes:#x}) not collected',
            )
        evidence = coverage.record_bytes_piece(
            object_bit_offset=object_bit_offset,
            bit_size=bit_size,
            source_bytes=blob,
            source_bit_start=source_bit_start - byte_start * 8,
            kind=LocationKind.MEMORY,
            piece_index=piece_index,
            base_address=address + byte_start,
        )
        evidence.detail = f'[{address:#x}]'
        return evidence

    def _resolve_location(
        self,
        ops: list[DWARFExprOp],
        snapshot: Snapshot,
    ) -> tuple:
        """Reduce one piece's ops to (kind, ...) storage description."""
        # Bare register producer: DW_OP_regN / DW_OP_regx, possibly followed by
        # a piece separator (already included) - nothing is pushed.
        producer = [op for op in ops
                    if op.op_name not in ('DW_OP_piece', 'DW_OP_bit_piece')]
        if not producer:
            # A piece separator with no preceding expression is DWARF's way of
            # saying this part of the object has no location: the compiler
            # optimized it away at this program point.
            raise _OptimizedOut('empty piece (no location for this range)')
        if len(producer) == 1 and (
            producer[0].op_name in _REG_OPS
            or producer[0].op_name == 'DW_OP_regx'
        ):
            register_number = self._register_number(producer[0])
            name = self._register_name(register_number)
            if not snapshot.has_register(register_number):
                return (LocationKind.REGISTER, register_number, name, None)
            return (LocationKind.REGISTER, register_number, name,
                    snapshot.register_value(register_number))

        stack: list[_StackEntry] = []
        implicit_blob: bytes | None = None
        for op in producer:
            self._apply_stack_op(op, snapshot, stack)
            if op.op_name == 'DW_OP_implicit_value':
                implicit_blob = bytes(op.args[0])

        if not stack:
            if implicit_blob is not None:
                return (LocationKind.IMPLICIT, implicit_blob)
            raise _UnsupportedExpression(
                producer[-1].op_name if producer else 'DW_OP_nop',
                'expression produced no location value')

        entry = stack[-1]
        if implicit_blob is not None:
            return (LocationKind.IMPLICIT, implicit_blob)
        if entry.kind is LocationKind.IMPLICIT:
            # A plain deref with no stack_value: the integer read from memory
            # is the piece value itself.
            return (LocationKind.IMPLICIT, entry.value)
        if entry.kind is LocationKind.REGISTER:
            # A computed DW_OP_stack_value / deref result. It is an integer
            # source like a register, but has no named hardware register:
            # the None identifiers make that provenance explicit.
            return (LocationKind.REGISTER, None, None, entry.value)
        return (LocationKind.MEMORY, entry.value)

    # ------------------------------------------------------------------ #
    # Stack opcodes
    # ------------------------------------------------------------------ #
    def _apply_stack_op(
        self,
        op: DWARFExprOp,
        snapshot: Snapshot,
        stack: list[_StackEntry],
    ) -> None:
        name = op.op_name
        args = op.args

        if name == 'DW_OP_nop':
            return
        if name == 'DW_OP_dup':
            top = stack[-1]
            stack.append(_StackEntry(top.value, top.kind, top.register,
                                     top.address))
            return
        if name == 'DW_OP_drop':
            stack.pop()
            return
        if name == 'DW_OP_implicit_value':
            stack.append(_StackEntry(0, LocationKind.IMPLICIT))
            return
        if name == 'DW_OP_stack_value':
            # The value on the stack is the actual object value, not an
            # address. No further dereference; keep it as an integer source.
            stack[-1].kind = LocationKind.REGISTER
            stack[-1].register = None
            return

        # Constant producers.
        const = self._constant_for(name, args)
        if const is not None:
            stack.append(_StackEntry(const, LocationKind.MEMORY))
            return

        if name in ('DW_OP_plus_uconst',):
            stack[-1].value += args[0]
            return
        if name == 'DW_OP_plus':
            rhs = stack.pop().value
            stack[-1].value += rhs
            return
        if name == 'DW_OP_minus':
            rhs = stack.pop().value
            stack[-1].value -= rhs
            return

        binary_ops = {
            'DW_OP_and': lambda a, b: a & b,
            'DW_OP_or': lambda a, b: a | b,
            'DW_OP_xor': lambda a, b: a ^ b,
            'DW_OP_shl': lambda a, b: a << b,
            'DW_OP_shr': lambda a, b: a >> b,
            'DW_OP_mul': lambda a, b: a * b,
            'DW_OP_div': lambda a, b: a // b,
            'DW_OP_mod': lambda a, b: a % b,
        }
        if name in binary_ops:
            rhs = stack.pop().value
            lhs = stack[-1].value
            stack[-1].value = binary_ops[name](lhs, rhs)
            return
        if name == 'DW_OP_shra':
            rhs = stack.pop().value
            stack[-1].value = _arithmetic_shift_right(stack[-1].value, rhs)
            return
        if name == 'DW_OP_neg':
            stack[-1].value = -stack[-1].value
            return
        if name == 'DW_OP_not':
            stack[-1].value = ~stack[-1].value
            return
        if name == 'DW_OP_abs':
            stack[-1].value = abs(stack[-1].value)
            return

        if name == 'DW_OP_fbreg':
            base = snapshot.frame_base()
            if base is None:
                raise _UnsupportedExpression(name, 'frame base not provided')
            stack.append(_StackEntry(base + args[0], LocationKind.MEMORY))
            return
        if name == 'DW_OP_call_frame_cfa':
            cfa = snapshot.cfa()
            if cfa is None:
                raise _UnsupportedExpression(name, 'CFA not provided')
            stack.append(_StackEntry(cfa, LocationKind.MEMORY))
            return
        if name in _BREG_OPS or name == 'DW_OP_bregx':
            register_number, offset = self._breg_operand(name, args)
            if not snapshot.has_register(register_number):
                raise _NotCollected(
                    f'base register {self._register_name(register_number)} '
                    'not in snapshot')
            stack.append(_StackEntry(
                snapshot.register_value(register_number) + offset,
                LocationKind.MEMORY))
            return

        if name == 'DW_OP_deref' or name == 'DW_OP_deref_size':
            size = args[0] if name == 'DW_OP_deref_size' else self.address_size
            if size > self.max_memory_read:
                raise LimitExceeded('memory read', size, self.max_memory_read)
            address = stack[-1].value
            blob = snapshot.read_memory(address, size)
            if blob is None:
                raise _NotCollected(
                    f'memory [{address:#x}..{address + size:#x}) '
                    'not collected')
            stack[-1] = _StackEntry(
                int.from_bytes(blob, byteorder=(
                    'little' if self.little_endian else 'big')),
                LocationKind.IMPLICIT)
            return

        raise _UnsupportedExpression(name, 'opcode is not implemented')

    @staticmethod
    def _constant_for(name: str, args: list) -> int | None:
        if name == 'DW_OP_addr':
            return args[0]
        if name.startswith('DW_OP_lit'):
            return int(name[len('DW_OP_lit'):])
        if name in ('DW_OP_const1u', 'DW_OP_const1s', 'DW_OP_const2u',
                    'DW_OP_const2s', 'DW_OP_const4u', 'DW_OP_const4s',
                    'DW_OP_const8u', 'DW_OP_const8s', 'DW_OP_constu',
                    'DW_OP_consts'):
            return args[0]
        return None

    @staticmethod
    def _register_number(op: DWARFExprOp) -> int:
        if op.op_name == 'DW_OP_regx':
            return int(op.args[0])
        return int(op.op_name[len('DW_OP_reg'):])

    @staticmethod
    def _breg_operand(name: str, args: list) -> tuple[int, int]:
        if name == 'DW_OP_bregx':
            return int(args[0]), int(args[1])
        return int(name[len('DW_OP_breg'):]), int(args[0])

    def _register_name(self, register_number: int) -> str:
        if self.machine_arch is None:
            return f'r{register_number}'
        return describe_reg_name(
            register_number, self.machine_arch, default=True)
