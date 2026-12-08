#-------------------------------------------------------------------------------
# elftools: dwarf/callframe.py
#
# DWARF call frame information
#
# Eli Bendersky (eliben@gmail.com)
# This code is in the public domain
#-------------------------------------------------------------------------------
from __future__ import annotations

import copy
import os
from bisect import bisect_right
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from enum import StrEnum
from functools import cached_property
from typing import IO, TYPE_CHECKING, Any, Literal, NamedTuple, cast
from warnings import warn

from ..common.exceptions import DWARFError
from ..common.utils import dwarf_assert, preserve_stream_pos, struct_parse
from ..construct import Struct, Switch
from ..construct.lib.container import Container
from .constants import DW_CFA
from .dwarf_expr import DWARFExprParser
from .enums import DW_EH_encoding_flags
from .structs import DWARFStructs

if TYPE_CHECKING:
    from collections.abc import Callable

    from ..construct.core import Construct
    from ..construct.lib.container import ListContainer


Line = dict[Any, Any]
# TypedDict only supprts `str` as key, but "Line" mixes str|int.
# class Line(TypedDict, total=False):
#     pc: int
#     cfa: CFARule
#     "int": RegisterRule


Augmentation = dict[str | bool, int | Container | Literal[True]]
# TypedDict only supprts `str` as key, but "Stack Frame" is signaled as `True: True`.
# class Augmentation(TypedDict, total=False):
#     length: int
#     LSDA_encoding: int
#     FDE_encoding: int
#     personality: Container
#     "True": Literal[True]


class CallFrameInfo:
    """ DWARF CFI (Call Frame Info)

    Note that this also supports unwinding information as found in .eh_frame
    sections: its format differs slightly from the one in .debug_frame. See
    <http://www.airs.com/blog/archives/460>.

        stream, size:
            A stream holding the .debug_frame section, and the size of the
            section in it.

        address:
            Virtual address for this section. This is used to decode relative
            addresses.

        base_structs:
            The structs to be used as the base for parsing this section.
            Eventually, each entry gets its own structs based on the initial
            length field it starts with. The address_size, however, is taken
            from base_structs. This appears to be a limitation of the DWARFv3
            standard, fixed in v4.
            A discussion I had on dwarf-discuss confirms this.
            So for DWARFv4 we'll take the address size from the CIE header,
            but for earlier versions will use the elfclass of the containing
            file; more sophisticated methods are used by libdwarf and others,
            such as guessing which CU contains which FDEs (based on their
            address ranges) and taking the address_size from those CUs.
    """
    def __init__(
        self,
        stream: IO[bytes],
        size: int,
        address: int,
        base_structs: DWARFStructs,
        for_eh_frame: bool = False,
    ) -> None:
        self.stream = stream
        self.size = size
        self.address = address
        self.base_structs = base_structs
        self.entries: list[CFIEntry | ZERO] | None = None

        # Map between an offset in the stream and the entry object found at this
        # offset. Useful for assigning CIE to FDEs according to the CIE_pointer
        # header field which contains a stream offset.
        self._entry_cache: dict[int, CFIEntry] = {}

        # The .eh_frame and .debug_frame section use almost the same CFI
        # encoding, but there are tiny variations we need to handle during
        # parsing.
        self.for_eh_frame = for_eh_frame

        # Lazily-created, stateless replay helper. It only retains the decoded
        # CFI entries and their address index; it never retains a stop context
        # or a sampled memory object.
        self._unwind_replay: UnwindReplay | None = None

    def get_entries(self) -> list[CFIEntry | ZERO]:
        """ Get a list of entries that constitute this CFI. The list consists
            of CIE or FDE objects, in the order of their appearance in the
            section.
        """
        if self.entries is None:
            self.entries = self._parse_entries()
        return self.entries

    def find_fde_for_pc(self, pc: int) -> FDE | None:
        """Return the FDE covering ``pc``, or None if no FDE covers it.

        ``pc`` is expected to be a link-time (module-relative) address, as
        stored in the CFI section. Use :meth:`replay` for runtime addresses
        that need a load-bias adjustment.
        """
        return self._get_unwind_replay().find_fde_for_pc(pc)

    get_fde_for_pc = find_fde_for_pc

    def _get_unwind_replay(self) -> UnwindReplay:
        if self._unwind_replay is None:
            self._unwind_replay = UnwindReplay(self)
        return self._unwind_replay

    def replay(
        self,
        context: Any = None,
        memory: Any = None,
        *,
        pc: int | None = None,
        registers: Any = None,
        load_bias: int | None = None,
        address_size: int | None = None,
        base: int | None = None,
    ) -> FrameReplayReport:
        """Replay a stop against this section's unwinding rules.

        The optional ``context`` may be a mapping/object containing ``pc``,
        ``registers`` and ``load_bias`` (see :class:`UnwindContext`). A caller
        may instead pass the pieces directly with ``pc``/``registers``.

        ``memory`` is a read-only sample: a mapping from address to bytes, an
        object with a ``read(address, size)`` method, a callable, or a
        :class:`SampleMemory`. Only the bytes needed to recover the previous
        frame's return address (and to evaluate a CFA expression, if any) are
        read. Missing samples are reported; they are never replaced with
        guessed values.
        """
        return self._get_unwind_replay().replay(
            context,
            memory,
            pc=pc,
            registers=registers,
            load_bias=load_bias,
            address_size=address_size,
            base=base)

    replay_unwind = replay
    unwind_replay = replay
    replay_stop = replay
    get_frame_replay = replay
    unwind = replay

    #-------------------------

    def _parse_entries(self) -> list[CFIEntry | ZERO]:
        entries = []
        offset = 0
        while offset < self.size:
            entries.append(self._parse_entry_at(offset))
            offset = self.stream.tell()
        return entries

    def _parse_entry_at(self, offset: int) -> CFIEntry | ZERO:
        """ Parse an entry from self.stream starting with the given offset.
            Return the entry object. self.stream will point right after the
            entry (even if pulled from the cache).
        """
        if offset in self._entry_cache:
            entry = self._entry_cache[offset]
            self.stream.seek(entry.header.length +
                entry.structs.initial_length_field_size(), os.SEEK_CUR)
            return entry

        entry_length: int = struct_parse(
            self.base_structs.the_Dwarf_uint32, self.stream, offset)

        if self.for_eh_frame and entry_length == 0:
            return ZERO(offset)

        dwarf_format = 64 if entry_length == 0xFFFFFFFF else 32

        # Theoretically possible to have a DWARF bitness transition here.
        # DWARF version doesn't matter (CIEs are versioned separately), endianness can't change.
        # The structs are cached though, so no extraneous creation.
        entry_structs = DWARFStructs(
            little_endian=self.base_structs.little_endian,
            dwarf_format=dwarf_format,
            address_size=self.base_structs.address_size)

        # Read the next field to see whether this is a CIE or FDE
        CIE_id: int = struct_parse(
            entry_structs.the_Dwarf_offset, self.stream)

        if self.for_eh_frame:
            is_CIE = CIE_id == 0
        else:
            is_CIE = (
                (dwarf_format == 32 and CIE_id == 0xFFFFFFFF) or
                CIE_id == 0xFFFFFFFFFFFFFFFF)

        # Parse the header, which goes up to and excluding the sequence of
        # instructions.
        if is_CIE:
            header_struct = (entry_structs.EH_CIE_header
                             if self.for_eh_frame else
                             entry_structs.Dwarf_CIE_header)
            header = struct_parse(
                header_struct, self.stream, offset)
        else:
            header = self._parse_fde_header(entry_structs, offset)

        # If the augmentation string is not empty, hope to find a length field
        # in order to skip the data specified augmentation.
        lsda_pointer: int | None = None
        aug_dict: Augmentation | None = None
        if is_CIE:
            aug_bytes, aug_dict = self._parse_cie_augmentation(
                    header, entry_structs)
        else:
            cie = self._parse_cie_for_fde(offset, header, entry_structs)
            assert isinstance(cie, CFIEntry)
            aug_bytes = self._read_augmentation_data(entry_structs)
            lsda_encoding = cast(int, cie.augmentation_dict.get('LSDA_encoding', DW_EH_encoding_flags['DW_EH_PE_omit']))
            if lsda_encoding != DW_EH_encoding_flags['DW_EH_PE_omit']:
                # parse LSDA pointer
                lsda_pointer = self._parse_lsda_pointer(entry_structs,
                                                        self.stream.tell() - len(aug_bytes),
                                                        lsda_encoding)

        # For convenience, compute the end offset for this entry
        end_offset: int = (
            offset + header.length +
            entry_structs.initial_length_field_size())

        # At this point self.stream is at the start of the instruction list
        # for this entry
        instructions = self._parse_instructions(
            entry_structs, self.stream.tell(), end_offset)

        if is_CIE:
            entry = CIE(
                header=header, instructions=instructions, offset=offset,
                augmentation_dict=aug_dict,
                augmentation_bytes=aug_bytes,
                structs=entry_structs)

        else: # FDE
            cie = self._parse_cie_for_fde(offset, header, entry_structs)
            assert isinstance(cie, CIE)
            entry = FDE(
                header=header, instructions=instructions, offset=offset,
                structs=entry_structs, cie=cie,
                augmentation_bytes=aug_bytes,
                lsda_pointer=lsda_pointer,
            )
        self._entry_cache[offset] = entry
        return entry

    def _parse_instructions(
        self,
        structs: DWARFStructs,
        offset: int,
        end_offset: int,
    ) -> list[CallFrameInstruction]:
        """ Parse a list of CFI instructions from self.stream, starting with
            the offset and until (not including) end_offset.
            Return a list of CallFrameInstruction objects.
        """
        instructions = []
        while offset < end_offset:
            raw_opcode: int = struct_parse(structs.the_Dwarf_uint8, self.stream, offset)

            opcode, *args = DW_CFA.parse_raw_opcode(raw_opcode)
            match opcode:
                case DW_CFA.advance_loc | DW_CFA.restore | DW_CFA.nop | DW_CFA.remember_state | DW_CFA.restore_state | DW_CFA.AARCH64_negate_ra_state:
                    pass
                case DW_CFA.offset:
                    args += [struct_parse(structs.the_Dwarf_uleb128, self.stream)]
                case DW_CFA.set_loc:
                    args = [struct_parse(structs.the_Dwarf_target_addr, self.stream)]
                case DW_CFA.advance_loc1:
                    args = [struct_parse(structs.the_Dwarf_uint8, self.stream)]
                case DW_CFA.advance_loc2:
                    args = [struct_parse(structs.the_Dwarf_uint16, self.stream)]
                case DW_CFA.advance_loc4:
                    args = [struct_parse(structs.the_Dwarf_uint32, self.stream)]
                case DW_CFA.offset_extended | DW_CFA.register | DW_CFA.def_cfa | DW_CFA.val_offset:
                    args = [
                        struct_parse(structs.the_Dwarf_uleb128, self.stream),
                        struct_parse(structs.the_Dwarf_uleb128, self.stream)]
                case DW_CFA.restore_extended | DW_CFA.undefined | DW_CFA.same_value | DW_CFA.def_cfa_register | DW_CFA.def_cfa_offset:
                    args = [struct_parse(structs.the_Dwarf_uleb128, self.stream)]
                case DW_CFA.def_cfa_offset_sf:
                    args = [struct_parse(structs.the_Dwarf_sleb128, self.stream)]
                case DW_CFA.def_cfa_expression:
                    struct = structs.Dwarf_dw_form['DW_FORM_block']
                    assert struct is not None
                    args = [struct_parse(struct, self.stream)]
                case DW_CFA.expression | DW_CFA.val_expression:
                    struct = structs.Dwarf_dw_form['DW_FORM_block']
                    assert struct is not None
                    args = [
                        struct_parse(structs.the_Dwarf_uleb128, self.stream),
                        struct_parse(struct, self.stream)]
                case DW_CFA.offset_extended_sf | DW_CFA.def_cfa_sf | DW_CFA.val_offset_sf:
                    args = [
                        struct_parse(structs.the_Dwarf_uleb128, self.stream),
                        struct_parse(structs.the_Dwarf_sleb128, self.stream)]
                case DW_CFA.GNU_args_size:
                    args = [struct_parse(structs.the_Dwarf_uleb128, self.stream)]
                case _:
                    raise DWARFError(f"Unknown CFI opcode: {raw_opcode:#04x}")

            instructions.append(CallFrameInstruction(opcode=opcode, args=args))
            offset = self.stream.tell()
        return instructions

    def _parse_cie_for_fde(
        self,
        fde_offset: int,
        fde_header: Container,
        entry_structs: DWARFStructs,
    ) -> CFIEntry | ZERO:
        """ Parse the CIE that corresponds to an FDE.
        """
        # Determine the offset of the CIE that corresponds to this FDE
        if self.for_eh_frame:
            # CIE_pointer contains the offset for a reverse displacement from
            # the section offset of the CIE_pointer field itself (not from the
            # FDE header offset).
            cie_displacement: int = fde_header['CIE_pointer']
            cie_offset: int = (fde_offset + entry_structs.dwarf_format // 8
                          - cie_displacement)
        else:
            cie_offset = fde_header['CIE_pointer']

        # Then read it
        with preserve_stream_pos(self.stream):
            return self._parse_entry_at(cie_offset)

    def _parse_cie_augmentation(
        self,
        header: Container,
        entry_structs: DWARFStructs,
    ) -> tuple[bytes, Augmentation]:
        """ Parse CIE augmentation data from the annotation string in `header`.

        Return a tuple that contains 1) the augmentation data as a string
        (without the length field) and 2) the augmentation data as a dict.
        """
        augmentation: bytes | None = header.get('augmentation')
        if not augmentation:
            return (b'', {})

        # Ignore armcc augmentations.
        if augmentation.startswith(b'armcc'):
            return (b'', {})

        # Augmentation parsing works in minimal mode here: we need the length
        # field to be able to skip unhandled augmentation fields.
        assert augmentation.startswith(b'z'), (
            f'Unhandled augmentation string: {augmentation!r}')

        available_fields: dict[str, Construct | Literal[True]] = {
            'z': entry_structs.Dwarf_uleb128('length'),
            'L': entry_structs.Dwarf_uint8('LSDA_encoding'),
            'R': entry_structs.Dwarf_uint8('FDE_encoding'),
            'S': True,
            'P': Struct(
                'personality',
                entry_structs.Dwarf_uint8('encoding'),
                Switch('function', lambda ctx: ctx.encoding & 0x0f, {
                    enc: fld_cons('function')
                    for enc, fld_cons
                    in self._eh_encoding_to_field(entry_structs).items()})),
        }

        # Build the Struct we will be using to parse the augmentation data.
        # Stop as soon as we are not able to match the augmentation string.
        fields: list[Construct] = []
        aug_dict: Augmentation = {}

        for b in augmentation:
            try:
                fld = available_fields[chr(b)]
            except KeyError:
                break

            if fld is True:
                aug_dict[fld] = True
            else:
                fields.append(fld)

        # Read the augmentation twice: once with the Struct, once for the raw
        # bytes. Read the raw bytes last so we are sure we leave the stream
        # pointing right after the augmentation: the Struct may be incomplete
        # (missing trailing fields) due to an unknown char: see the KeyError
        # above.
        offset = self.stream.tell()
        struct = Struct('Augmentation_Data', *fields)
        aug_dict.update(struct_parse(struct, self.stream, offset))
        self.stream.seek(offset)
        aug_bytes = self._read_augmentation_data(entry_structs)
        return (aug_bytes, aug_dict)

    def _read_augmentation_data(self, entry_structs: DWARFStructs) -> bytes:
        """ Read augmentation data.

        This assumes that the augmentation string starts with 'z', i.e. that
        augmentation data is prefixed by a length field, which is not returned.
        """
        if not self.for_eh_frame:
            return b''

        augmentation_data_length: int = struct_parse(
            Struct('Dummy_Augmentation_Data',
                   entry_structs.Dwarf_uleb128('length')),
            self.stream)['length']
        return self.stream.read(augmentation_data_length)

    def _parse_lsda_pointer(self, structs: DWARFStructs, stream_offset: int, encoding: int) -> int:
        """ Parse bytes to get an LSDA pointer.

        The basic encoding (lower four bits of the encoding) describes how the values are encoded in a CIE or an FDE.
        The modifier (upper four bits of the encoding) describes how the raw values, after decoded using a basic
        encoding, should be modified before using.

        Ref: https://www.airs.com/blog/archives/460
        """
        assert encoding != DW_EH_encoding_flags['DW_EH_PE_omit']
        basic_encoding = encoding & 0x0f
        modifier = encoding & 0xf0

        formats = self._eh_encoding_to_field(structs)

        ptr: int = struct_parse(
            Struct('Augmentation_Data',
                   formats[basic_encoding]('LSDA_pointer')),
            self.stream, stream_pos=stream_offset)['LSDA_pointer']

        if modifier == DW_EH_encoding_flags['DW_EH_PE_absptr']:
            pass

        elif modifier == DW_EH_encoding_flags['DW_EH_PE_pcrel']:
            ptr += self.address + stream_offset

        else:
            assert False, f'Unsupported encoding modifier for LSDA pointer: {modifier:#x}'

        return ptr

    def _parse_fde_header(self, entry_structs: DWARFStructs, offset: int) -> Container:
        """ Compute a struct to parse the header of the current FDE.
        """
        if not self.for_eh_frame:
            return struct_parse(entry_structs.Dwarf_FDE_header, self.stream,
                                offset)

        fields: list[Construct] = [entry_structs.Dwarf_initial_length('length'),
                  entry_structs.Dwarf_offset('CIE_pointer')]

        # Parse the couple of header fields that are always here so we can
        # fetch the corresponding CIE.
        minimal_header = struct_parse(Struct('eh_frame_minimal_header',
                                             *fields), self.stream, offset)
        cie = self._parse_cie_for_fde(offset, minimal_header, entry_structs)
        assert isinstance(cie, CFIEntry)
        initial_location_offset = self.stream.tell()

        # Try to parse the initial location. We need the initial location in
        # order to create a meaningful FDE, so assume it's there. Omission does
        # not seem to happen in practice.
        encoding = cast(int, cie.augmentation_dict['FDE_encoding'])
        assert encoding != DW_EH_encoding_flags['DW_EH_PE_omit']
        basic_encoding = encoding & 0x0f
        encoding_modifier = encoding & 0xf0

        # Depending on the specified encoding, complete the header Struct
        formats = self._eh_encoding_to_field(entry_structs)
        fields.append(formats[basic_encoding]('initial_location'))
        fields.append(formats[basic_encoding]('address_range'))

        result = struct_parse(Struct('Dwarf_FDE_header', *fields),
                              self.stream, offset)

        if encoding_modifier == 0:
            pass

        elif encoding_modifier == DW_EH_encoding_flags['DW_EH_PE_pcrel']:
            # Start address is relative to the address of the
            # "initial_location" field.
            result['initial_location'] += (
                self.address + initial_location_offset)
        else:
            assert False, f'Unsupported encoding: {encoding:#x}'

        return result

    @staticmethod
    def _eh_encoding_to_field(
        entry_structs: DWARFStructs,
    ) -> dict[int, Callable[[str], Construct]]:
        """
        Return a mapping from basic encodings (DW_EH_encoding_flags) the
        corresponding field constructors (for instance
        entry_structs.Dwarf_uint32).
        """
        return {
            DW_EH_encoding_flags['DW_EH_PE_absptr']:
                entry_structs.Dwarf_target_addr,
            DW_EH_encoding_flags['DW_EH_PE_uleb128']:
                entry_structs.Dwarf_uleb128,
            DW_EH_encoding_flags['DW_EH_PE_udata2']:
                entry_structs.Dwarf_uint16,
            DW_EH_encoding_flags['DW_EH_PE_udata4']:
                entry_structs.Dwarf_uint32,
            DW_EH_encoding_flags['DW_EH_PE_udata8']:
                entry_structs.Dwarf_uint64,

            DW_EH_encoding_flags['DW_EH_PE_sleb128']:
                entry_structs.Dwarf_sleb128,
            DW_EH_encoding_flags['DW_EH_PE_sdata2']:
                entry_structs.Dwarf_int16,
            DW_EH_encoding_flags['DW_EH_PE_sdata4']:
                entry_structs.Dwarf_int32,
            DW_EH_encoding_flags['DW_EH_PE_sdata8']:
                entry_structs.Dwarf_int64,
        }


def instruction_name(opcode: DW_CFA) -> str:
    """ Given an opcode, return the instruction name.
    """
    warn("Switch to DW_CFA.FQN", DeprecationWarning, stacklevel=2)
    return opcode.FQN


class CallFrameInstruction:
    """ An instruction in the CFI section. opcode is the instruction
        opcode, numeric - as it appears in the section. args is a list of
        arguments (including arguments embedded in the low bits of some
        instructions, when applicable), decoded from the stream.
    """
    def __init__(self, opcode: DW_CFA, args: list[Any]) -> None:
        self.opcode = opcode
        self.args = args

    def __repr__(self) -> str:
        return f"{self.opcode.FQN} ({self.opcode.value:#02x}): {self.args}"


class CFIEntry:
    """ A common base class for CFI entries.
        Contains a header and a list of instructions (CallFrameInstruction).
        offset: the offset of this entry from the beginning of the section
        cie: for FDEs, a CIE pointer is required
        augmentation_dict: Augmentation data as a parsed struct (dict): see
            CallFrameInfo._parse_cie_augmentation and
            http://www.airs.com/blog/archives/460.
        augmentation_bytes: Augmentation data as a chain of bytes: see
            CallFrameInfo._parse_cie_augmentation and
            http://www.airs.com/blog/archives/460.
    """
    def __init__(
        self,
        header: Container,
        structs: DWARFStructs,
        instructions: list[CallFrameInstruction],
        offset: int,
        augmentation_dict: Augmentation | None = None,
        augmentation_bytes: bytes = b"",
        cie: CIE | None = None,
    ) -> None:
        self.header = header
        self.structs = structs
        self.instructions = instructions
        self.offset = offset
        self.cie = cie
        self.augmentation_dict = augmentation_dict or {}
        self.augmentation_bytes = augmentation_bytes

    def get_decoded(self) -> DecodedCallFrameTable:
        """ Decode the CFI contained in this entry and return a
            DecodedCallFrameTable object representing it. See the documentation
            of that class to understand how to interpret the decoded table.
        """
        return self._decode_CFI_table

    def contains_pc(self, pc: int) -> bool:
        """Return True when this (FDE) entry covers the link-time address pc."""
        if not isinstance(self, FDE):
            return False
        initial_location = cast(int, self['initial_location'])
        address_range = cast(int, self['address_range'])
        return initial_location <= pc < initial_location + address_range

    def get_row_for_pc(self, pc: int) -> Line | None:
        """Return the decoded CFI row that applies at link-time address pc.

        A row applies from its ``pc`` up to (but not including) the next row's
        ``pc``. At an exact row boundary the new row is selected. The FDE's
        address range, when available, is also checked.
        """
        if not isinstance(self, FDE) or not self.contains_pc(pc):
            return None
        return self.get_decoded().row_for_pc(pc)

    find_row_for_pc = get_row_for_pc

    def replay(
        self,
        context: Any = None,
        memory: Any = None,
        *,
        pc: int | None = None,
        registers: Any = None,
        load_bias: int | None = None,
        address_size: int | None = None,
        base: int | None = None,
    ) -> FrameReplayReport:
        """Replay a stop using this single CFI entry.

        This is useful when the caller already selected an FDE. Passing a CIE
        here cannot identify a function address range, so it will produce a
        ``no-unwind-rule`` report.
        """
        return UnwindReplay([self]).replay(
            context,
            memory,
            pc=pc,
            registers=registers,
            load_bias=load_bias,
            address_size=address_size,
            base=base)

    replay_unwind = replay

    def __getitem__(self, name: str) -> Any:
        """ Implement dict-like access to header entries
        """
        return self.header[name]

    @cached_property
    def _decode_CFI_table(self) -> DecodedCallFrameTable:
        """ Decode the instructions contained in the given CFI entry and return
            a DecodedCallFrameTable.
        """
        last_line_in_CIE: Line | None = None
        if isinstance(self, CIE):
            # For a CIE, initialize cur_line to an "empty" line
            cie = self
            cur_line: Line = {'pc': 0, 'cfa': CFARule(reg=None, offset=0)}
            reg_order = []
        else: # FDE
            # For a FDE, we need to decode the attached CIE first, because its
            # decoded table is needed. Its "initial instructions" describe a
            # line that serves as the base (first) line in the FDE's table.
            assert self.cie is not None
            cie = self.cie
            cie_decoded_table = cie.get_decoded()
            pc = self['initial_location']
            if cie_decoded_table.table:
                last_line_in_CIE = copy.copy(cie_decoded_table.table[-1])
                cur_line = dict(last_line_in_CIE, pc=pc)
            else:
                cur_line = {'cfa': CFARule(reg=None, offset=0), 'pc': pc}
            reg_order = copy.copy(cie_decoded_table.reg_order)

        table: list[Line] = []

        # Keeps a stack for the use of DW_CFA.{remember|restore}_state
        # instructions.
        line_stack: list[Line] = []

        def _add_to_order(regnum: int) -> None:
            # DW_CFA.restore and others remove registers from cur_line,
            #  but they stay in reg_order. Avoid duplicates.
            if regnum not in reg_order:
                reg_order.append(regnum)

        for instr in self.instructions:
            # Throughout this loop, cur_line is the current line. Some
            # instructions add it to the table, but most instructions just
            # update it without adding it to the table.
            match instr.opcode:
                case DW_CFA.set_loc:
                    table.append(copy.copy(cur_line))
                    cur_line['pc'] = instr.args[0]
                case DW_CFA.advance_loc1 | DW_CFA.advance_loc2 | DW_CFA.advance_loc4 | DW_CFA.advance_loc:
                    table.append(copy.copy(cur_line))
                    cur_line['pc'] += instr.args[0] * cie['code_alignment_factor']
                case DW_CFA.def_cfa:
                    cur_line['cfa'] = CFARule(
                        reg=instr.args[0],
                        offset=instr.args[1])
                case DW_CFA.def_cfa_sf:
                    cur_line['cfa'] = CFARule(
                        reg=instr.args[0],
                        offset=instr.args[1] * cie['code_alignment_factor'])
                case DW_CFA.def_cfa_register:
                    cur_line['cfa'] = CFARule(
                        reg=instr.args[0],
                        offset=cur_line['cfa'].offset)
                case DW_CFA.def_cfa_offset:
                    cur_line['cfa'] = CFARule(
                        reg=cur_line['cfa'].reg,
                        offset=instr.args[0])
                case DW_CFA.def_cfa_offset_sf:
                    cur_line['cfa'] = CFARule(
                        reg=cur_line['cfa'].reg,
                        offset=instr.args[0] * cie['data_alignment_factor'])
                case DW_CFA.def_cfa_expression:
                    cur_line['cfa'] = CFARule(expr=instr.args[0])
                case DW_CFA.undefined:
                    _add_to_order(instr.args[0])
                    cur_line[instr.args[0]] = RegisterRule(RegisterRule.UNDEFINED)
                case DW_CFA.same_value:
                    _add_to_order(instr.args[0])
                    cur_line[instr.args[0]] = RegisterRule(RegisterRule.SAME_VALUE)
                case DW_CFA.offset | DW_CFA.offset_extended | DW_CFA.offset_extended_sf:
                    _add_to_order(instr.args[0])
                    cur_line[instr.args[0]] = RegisterRule(
                        RegisterRule.OFFSET,
                        instr.args[1] * cie['data_alignment_factor'])
                case DW_CFA.val_offset | DW_CFA.val_offset_sf:
                    _add_to_order(instr.args[0])
                    cur_line[instr.args[0]] = RegisterRule(
                        RegisterRule.VAL_OFFSET,
                        instr.args[1] * cie['data_alignment_factor'])
                case DW_CFA.register:
                    _add_to_order(instr.args[0])
                    cur_line[instr.args[0]] = RegisterRule(
                        RegisterRule.REGISTER,
                        instr.args[1])
                case DW_CFA.expression:
                    _add_to_order(instr.args[0])
                    cur_line[instr.args[0]] = RegisterRule(
                        RegisterRule.EXPRESSION,
                        instr.args[1])
                case DW_CFA.val_expression:
                    _add_to_order(instr.args[0])
                    cur_line[instr.args[0]] = RegisterRule(
                        RegisterRule.VAL_EXPRESSION,
                        instr.args[1])
                case DW_CFA.restore | DW_CFA.restore_extended as cfa:
                    _add_to_order(instr.args[0])
                    dwarf_assert(
                        isinstance(self, FDE),
                        f'{cfa.FQN} instruction must be in a FDE')
                    assert last_line_in_CIE is not None
                    if instr.args[0] in last_line_in_CIE:
                        cur_line[instr.args[0]] = last_line_in_CIE[instr.args[0]]
                    else:
                        cur_line.pop(instr.args[0], None)
                case DW_CFA.remember_state:
                    line_stack.append(copy.deepcopy(cur_line))
                case DW_CFA.restore_state:
                    pc = cur_line['pc']
                    cur_line = line_stack.pop()
                    cur_line['pc'] = pc
                case DW_CFA.nop | DW_CFA.AARCH64_negate_ra_state:
                    pass
                case _:
                    raise DWARFError(f"Unknown CFI opcode: {instr.opcode:#02x}")

        # The current line is appended to the table after all instructions
        # have ended, if there were instructions.
        if cur_line['cfa'].reg is not None or len(cur_line) > 2:
            table.append(cur_line)

        return DecodedCallFrameTable(table=table, reg_order=reg_order)


# A CIE and FDE have exactly the same functionality, except that a FDE has
# a pointer to its CIE. The functionality was wholly encapsulated in CFIEntry,
# so the CIE and FDE classes exists separately for identification (instead
# of having an explicit "entry_type" field in CFIEntry).
#
class CIE(CFIEntry):
    pass


class FDE(CFIEntry):
    def __init__(
        self,
        header: Container,
        structs: DWARFStructs,
        instructions: list[CallFrameInstruction],
        offset: int,
        augmentation_bytes: bytes = b"",
        cie: CIE | None = None,
        lsda_pointer: int | None = None,
    ) -> None:
        super().__init__(header, structs, instructions, offset, augmentation_bytes=augmentation_bytes, cie=cie)
        self.lsda_pointer = lsda_pointer


class ZERO:
    """ End marker for the sequence of CIE/FDE.

    This is specific to `.eh_frame` sections: this kind of entry does not exist
    in pure DWARF. `readelf` displays these as "ZERO terminator", hence the
    class name.
    """
    def __init__(self, offset: int) -> None:
        self.offset = offset


class RegisterRule:
    """ Register rules are used to find registers in call frames. Each rule
        consists of a type (enumeration following DWARFv3 section 6.4.1)
        and an optional argument to augment the type.
    """
    UNDEFINED = 'UNDEFINED'
    SAME_VALUE = 'SAME_VALUE'
    OFFSET = 'OFFSET'
    VAL_OFFSET = 'VAL_OFFSET'
    REGISTER = 'REGISTER'
    EXPRESSION = 'EXPRESSION'
    VAL_EXPRESSION = 'VAL_EXPRESSION'
    ARCHITECTURAL = 'ARCHITECTURAL'

    def __init__(self, type: str, arg: int | ListContainer | None = None) -> None:
        self.type = type
        self.arg = arg

    def __repr__(self) -> str:
        return f'RegisterRule({self.type}, {self.arg})'


class CFARule:
    """ A CFA rule is used to compute the CFA for each location. It either
        consists of a register+offset, or a DWARF expression.
    """
    def __init__(
        self,
        reg: int | None = None,
        offset: int | None = None,
        expr: ListContainer | None = None,
    ) -> None:
        self.reg = reg
        self.offset = offset
        self.expr = expr

    def __repr__(self) -> str:
        return f'CFARule(reg={self.reg}, offset={self.offset}, expr={self.expr})'


# Represents the decoded CFI for an entry, which is just a large table,
# according to DWARFv3 section 6.4.1
#
# DecodedCallFrameTable is a simple named tuple to group together the table
# and the register appearance order.
#
# table:
#
# A list of dicts that represent "lines" in the decoded table. Each line has
# some special dict entries: 'pc' for the location/program counter (LOC),
# and 'cfa' for the CFARule to locate the CFA on that line.
# The other entries are keyed by register numbers with RegisterRule values,
# and describe the rules for these registers.
#
# reg_order:
#
# A list of register numbers that are described in the table by the order of
# their appearance.
#
class DecodedCallFrameTable(NamedTuple):
    table: list[Line]
    reg_order: list[int]

    def row_for_pc(self, pc: int) -> Line | None:
        """Return the last row at or before ``pc``.

        The caller is responsible for checking the containing FDE range. This
        method intentionally does not cache per-query state: a decoded table is
        immutable CFI data and can be reused for any number of stop points.
        """
        if not self.table:
            return None
        pcs = [int(line['pc']) for line in self.table]
        index = bisect_right(pcs, pc) - 1
        if index < 0:
            return None
        return self.table[index]

    get_row_for_pc = row_for_pc


#-------------------------------------------------------------------------------
# Unwinding replay
#-------------------------------------------------------------------------------


class ReplayStatus(StrEnum):
    """Outcome of replaying the unwind rules for one stop.

    The distinction between ``MISSING_SAMPLE`` and ``NO_UNWIND_RULE`` is
    deliberate: the former means a rule exists but the bytes it needs were not
    sampled, while the latter means no usable CFI rule could be found at all.
    """
    RECOVERED = 'recovered'
    PARTIAL = 'partial'
    MISSING_SAMPLE = 'missing-sample'
    MISSING_REGISTER = 'missing-register'
    NO_UNWIND_RULE = 'no-unwind-rule'
    UNSUPPORTED = 'unsupported'


STATUS_RECOVERED = ReplayStatus.RECOVERED
STATUS_PARTIAL = ReplayStatus.PARTIAL
STATUS_MISSING_SAMPLE = ReplayStatus.MISSING_SAMPLE
STATUS_MISSING_REGISTER = ReplayStatus.MISSING_REGISTER
STATUS_NO_UNWIND_RULE = ReplayStatus.NO_UNWIND_RULE
STATUS_UNSUPPORTED = ReplayStatus.UNSUPPORTED


class UnwindReplayError(Exception):
    """Base class for errors encountered while replaying unwind rules."""


class MissingRegister(UnwindReplayError):
    """A rule refers to a register that is absent from the stop context."""

    def __init__(self, register: int) -> None:
        self.register = register
        super().__init__(f'register {register} was not captured')


class MissingSample(UnwindReplayError):
    """A rule needs bytes that are absent from the supplied memory sample."""

    def __init__(self, address: int, size: int) -> None:
        self.address = address
        self.size = size
        super().__init__(
            f'memory sample at {address:#x} ({size} byte(s)) is missing')


class UnsupportedRule(UnwindReplayError):
    """A valid CFI rule uses a form this replay engine cannot evaluate."""


_X86_64_REGISTER_NAMES: dict[str, int] = {
    'rax': 0, 'rdx': 1, 'rcx': 2, 'rbx': 3,
    'rsi': 4, 'rdi': 5, 'rbp': 6, 'rsp': 7,
    'r8': 8, 'r9': 9, 'r10': 10, 'r11': 11,
    'r12': 12, 'r13': 13, 'r14': 14, 'r15': 15,
    'rip': 16,
}

_X86_REGISTER_NAMES: dict[str, int] = {
    'eax': 0, 'ecx': 1, 'edx': 2, 'ebx': 3,
    'esp': 4, 'ebp': 5, 'esi': 6, 'edi': 7,
    'eip': 8,
}


def _as_bytes(value: Any) -> bytes:
    if isinstance(value, bytes):
        return value
    if isinstance(value, memoryview):
        return value.tobytes()
    if isinstance(value, bytearray):
        return bytes(value)
    if isinstance(value, Sequence) and not isinstance(value, (str, bytes, bytearray)):
        return bytes(value)
    raise TypeError(f'unsupported memory sample value: {type(value)!r}')


def _to_int(value: Any) -> int:
    if isinstance(value, str):
        return int(value, 0)
    return int(value)


def _as_region(value: Any) -> bytes | bytearray | memoryview:
    if isinstance(value, (bytes, bytearray, memoryview)):
        return value
    if isinstance(value, Sequence) and not isinstance(value, (str, bytes, bytearray)):
        return bytes(value)
    raise TypeError(f'unsupported memory sample value: {type(value)!r}')


class SampleMemory:
    """A read-only view over sparse process-memory samples.

    ``sample`` may be:

    * a mapping of start address to bytes/bytearray/memoryview,
    * a sequence of ``(start_address, bytes)`` pairs,
    * raw bytes together with the ``base`` address,
    * a callable ``(address, size) -> bytes | None``,
    * an object with ``read(address, size)``, ``read_memory`` or ``sample``.

    The view never writes to the backing sample and never makes speculative
    reads: :meth:`read` returns exactly the requested bytes or ``None``.
    """

    def __init__(
        self,
        sample: Any = None,
        *,
        base: int | None = None,
        regions: Any = None,
    ) -> None:
        if sample is None and regions is not None:
            sample = regions
        self._source: Any = None
        self._regions: list[tuple[int, bytes | bytearray | memoryview]] = []
        self._region_starts: list[int] = []

        if sample is None:
            return
        if isinstance(sample, SampleMemory):
            self._source = sample._source
            self._regions = sample._regions
            self._region_starts = sample._region_starts
            return
        if isinstance(sample, (bytes, bytearray, memoryview)):
            if base is None:
                raise ValueError('base address is required for a raw memory sample')
            self._regions = [(base, sample)]
            self._region_starts = [base]
            return
        if isinstance(sample, Mapping):
            self._regions = sorted(
                (_to_int(start), _as_region(data))
                for start, data in sample.items())
            self._region_starts = [start for start, _ in self._regions]
            return
        if (isinstance(sample, Sequence)
                and not isinstance(sample, (str, bytes, bytearray))):
            regions = []
            for item in sample:
                if not isinstance(item, Sequence) or len(item) != 2:
                    raise TypeError('memory regions must be (address, bytes) pairs')
                regions.append((_to_int(item[0]), _as_region(item[1])))
            self._regions = sorted(regions)
            self._region_starts = [start for start, _ in self._regions]
            return
        if callable(sample) or any(
                callable(getattr(sample, name, None))
                for name in ('read', 'read_memory', 'sample')):
            self._source = sample
            return
        if hasattr(sample, '__getitem__'):
            self._source = sample
            return
        raise TypeError(f'unsupported memory sample: {type(sample)!r}')

    def read(self, address: int, size: int) -> bytes | None:
        """Read exactly ``size`` bytes at ``address`` or return None."""
        if size < 0:
            raise ValueError('size must be non-negative')
        if size == 0:
            return b''

        if self._source is not None:
            function = None
            for name in ('read', 'read_memory', 'sample'):
                candidate = getattr(self._source, name, None)
                if callable(candidate):
                    function = candidate
                    break
            if function is None and callable(self._source):
                function = self._source
            if function is not None:
                try:
                    data = function(address, size)
                except (KeyError, IndexError, LookupError):
                    return None
                if data is None:
                    return None
                data = _as_bytes(data)
                return data if len(data) == size else None
            # A mapping-like object that was not recognised above.
            try:
                data = self._source[address]
            except (KeyError, IndexError, TypeError, LookupError):
                return None
            data = _as_bytes(data)
            return data if len(data) == size else None

        result = bytearray()
        cursor = address
        while len(result) < size:
            region = self._region_at(cursor)
            if region is None:
                return None
            start, data = region
            offset = cursor - start
            take = min(size - len(result), len(data) - offset)
            if take <= 0:
                return None
            result.extend(data[offset:offset + take])
            cursor += take
        return bytes(result)

    def _region_at(
        self, address: int,
    ) -> tuple[int, bytes | bytearray | memoryview] | None:
        index = bisect_right(self._region_starts, address) - 1
        if index < 0:
            return None
        start, data = self._regions[index]
        if address < start + len(data):
            return start, data
        return None


SampledMemory = SampleMemory


def _normalise_register_key(
    register: int | str,
    address_size: int | None,
) -> int:
    if isinstance(register, int):
        return register
    if not isinstance(register, str):
        raise TypeError(f'register key must be int or str, got {type(register)!r}')
    name = register.strip().lower()
    if name.startswith('$'):
        name = name[1:]
    if name.isdigit():
        return int(name)
    if name.startswith(('0x', '-0x')):
        return int(name, 0)
    if name.startswith('r') and name[1:].isdigit():
        return int(name[1:])
    names = _X86_REGISTER_NAMES if address_size == 4 else _X86_64_REGISTER_NAMES
    if name in names:
        return names[name]
    other_names = (
        _X86_64_REGISTER_NAMES if address_size == 4
        else _X86_REGISTER_NAMES)
    if name in other_names:
        return other_names[name]
    # A few architecture-neutral aliases used by debuggers.
    if name in ('sp', 'stack_pointer'):
        return 4 if address_size == 4 else 7
    if name in ('fp', 'frame_pointer'):
        return 5 if address_size == 4 else 6
    if name in ('pc', 'ip'):
        return 8 if address_size == 4 else 16
    raise KeyError(f'unknown register name: {register!r}')


def _looks_like_registers(value: Any) -> bool:
    if isinstance(value, Mapping):
        return all(
            isinstance(key, (int, str)) and isinstance(item, int)
            for key, item in value.items())
    if isinstance(value, Sequence) and not isinstance(
            value, (str, bytes, bytearray)):
        return all(isinstance(item, int) for item in value)
    return False


def _looks_like_memory(value: Any) -> bool:
    if value is None or isinstance(
            value, (bytes, bytearray, memoryview, SampleMemory)):
        return True
    if isinstance(value, Mapping):
        return not all(isinstance(item, int) for item in value.values())
    return callable(value) or any(
        callable(getattr(value, name, None))
        for name in ('read', 'read_memory', 'sample'))


def _coerce_stop_arguments(
    context: Any,
    memory: Any,
    registers: Any,
    pc: int | None,
) -> tuple[Any, Any, Any, int | None]:
    """Accept the common positional spellings for a replay call.

    In particular, ``replay_unwind(entries, pc, registers, memory)`` and
    ``replay(entries, pc, registers)`` are both accepted in addition to the
    documented context/memory form.
    """
    if not isinstance(context, int):
        return context, memory, registers, pc

    if pc is None:
        pc = context
    context = None

    if registers is None and memory is not None and _looks_like_registers(memory):
        registers, memory = memory, None
    elif (_looks_like_registers(memory)
          and _looks_like_memory(registers)):
        memory, registers = registers, memory
    return context, memory, registers, pc


@dataclass(frozen=True, slots=True)
class UnwindContext:
    """The registers and load bias for one stopped thread.

    ``pc`` is the runtime program counter. ``load_bias`` is the difference
    between the runtime load address and the link-time address used by the CFI
    section (zero for non-relocated executable images). The derived
    :attr:`module_pc` is the address used to look up an FDE and is reported as
    the original program location, independent of where the module was loaded.
    """

    pc: int
    registers: Mapping[int | str, int] = field(default_factory=dict)
    load_bias: int = 0
    address_size: int | None = None

    @property
    def module_pc(self) -> int:
        return self.pc - self.load_bias

    @property
    def link_pc(self) -> int:
        return self.module_pc

    @property
    def original_pc(self) -> int:
        return self.module_pc

    def register(self, register: int | str) -> int:
        key = _normalise_register_key(register, self.address_size)
        try:
            return _to_int(self.registers[key])
        except KeyError:
            raise MissingRegister(key) from None
        except (TypeError, ValueError):
            raise MissingRegister(key) from None

    @classmethod
    def from_value(
        cls,
        value: Any = None,
        *,
        registers: Any = None,
        load_bias: int | None = None,
        address_size: int | None = None,
        pc: int | None = None,
    ) -> UnwindContext:
        """Build a context from a mapping, an object, or explicit arguments."""
        if isinstance(value, UnwindContext):
            return value

        if value is not None and isinstance(value, int):
            pc = value
            value = None

        if value is not None:
            if isinstance(value, Mapping):
                pc_value = value.get('pc')
                if pc_value is None:
                    pc_value = value.get('runtime_pc')
                if pc_value is None:
                    pc_value = value.get('rip')
                if pc_value is None:
                    pc_value = value.get('ip')
                if pc_value is None:
                    pc_value = value.get('instruction_pointer')
                if pc is None and pc_value is not None:
                    pc = _to_int(pc_value)
                if registers is None:
                    registers = value.get('registers', value.get('regs'))
                if load_bias is None:
                    load_bias = value.get('load_bias', value.get('bias'))
                    if load_bias is None:
                        module_pc_value = value.get(
                            'module_pc', value.get(
                                'link_pc', value.get('original_pc')))
                        if module_pc_value is not None and pc is not None:
                            load_bias = _to_int(pc) - _to_int(module_pc_value)
                        else:
                            load_address = value.get(
                                'load_address', value.get(
                                    'module_base', value.get('image_base')))
                            if load_address is not None:
                                link_base = value.get(
                                    'link_base', value.get('link_address', 0))
                                load_bias = _to_int(load_address) - _to_int(link_base)
                if address_size is None:
                    address_size = value.get('address_size')
            else:
                pc_value = getattr(value, 'pc', None)
                if pc_value is None:
                    pc_value = getattr(value, 'runtime_pc', None)
                if pc_value is None:
                    pc_value = getattr(value, 'instruction_pointer', None)
                if pc is None and pc_value is not None:
                    pc = _to_int(pc_value)
                if registers is None:
                    registers = getattr(value, 'registers', None)
                    if registers is None:
                        registers = getattr(value, 'regs', None)
                if load_bias is None:
                    load_bias = getattr(value, 'load_bias', None)
                    if load_bias is None:
                        load_bias = getattr(value, 'bias', None)
                    if load_bias is None:
                        module_pc_value = getattr(value, 'module_pc', None)
                        if module_pc_value is None:
                            module_pc_value = getattr(value, 'link_pc', None)
                        if module_pc_value is not None and pc is not None:
                            load_bias = _to_int(pc) - _to_int(module_pc_value)
                        else:
                            load_address = getattr(value, 'load_address', None)
                            if load_address is None:
                                load_address = getattr(value, 'module_base', None)
                            if load_address is None:
                                load_address = getattr(value, 'image_base', None)
                            if load_address is not None:
                                link_base = getattr(value, 'link_base', None)
                                if link_base is None:
                                    link_base = getattr(value, 'link_address', 0)
                                load_bias = _to_int(load_address) - _to_int(link_base)
                if address_size is None:
                    address_size = getattr(value, 'address_size', None)

        if pc is None:
            raise ValueError('a stop context must provide a pc')
        if registers is None:
            registers = {}
        elif not isinstance(registers, Mapping):
            if isinstance(registers, Sequence) and not isinstance(
                    registers, (str, bytes, bytearray)):
                registers = dict(enumerate(registers))
            else:
                raise TypeError('registers must be a mapping or a sequence')
        else:
            # Accept debugger-style name-keyed mappings as well as DWARF
            # register numbers.
            normalised_registers: dict[int | str, Any] = {}
            for register, value in registers.items():
                try:
                    register = _normalise_register_key(register, address_size)
                except (KeyError, TypeError):
                    pass
                normalised_registers[register] = value
            registers = normalised_registers
        if load_bias is None:
            load_bias = 0

        return cls(
            pc=_to_int(pc),
            registers=registers,
            load_bias=_to_int(load_bias),
            address_size=None if address_size is None else _to_int(address_size))


def _rule_arg(rule: RegisterRule) -> int | None:
    return rule.arg if isinstance(rule.arg, int) else None


def _register_name(register: int) -> str | None:
    for name, number in _X86_64_REGISTER_NAMES.items():
        if number == register:
            return name
    return None


def _rule_evidence(
    register: int,
    rule: RegisterRule,
    cfa: int | None,
) -> dict[str, Any]:
    arg = _rule_arg(rule)
    evidence: dict[str, Any] = {
        'register': register,
        'register_name': _register_name(register),
        'rule': rule.type,
        'rule_type': rule.type,
        'rule_arg': arg,
        'recovery': 'unknown',
        'source': 'unknown',
        'from_register': False,
        'from_stack': False,
        'address': None,
        'target_address': None,
        'offset': None,
        'source_register': None,
        'size': None,
        'sample': None,
        'recovered': False,
        'speculative': False,
    }

    if rule.type == RegisterRule.OFFSET:
        evidence['recovery'] = 'stack'
        evidence['from_stack'] = True
        evidence['offset'] = arg
        if cfa is not None and arg is not None:
            evidence['address'] = cfa + arg
            evidence['target_address'] = evidence['address']
    elif rule.type == RegisterRule.VAL_OFFSET:
        evidence['recovery'] = 'value'
        evidence['offset'] = arg
        if cfa is not None and arg is not None:
            evidence['address'] = cfa + arg
            evidence['target_address'] = evidence['address']
    elif rule.type == RegisterRule.REGISTER:
        evidence['recovery'] = 'register'
        evidence['from_register'] = True
        evidence['source_register'] = arg
    elif rule.type == RegisterRule.SAME_VALUE:
        evidence['recovery'] = 'register'
        evidence['from_register'] = True
        evidence['source_register'] = register
    elif rule.type in (RegisterRule.EXPRESSION, RegisterRule.VAL_EXPRESSION):
        evidence['recovery'] = 'expression'
        evidence['from_stack'] = rule.type == RegisterRule.EXPRESSION
    elif rule.type == RegisterRule.UNDEFINED:
        evidence['recovery'] = 'undefined'
    evidence['source'] = evidence['recovery']
    return evidence


class _ExpressionEvaluator:
    """Small, side-effect-free evaluator for the DWARF ops used in CFI."""

    def __init__(
        self,
        entry: CFIEntry,
        context: UnwindContext,
        memory: SampleMemory,
        *,
        cfa: int | None = None,
    ) -> None:
        self.entry = entry
        self.context = context
        self.memory = memory
        self.cfa = cfa
        self.address_size = (
            context.address_size or int(entry.structs.address_size))

    def evaluate(self, expression: Any) -> int:
        if expression is None:
            raise UnsupportedRule('empty DWARF expression')
        try:
            first = expression[0]
        except (TypeError, IndexError, KeyError):
            first = None
        if hasattr(first, 'op_name'):
            operations = expression
        else:
            operations = DWARFExprParser(self.entry.structs).parse_expr(expression)

        stack: list[int] = []

        def pop() -> int:
            if not stack:
                raise UnsupportedRule('DWARF expression stack underflow')
            return stack.pop()

        def push(value: int) -> None:
            stack.append(int(value))

        def read(address: int, size: int | None = None) -> int:
            read_size = self.address_size if size is None else size
            data = self.memory.read(address, read_size)
            if data is None:
                raise MissingSample(address, read_size)
            return int.from_bytes(
                data, 'little' if self.entry.structs.little_endian else 'big')

        for op in operations:
            name = op.op_name
            args = op.args
            if name.startswith('DW_OP_lit'):
                push(int(name[len('DW_OP_lit'):]))
            elif name in (
                    'DW_OP_const1u', 'DW_OP_const1s',
                    'DW_OP_const2u', 'DW_OP_const2s',
                    'DW_OP_const4u', 'DW_OP_const4s',
                    'DW_OP_const8u', 'DW_OP_const8s',
                    'DW_OP_constu', 'DW_OP_consts'):
                push(int(args[0]))
            elif (name.startswith('DW_OP_breg')
                  and name[len('DW_OP_breg'):].isdigit()):
                number = int(name[len('DW_OP_breg'):])
                push(self.context.register(number) + int(args[0]))
            elif name == 'DW_OP_bregx':
                push(self.context.register(int(args[0])) + int(args[1]))
            elif (name.startswith('DW_OP_reg')
                  and name[len('DW_OP_reg'):].isdigit()):
                push(self.context.register(int(name[len('DW_OP_reg'):])))
            elif name == 'DW_OP_regx':
                push(self.context.register(int(args[0])))
            elif name == 'DW_OP_addr':
                push(int(args[0]) + self.context.load_bias)
            elif name == 'DW_OP_plus_uconst':
                stack[-1] += int(args[0])
            elif name == 'DW_OP_plus':
                right = pop()
                left = pop()
                push(left + right)
            elif name == 'DW_OP_minus':
                right = pop()
                left = pop()
                push(left - right)
            elif name == 'DW_OP_mul':
                right = pop()
                left = pop()
                push(left * right)
            elif name == 'DW_OP_div':
                right = pop()
                left = pop()
                if right == 0:
                    raise UnsupportedRule('division by zero in DWARF expression')
                push(int(left / right))
            elif name == 'DW_OP_mod':
                right = pop()
                left = pop()
                if right == 0:
                    raise UnsupportedRule('modulo by zero in DWARF expression')
                push(left % right)
            elif name == 'DW_OP_and':
                right = pop()
                left = pop()
                push(left & right)
            elif name == 'DW_OP_or':
                right = pop()
                left = pop()
                push(left | right)
            elif name == 'DW_OP_xor':
                right = pop()
                left = pop()
                push(left ^ right)
            elif name == 'DW_OP_shl':
                right = pop()
                left = pop()
                push(left << right)
            elif name == 'DW_OP_shr':
                right = pop()
                left = pop()
                push(left >> right)
            elif name == 'DW_OP_shra':
                right = pop()
                left = pop()
                push(left >> right)
            elif name == 'DW_OP_neg':
                push(-pop())
            elif name == 'DW_OP_not':
                push(~pop())
            elif name == 'DW_OP_abs':
                push(abs(pop()))
            elif name == 'DW_OP_eq':
                right = pop()
                left = pop()
                push(int(left == right))
            elif name == 'DW_OP_ne':
                right = pop()
                left = pop()
                push(int(left != right))
            elif name == 'DW_OP_lt':
                right = pop()
                left = pop()
                push(int(left < right))
            elif name == 'DW_OP_le':
                right = pop()
                left = pop()
                push(int(left <= right))
            elif name == 'DW_OP_gt':
                right = pop()
                left = pop()
                push(int(left > right))
            elif name == 'DW_OP_ge':
                right = pop()
                left = pop()
                push(int(left >= right))
            elif name == 'DW_OP_dup':
                if not stack:
                    raise UnsupportedRule('DWARF expression stack underflow')
                push(stack[-1])
            elif name == 'DW_OP_drop':
                pop()
            elif name == 'DW_OP_over':
                if len(stack) < 2:
                    raise UnsupportedRule('DWARF expression stack underflow')
                push(stack[-2])
            elif name == 'DW_OP_pick':
                index = int(args[0])
                if index >= len(stack):
                    raise UnsupportedRule('DWARF expression stack underflow')
                push(stack[-1 - index])
            elif name == 'DW_OP_swap':
                if len(stack) < 2:
                    raise UnsupportedRule('DWARF expression stack underflow')
                stack[-1], stack[-2] = stack[-2], stack[-1]
            elif name == 'DW_OP_rot':
                if len(stack) < 3:
                    raise UnsupportedRule('DWARF expression stack underflow')
                stack[-1], stack[-2], stack[-3] = stack[-2], stack[-3], stack[-1]
            elif name == 'DW_OP_deref':
                push(read(pop()))
            elif name == 'DW_OP_deref_size':
                push(read(pop(), int(args[0])))
            elif name == 'DW_OP_call_frame_cfa':
                if self.cfa is None:
                    raise UnsupportedRule(
                        'DW_OP_call_frame_cfa used where the CFA is unknown')
                push(self.cfa)
            elif name in ('DW_OP_nop', 'DW_OP_stack_value'):
                pass
            else:
                raise UnsupportedRule(f'unsupported DWARF expression op: {name}')

        if len(stack) != 1:
            raise UnsupportedRule(
                f'DWARF expression left {len(stack)} value(s) on the stack')
        return stack[0]


def _jsonify(value: Any) -> Any:
    if isinstance(value, RegisterRule):
        return {'type': value.type, 'arg': _jsonify(value.arg)}
    if isinstance(value, CFARule):
        return {
            'reg': value.reg,
            'offset': value.offset,
            'expr': _jsonify(value.expr),
        }
    if isinstance(value, bytes):
        return value.hex()
    if isinstance(value, bytearray):
        return bytes(value).hex()
    if isinstance(value, Mapping):
        return {key: _jsonify(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_jsonify(item) for item in value]
    if isinstance(value, StrEnum):
        return str(value)
    return value


@dataclass
class FrameReplayReport:
    """The evidence produced by replaying CFI for one stopped frame.

    ``status`` separates a missing memory sample from a missing unwind rule.
    The ``confirmed`` fields (the matching row, CFA rule and return-address
    rule) remain available even when the saved return address could not be
    read. ``return_address`` is only set once its value has actually been
    recovered; a computed stack slot address is never reported as a recovered
    PC.
    """

    status: ReplayStatus
    pc: int
    module_pc: int
    load_bias: int = 0
    row_pc: int | None = None
    cfa_rule: CFARule | None = None
    cfa: int | None = None
    return_address_register: int | None = None
    return_address_rule: RegisterRule | None = None
    return_address: int | None = None
    previous_frame: dict[str, Any] | None = None
    evidence: dict[str, Any] = field(default_factory=dict)
    row_rules: dict[int, dict[str, Any]] = field(default_factory=dict)
    missing: list[dict[str, Any]] = field(default_factory=list)
    reason: str | None = None
    fde: dict[str, Any] | None = None
    cie: dict[str, Any] | None = None

    @property
    def recovered(self) -> bool:
        return self.return_address is not None

    @property
    def complete(self) -> bool:
        return self.recovered and self.cfa is not None

    @property
    def missing_sample(self) -> bool:
        return any(item.get('kind') == 'sample' for item in self.missing)

    @property
    def no_unwind_rule(self) -> bool:
        return self.status == ReplayStatus.NO_UNWIND_RULE

    @property
    def missing_register(self) -> bool:
        return any(item.get('kind') == 'register' for item in self.missing)

    @property
    def no_rule(self) -> bool:
        return self.no_unwind_rule

    @property
    def missing_data(self) -> bool:
        return self.missing_sample

    @property
    def outcome(self) -> ReplayStatus:
        return self.status

    @property
    def result(self) -> ReplayStatus:
        return self.status

    @property
    def status_code(self) -> str:
        return self.status.name

    @property
    def status_name(self) -> str:
        return self.status.value

    @property
    def ra(self) -> int | None:
        return self.return_address

    @property
    def cfa_value(self) -> int | None:
        return self.cfa

    @property
    def row(self) -> int | None:
        return self.row_pc

    @property
    def rules(self) -> dict[int, dict[str, Any]]:
        return self.row_rules

    @property
    def rule(self) -> RegisterRule | None:
        return self.return_address_rule

    @property
    def unwind_rule(self) -> RegisterRule | None:
        return self.return_address_rule

    @property
    def source(self) -> str | None:
        return self.evidence.get('recovery')

    @property
    def sampled_bytes(self) -> bytes | None:
        sample = self.evidence.get('sample') or {}
        return sample.get('bytes')

    @property
    def sample(self) -> dict[str, Any] | None:
        return self.evidence.get('sample')

    @property
    def error(self) -> str | None:
        return self.reason

    @property
    def confirmed(self) -> dict[str, Any]:
        return {
            'pc': self.pc,
            'module_pc': self.module_pc,
            'row_pc': self.row_pc,
            'cfa_rule': self.cfa_rule,
            'cfa': self.cfa,
            'return_address_register': self.return_address_register,
            'return_address_rule': self.return_address_rule,
            'fde': self.fde,
            'cie': self.cie,
        }

    @property
    def from_register(self) -> bool:
        return bool(self.evidence.get('from_register'))

    @property
    def from_stack(self) -> bool:
        return bool(self.evidence.get('from_stack'))

    @property
    def caller_pc(self) -> int | None:
        return self.return_address

    @property
    def previous_pc(self) -> int | None:
        return self.return_address

    @property
    def call_site(self) -> int | None:
        return None if self.return_address is None else self.return_address - 1

    @property
    def previous_module_pc(self) -> int | None:
        if self.return_address is None:
            return None
        return self.return_address - self.load_bias

    @property
    def link_pc(self) -> int:
        return self.module_pc

    @property
    def original_pc(self) -> int:
        return self.module_pc

    @property
    def stack_recovered(self) -> bool:
        return self.from_stack and self.recovered

    @property
    def register_recovered(self) -> bool:
        return self.from_register and self.recovered

    def __getitem__(self, name: str) -> Any:
        return getattr(self, name)

    def get(self, name: str, default: Any = None) -> Any:
        return getattr(self, name, default)

    def to_dict(self) -> dict[str, Any]:
        return _jsonify({
            'status': self.status,
            'pc': self.pc,
            'module_pc': self.module_pc,
            'link_pc': self.link_pc,
            'original_pc': self.original_pc,
            'load_bias': self.load_bias,
            'row_pc': self.row_pc,
            'cfa_rule': self.cfa_rule,
            'cfa': self.cfa,
            'return_address_register': self.return_address_register,
            'return_address_rule': self.return_address_rule,
            'return_address': self.return_address,
            'caller_pc': self.caller_pc,
            'call_site': self.call_site,
            'previous_module_pc': self.previous_module_pc,
            'previous_frame': self.previous_frame,
            'evidence': self.evidence,
            'row_rules': self.row_rules,
            'missing': self.missing,
            'reason': self.reason,
            'fde': self.fde,
            'cie': self.cie,
            'recovered': self.recovered,
            'complete': self.complete,
            'missing_sample': self.missing_sample,
            'no_unwind_rule': self.no_unwind_rule,
        })

    as_dict = to_dict

    def to_json(self) -> str:
        import json
        return json.dumps(self.to_dict())

    json = to_json

    def keys(self) -> Any:
        return self.to_dict().keys()

    def items(self) -> Any:
        return self.to_dict().items()

    def values(self) -> Any:
        return self.to_dict().values()

    def __repr__(self) -> str:
        return (
            f'FrameReplayReport(status={self.status!s}, '
            f'module_pc={self.module_pc:#x}, '
            f'row_pc={"None" if self.row_pc is None else hex(self.row_pc)}, '
            f'return_address={"None" if self.return_address is None else hex(self.return_address)})')


class UnwindReplay:
    """Reusable, stateless entry point for replaying CFI at stop points.

    An instance retains only the CFI entries and a static address index. It
    does not cache per-stop contexts, reports, requested addresses, or sampled
    stacks, so a batch of stops does not grow the replay object.
    """

    def __init__(self, cfi: Any, *, load_bias: int = 0) -> None:
        self.load_bias = load_bias
        self._entries, self._fdes = self._select_entries(cfi)
        index = []
        for fde in self._fdes:
            start = int(fde['initial_location'])
            end = start + int(fde['address_range'])
            index.append((start, end, fde))
        self._index = sorted(index)
        self._starts = [entry[0] for entry in self._index]

    @staticmethod
    def _select_entries(cfi: Any) -> tuple[list[CFIEntry | ZERO], list[FDE]]:
        if isinstance(cfi, (list, tuple)):
            entries = list(cfi)
        elif isinstance(cfi, CFIEntry):
            entries = [cfi]
        elif hasattr(cfi, 'get_dwarf_info') and callable(cfi.get_dwarf_info):
            dwarf_info = cfi.get_dwarf_info()
            entries = UnwindReplay._entries_from_dwarf_info(dwarf_info)
        elif hasattr(cfi, 'EH_CFI_entries'):
            entries = UnwindReplay._entries_from_dwarf_info(cfi)
        elif hasattr(cfi, 'get_entries') and callable(cfi.get_entries):
            entries = cfi.get_entries()
        else:
            try:
                entries = list(cfi)
            except TypeError:
                raise TypeError(
                    'expected CFI entries, CallFrameInfo, DWARFInfo or ELFFile')
        fdes = [entry for entry in entries if isinstance(entry, FDE)]
        return entries, fdes

    @staticmethod
    def _entries_from_dwarf_info(dwarf_info: Any) -> list[CFIEntry | ZERO]:
        if getattr(dwarf_info, 'has_EH_CFI', lambda: False)():
            return dwarf_info.EH_CFI_entries()
        if getattr(dwarf_info, 'has_CFI', lambda: False)():
            return dwarf_info.CFI_entries()
        return []

    def find_fde_for_pc(self, pc: int) -> FDE | None:
        """Return the FDE covering a link-time address, or None."""
        if not self._index:
            return None
        index = bisect_right(self._starts, pc) - 1
        if index < 0:
            return None
        # Overlapping FDEs are unusual but legal in some toolchains, so walk
        # back until the highest-starting covering range is found.
        while index >= 0:
            start, end, fde = self._index[index]
            if start <= pc < end:
                return fde
            index -= 1
        return None

    get_fde_for_pc = find_fde_for_pc

    def replay(
        self,
        context: Any = None,
        memory: Any = None,
        *,
        pc: int | None = None,
        registers: Any = None,
        load_bias: int | None = None,
        address_size: int | None = None,
        base: int | None = None,
    ) -> FrameReplayReport:
        """Replay one stop and return a :class:`FrameReplayReport`."""
        context, memory, registers, pc = _coerce_stop_arguments(
            context, memory, registers, pc)
        context_object = UnwindContext.from_value(
            context,
            registers=registers,
            load_bias=self.load_bias if load_bias is None else load_bias,
            address_size=address_size,
            pc=pc)
        memory_view = (
            memory if isinstance(memory, SampleMemory)
            else SampleMemory(memory, base=base))

        module_pc = context_object.module_pc
        report = FrameReplayReport(
            status=ReplayStatus.NO_UNWIND_RULE,
            pc=context_object.pc,
            module_pc=module_pc,
            load_bias=context_object.load_bias)

        fde = self.find_fde_for_pc(module_pc)
        if fde is None:
            report.reason = 'no FDE covers this pc'
            return report

        start = int(fde['initial_location'])
        report.fde = {
            'offset': fde.offset,
            'initial_location': start,
            'address_range': int(fde['address_range']),
        }
        report.cie = {
            'offset': None if fde.cie is None else fde.cie.offset,
        }

        row = fde.get_row_for_pc(module_pc)
        if row is None:
            report.reason = 'the FDE has no row for this pc'
            return report

        report.row_pc = int(row['pc'])
        cfa_rule = row.get('cfa')
        if not isinstance(cfa_rule, CFARule):
            report.reason = 'the row has no CFA rule'
            return report
        report.cfa_rule = copy.copy(cfa_rule)

        # Return-address rule lookup is independent of the CFA computation.
        # Record it first so a missing CFA sample still leaves the confirmed
        # row and register rule in the report.
        assert fde.cie is not None
        return_address_register = int(fde.cie['return_address_register'])
        report.return_address_register = return_address_register

        return_rule = row.get(return_address_register)
        if not isinstance(return_rule, RegisterRule):
            report.reason = (
                f'no rule for return-address register '
                f'{return_address_register}')
            return report
        report.return_address_rule = copy.copy(return_rule)
        report.evidence = _rule_evidence(
            return_address_register, return_rule, report.cfa)
        if return_rule.type == RegisterRule.UNDEFINED:
            report.reason = (
                f'return-address register {return_address_register} is undefined')
            return report

        # Rule evidence (without memory reads) is available even before the
        # CFA has been computed.
        for register, rule in row.items():
            if register in ('pc', 'cfa') or not isinstance(rule, RegisterRule):
                continue
            report.row_rules[int(register)] = _rule_evidence(
                int(register), rule, report.cfa)

        # Compute the CFA. It is confirmed information and is retained even if
        # the saved return address cannot be read below.
        try:
            report.cfa = self._compute_cfa(fde, context_object, memory_view, cfa_rule)
        except MissingRegister as error:
            report.status = ReplayStatus.MISSING_REGISTER
            report.reason = str(error)
            report.missing.append(
                {'kind': 'register', 'register': error.register, 'role': 'cfa'})
            return report
        except MissingSample as error:
            report.status = ReplayStatus.MISSING_SAMPLE
            report.reason = str(error)
            report.missing.append(
                {'kind': 'sample', 'address': error.address,
                 'size': error.size, 'role': 'cfa'})
            return report
        except UnsupportedRule as error:
            report.status = ReplayStatus.UNSUPPORTED
            report.reason = str(error)
            return report

        # Record every rule in the row without touching memory for them. This
        # is the evidence that lets adjacent stops be compared: for instance a
        # register rule at one pc can become a stack rule at the next pc.
        for register, rule in row.items():
            if register in ('pc', 'cfa') or not isinstance(rule, RegisterRule):
                continue
            report.row_rules[int(register)] = _rule_evidence(
                int(register), rule, report.cfa)

        report.evidence = _rule_evidence(
            return_address_register, return_rule, report.cfa)

        try:
            value, sample = self._recover_register(
                fde,
                return_address_register,
                return_rule,
                context_object,
                memory_view,
                report.cfa)
        except MissingRegister as error:
            report.status = ReplayStatus.MISSING_REGISTER
            report.reason = str(error)
            report.missing.append(
                {'kind': 'register', 'register': error.register,
                 'role': 'return-address'})
            return report
        except MissingSample as error:
            report.status = ReplayStatus.MISSING_SAMPLE
            report.reason = str(error)
            report.missing.append(
                {'kind': 'sample', 'address': error.address,
                 'size': error.size, 'role': 'return-address'})
            return report
        except UnsupportedRule as error:
            report.status = ReplayStatus.UNSUPPORTED
            report.reason = str(error)
            return report

        report.return_address = value
        report.status = ReplayStatus.RECOVERED
        report.evidence['recovered'] = True
        report.evidence['speculative'] = False
        if sample is not None:
            report.evidence['sample'] = sample
            report.evidence['target_address'] = sample['address']
            report.evidence['address'] = sample['address']
        report.evidence['size'] = self._address_size(fde, context_object)
        report.previous_frame = {
            'pc': value,
            'return_address': value,
            'call_site': value - 1,
            'module_pc': value - context_object.load_bias,
            'cfa': report.cfa,
            'return_address_register': return_address_register,
            'recovery': report.evidence.get('recovery'),
        }
        return report

    replay_stop = replay
    __call__ = replay

    @staticmethod
    def _address_size(fde: FDE, context: UnwindContext) -> int:
        return context.address_size or int(fde.structs.address_size)

    def _compute_cfa(
        self,
        fde: FDE,
        context: UnwindContext,
        memory: SampleMemory,
        cfa_rule: CFARule,
    ) -> int:
        if cfa_rule.expr is not None:
            return _ExpressionEvaluator(
                fde, context, memory, cfa=None).evaluate(cfa_rule.expr)
        if cfa_rule.reg is None or cfa_rule.offset is None:
            raise UnsupportedRule('the CFA rule has neither a register nor an expression')
        return context.register(cfa_rule.reg) + cfa_rule.offset

    def _recover_register(
        self,
        fde: FDE,
        register: int,
        rule: RegisterRule,
        context: UnwindContext,
        memory: SampleMemory,
        cfa: int | None,
    ) -> tuple[int, dict[str, Any] | None]:
        address_size = self._address_size(fde, context)

        if rule.type == RegisterRule.REGISTER:
            return context.register(int(rule.arg)), None
        if rule.type == RegisterRule.SAME_VALUE:
            return context.register(register), None
        if rule.type == RegisterRule.VAL_OFFSET:
            if cfa is None or not isinstance(rule.arg, int):
                raise UnsupportedRule('VAL_OFFSET rule needs a CFA and an offset')
            return cfa + rule.arg, None
        if rule.type == RegisterRule.OFFSET:
            if cfa is None or not isinstance(rule.arg, int):
                raise UnsupportedRule('OFFSET rule needs a CFA and an offset')
            address = cfa + rule.arg
            data = memory.read(address, address_size)
            if data is None:
                raise MissingSample(address, address_size)
            value = int.from_bytes(
                data, 'little' if fde.structs.little_endian else 'big')
            return value, {
                'address': address,
                'size': address_size,
                'bytes': data,
                'hex': data.hex(),
            }
        if rule.type == RegisterRule.VAL_EXPRESSION:
            return _ExpressionEvaluator(
                fde, context, memory, cfa=cfa).evaluate(rule.arg), None
        if rule.type == RegisterRule.EXPRESSION:
            address = _ExpressionEvaluator(
                fde, context, memory, cfa=cfa).evaluate(rule.arg)
            data = memory.read(address, address_size)
            if data is None:
                raise MissingSample(address, address_size)
            value = int.from_bytes(
                data, 'little' if fde.structs.little_endian else 'big')
            return value, {
                'address': address,
                'size': address_size,
                'bytes': data,
                'hex': data.hex(),
            }
        if rule.type == RegisterRule.UNDEFINED:
            raise UnsupportedRule(
                f'return-address register {register} is marked undefined')
        raise UnsupportedRule(f'unsupported register rule: {rule.type}')


CallFrameReplay = UnwindReplay
UnwindReplayer = UnwindReplay
CallFrameReplayer = UnwindReplay
FrameReplay = UnwindReplay
StopContext = UnwindContext
FrameContext = UnwindContext
MemorySample = SampleMemory
ReplayReport = FrameReplayReport
UnwindReport = FrameReplayReport
UnwindReplayReport = FrameReplayReport


def replay_unwind(
    cfi: Any = None,
    context: Any = None,
    memory: Any = None,
    registers: Any = None,
    *,
    entries: Any = None,
    cfi_entries: Any = None,
    pc: int | None = None,
    load_bias: int | None = None,
    address_size: int | None = None,
    base: int | None = None,
) -> FrameReplayReport:
    """Replay a stop against CFI, using a read-only memory sample.

    ``cfi`` may be a :class:`CallFrameInfo`, a list of CIE/FDE entries, a
    single :class:`FDE`, a :class:`DWARFInfo`, or an ``ELFFile``.

    Example::

        report = replay_unwind(
            dwarf_info,
            {'pc': 0x401234, 'registers': {7: 0x7fffffffe000}},
            memory={0x7fffffffe010: b'\\x00\\x00\\x00\\x00\\x00\\x00\\x00\\x00'},
            load_bias=0x400000)
        report.return_address

    The function does not retain the context or memory sample in any global
    cache, which keeps repeated batch replays bounded.
    """
    if cfi is None:
        cfi = entries if entries is not None else cfi_entries
    if cfi is None:
        raise ValueError('cfi/entries must be provided')
    return UnwindReplay(cfi).replay(
        context,
        memory,
        pc=pc,
        registers=registers,
        load_bias=load_bias,
        address_size=address_size,
        base=base)


replay_frame = replay_unwind
unwind_replay = replay_unwind
replay_stop = replay_unwind
get_frame_replay = replay_unwind
unwind_frame = replay_unwind
replay_call_frame = replay_unwind
get_unwind_replay = replay_unwind
