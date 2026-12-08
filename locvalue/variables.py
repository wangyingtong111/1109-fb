"""DWARF-facing layer: locate variables and turn snapshots into reports.

This module is the bridge between raw pyelftools DIEs and the evaluator in
:mod:`locvalue.engine`. It knows how to:

* pick the location-list entry active at a stopped program counter (v2-v5);
* resolve a variable's byte size and the byte/bit layout of its members;
* drive :class:`~locvalue.engine.LocationEvaluator` against a
  :class:`~locvalue.engine.Snapshot`;
* emit :class:`~locvalue.model.ReconstructionReport` objects that keep the
  original location expression bytes and their textual form for re-reading.
"""
from __future__ import annotations

from dataclasses import dataclass

from elftools.common.utils import bytes2str
from elftools.dwarf.descriptions import describe_DWARF_expr, set_global_machine_arch
from elftools.dwarf.dwarf_expr import DWARFExprParser, DWARFExprOp
from elftools.dwarf.locationlists import (
    LocationEntry,
    LocationExpr,
    LocationParser,
)

from .coverage import CoverageMap
from .engine import LimitExceeded, LocationEvaluator, Snapshot
from .model import (
    MemberReport,
    ObservationStatus,
    ReconstructionReport,
)


@dataclass(frozen=True)
class LocationSelector:
    """The location expression selected for one program counter.

    ``raw_expression`` is the untouched DWARF expression blob from the DIE so
    callers can always re-read the original encoding; ``expression_text`` is
    pyelftools' human-readable rendering of the same bytes.
    """

    raw_expression: bytes
    parsed: list[DWARFExprOp]
    expression_text: str
    begin_offset: int | None
    end_offset: int | None
    is_default: bool


@dataclass(frozen=True)
class _MemberLayout:
    name: str
    byte_offset: int
    byte_size: int
    bit_offset: int
    bit_size: int


class VariableResolver:
    """Resolves source variables within one ELF/DWARF context.

    Construct once per ELF file and reuse for every stop. ``dwarfinfo`` is the
    object returned by ``ELFFile.get_dwarf_info()``; ``machine_arch`` is the
    string ``ELFFile.get_machine_arch()`` produces (e.g. ``'x64'``).
    """

    def __init__(
        self,
        dwarfinfo,
        machine_arch: str,
        evaluator: LocationEvaluator | None = None,
    ) -> None:
        self.dwarfinfo = dwarfinfo
        self.machine_arch = machine_arch
        set_global_machine_arch(machine_arch)
        self._location_parser = LocationParser(dwarfinfo.location_lists())
        if evaluator is None:
            little_endian = dwarfinfo.config.little_endian
            address_size = dwarfinfo.config.default_address_size
            evaluator = LocationEvaluator(
                little_endian=little_endian,
                address_size=address_size,
                machine_arch=machine_arch,
            )
        self.evaluator = evaluator
        self._variable_index: dict[str, tuple] = {}
        # Hot-loop caches: DIE lookups, byte sizes and the location selector
        # chosen for a (variable, program counter) pair. Location lists are
        # static per ELF, so the selector is safe to reuse across stops.
        self._size_cache: dict[int, int] = {}
        self._selector_cache: dict[tuple, LocationSelector | None] = {}

    # ------------------------------------------------------------------ #
    # Variable discovery
    # ------------------------------------------------------------------ #
    def find_variable_die(self, name: str):
        """Return the (CU, DIE) pair for a named local/global variable."""
        if name in self._variable_index:
            return self._variable_index[name]
        for cu in self.dwarfinfo.iter_CUs():
            for die in cu.iter_DIEs():
                if die.tag not in ('DW_TAG_variable', 'DW_TAG_formal_parameter'):
                    continue
                attr = die.attributes.get('DW_AT_name')
                if attr is not None and bytes2str(attr.value) == name:
                    pair = (cu, die)
                    self._variable_index[name] = pair
                    return pair
        raise KeyError(f'no DWARF variable named {name!r}')

    # ------------------------------------------------------------------ #
    # Location selection
    # ------------------------------------------------------------------ #
    def select_location(
        self,
        cu,
        die,
        program_counter: int,
    ) -> LocationSelector | None:
        """Choose the location description active at ``program_counter``.

        Returns ``None`` when no location list entry covers the address, which
        DWARF treats as the variable having no storage at that point (typically
        optimized away).
        """
        attr = die.attributes.get('DW_AT_location')
        if attr is None:
            return None
        location = self._location_parser.parse_from_attribute(
            attr, cu['version'], die)

        if isinstance(location, LocationExpr):
            blob = bytes(location.loc_expr)
            return LocationSelector(
                raw_expression=blob,
                parsed=self._parse(cu, blob),
                expression_text=describe_DWARF_expr(
                    blob, cu.structs, cu.cu_offset),
                begin_offset=None,
                end_offset=None,
                is_default=True,
            )

        return self._select_from_list(location, cu, program_counter)

    def _select_from_list(
        self,
        location_list,
        cu,
        program_counter: int,
    ) -> LocationSelector | None:
        default_entry = None
        for entry in location_list:
            if not isinstance(entry, LocationEntry):
                continue
            if entry.begin_offset == -1 and entry.end_offset == -1:
                default_entry = entry
                continue
            if entry.begin_offset <= program_counter < entry.end_offset:
                blob = bytes(entry.loc_expr)
                return LocationSelector(
                    raw_expression=blob,
                    parsed=self._parse(cu, blob),
                    expression_text=describe_DWARF_expr(
                        blob, cu.structs, cu.cu_offset),
                    begin_offset=entry.begin_offset,
                    end_offset=entry.end_offset,
                    is_default=False,
                )
        if default_entry is not None:
            blob = bytes(default_entry.loc_expr)
            return LocationSelector(
                raw_expression=blob,
                parsed=self._parse(cu, blob),
                expression_text=describe_DWARF_expr(
                    blob, cu.structs, cu.cu_offset),
                begin_offset=None,
                end_offset=None,
                is_default=True,
            )
        return None

    @staticmethod
    def _parse(cu, blob: bytes) -> list[DWARFExprOp]:
        return DWARFExprParser(cu.structs).parse_expr(blob)

    # ------------------------------------------------------------------ #
    # Type layout
    # ------------------------------------------------------------------ #
    def variable_size(self, die) -> int:
        """Byte size of the variable, following typedef/qualifier chains."""
        type_die = self._resolve_type(die)
        size_attr = type_die.attributes.get('DW_AT_byte_size')
        if size_attr is None:
            raise ValueError(
                f'variable type {type_die.tag} has no DW_AT_byte_size')
        return int(size_attr.value)

    def member_layout(self, die) -> list[_MemberLayout]:
        """Layout of direct data members for aggregate types."""
        type_die = self._resolve_type(die)
        members: list[_MemberLayout] = []
        if type_die.tag not in ('DW_TAG_structure_type', 'DW_TAG_class_type',
                                'DW_TAG_union_type'):
            return members
        for child in type_die.iter_children():
            if child.tag != 'DW_TAG_member':
                continue
            name_attr = child.attributes.get('DW_AT_name')
            member_name = bytes2str(name_attr.value) if name_attr else '<anon>'
            offset_attr = child.attributes.get('DW_AT_data_member_location')
            byte_offset = int(offset_attr.value) if offset_attr else 0
            member_type = self._resolve_type(child)
            byte_size = int(
                member_type.attributes.get('DW_AT_byte_size').value
                if member_type.attributes.get('DW_AT_byte_size') is not None
                else 0)
            bit_size_attr = child.attributes.get('DW_AT_bit_size')
            if bit_size_attr is not None:
                bit_size = int(bit_size_attr.value)
                bit_offset_attr = child.attributes.get('DW_AT_data_bit_offset')
                if bit_offset_attr is not None:
                    bit_offset = int(bit_offset_attr.value)
                else:
                    fallback = child.attributes.get('DW_AT_bit_offset')
                    bit_offset = byte_offset * 8 + (
                        int(fallback.value) if fallback is not None else 0)
            else:
                bit_size = byte_size * 8
                bit_offset = byte_offset * 8
            members.append(_MemberLayout(
                name=member_name,
                byte_offset=byte_offset,
                byte_size=byte_size,
                bit_offset=bit_offset,
                bit_size=bit_size,
            ))
        return members

    def _resolve_type(self, die):
        current = die.get_DIE_from_attribute('DW_AT_type')
        while current.tag in ('DW_TAG_typedef', 'DW_TAG_const_type',
                              'DW_TAG_volatile_type', 'DW_TAG_restrict_type'):
            if 'DW_AT_type' not in current.attributes:
                break
            current = current.get_DIE_from_attribute('DW_AT_type')
        return current

    # ------------------------------------------------------------------ #
    # End-to-end reconstruction
    # ------------------------------------------------------------------ #
    def reconstruct(
        self,
        name: str,
        program_counter: int,
        snapshot: Snapshot,
        size_override: int | None = None,
    ) -> ReconstructionReport:
        """Reconstruct one variable at one stop and assemble its report."""
        cu, die = self.find_variable_die(name)
        if size_override is not None:
            object_size = size_override
        elif die.offset in self._size_cache:
            object_size = self._size_cache[die.offset]
        else:
            object_size = self.variable_size(die)
            self._size_cache[die.offset] = object_size
        if object_size > self.evaluator.max_object_size:
            raise LimitExceeded(
                'object size', object_size, self.evaluator.max_object_size)

        cache_key = (name, program_counter)
        if cache_key in self._selector_cache:
            selector = self._selector_cache[cache_key]
        else:
            selector = self.select_location(cu, die, program_counter)
            self._selector_cache[cache_key] = selector
        if selector is None:
            coverage = CoverageMap(object_size)
            coverage.mark_missing(
                0, object_size * 8, ObservationStatus.OPTIMIZED_OUT)
            return self._build_report(
                name, program_counter, object_size, coverage, [],
                raw_expression=b'', expression_text='<no location at PC>',
                note='no location list entry covers this program counter',
                die=die)

        coverage, resolved, evidence = self.evaluator.evaluate(
            selector.parsed, snapshot, object_size)
        report = self._build_report(
            name, program_counter, object_size, coverage, evidence,
            raw_expression=selector.raw_expression,
            expression_text=selector.expression_text,
            note='', die=die)
        report.pieces = resolved
        return report

    # ------------------------------------------------------------------ #
    # Report assembly
    # ------------------------------------------------------------------ #
    def _build_report(
        self,
        name: str,
        program_counter: int,
        object_size: int,
        coverage: CoverageMap,
        evidence,
        raw_expression: bytes,
        expression_text: str,
        note: str,
        die,
    ) -> ReconstructionReport:
        report = ReconstructionReport(
            variable_name=name,
            program_counter=program_counter,
            object_size=object_size,
            total_bits=coverage.total_bits(),
            observed_bits=coverage.observed_bits(),
            status=coverage.overall_status(),
            pieces=list(evidence),
            members=[],
            raw_expression=raw_expression,
            expression_text=expression_text,
            note=note,
        )
        report.members = self._member_reports(die, coverage)
        return report

    def _member_reports(
        self,
        die,
        coverage: CoverageMap,
    ) -> list[MemberReport]:
        reports: list[MemberReport] = []
        slots = coverage.slots()
        for layout in self.member_layout(die):
            value = bytearray(layout.byte_size)
            mask = bytearray(layout.byte_size)
            observed_bits = 0
            for bit in range(layout.bit_size):
                global_bit = layout.bit_offset + bit
                byte_index, bit_in_byte = divmod(global_bit, 8)
                local_index, local_bit = divmod(bit, 8)
                if byte_index >= len(slots):
                    continue
                slot = slots[byte_index]
                if slot.observed_bitmask & (1 << bit_in_byte):
                    value[local_index] |= (
                        (slot.value >> bit_in_byte) & 1) << local_bit
                    mask[local_index] |= 1 << local_bit
                    observed_bits += 1
            status = self._member_status(layout, mask, slots)
            reports.append(MemberReport(
                name=layout.name,
                byte_offset=layout.byte_offset,
                byte_size=layout.byte_size,
                bit_size=layout.bit_size,
                observed_bits=observed_bits,
                total_bits=layout.bit_size,
                value_bytes=bytes(value),
                observed_mask=bytes(mask),
                status=status,
            ))
        return reports

    def _member_status(self, layout, mask, slots) -> ObservationStatus:
        if all(byte == 0xFF for byte in mask):
            return ObservationStatus.OBSERVED
        observed = sum(byte.bit_count() for byte in mask)
        if observed == 0:
            start = layout.bit_offset // 8
            end = (layout.bit_offset + layout.bit_size + 7) // 8
            statuses = {
                slots[i].status for i in range(start, min(end, len(slots)))
            }
            if ObservationStatus.UNSUPPORTED_EXPR in statuses:
                return ObservationStatus.UNSUPPORTED_EXPR
            if ObservationStatus.NOT_COLLECTED in statuses:
                return ObservationStatus.NOT_COLLECTED
            return ObservationStatus.OPTIMIZED_OUT
        return ObservationStatus.NOT_COLLECTED

