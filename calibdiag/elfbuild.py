"""Minimal synthetic ELF64-LE builder for self-contained diagnostics tests.

This is not a general linker. It emits just enough of a relocatable-free,
little-endian 64-bit executable (ELF header, one program header, a handful of
sections, a symbol table and a GNU build-id note) for pyelftools to parse it
and for two calibration tables to be addressable at distinct runtime
addresses while sharing a leading check value.
"""

from __future__ import annotations

import struct

ELFCLASS64 = 2
ELFDATA2LSB = 1
EV_CURRENT = 1
ET_EXEC = 2
EM_X86_64 = 62

PT_LOAD = 1
PF_R = 4
PF_X = 1

SHT_NULL = 0
SHT_PROGBITS = 1
SHT_SYMTAB = 2
SHT_STRTAB = 3
SHT_NOTE = 7

SHF_WRITE = 1
SHF_ALLOC = 2
SHF_EXECINSTR = 4

STT_OBJECT = 1
STB_GLOBAL = 1

BASE = 0x400000
EHDR_SIZE = 0x40
PHDR_SIZE = 0x38
SHDR_SIZE = 0x40

NULL_IDX = 0
TEXT_IDX = 1
RODATA_IDX = 2
NOTE_IDX = 3
SHSTR_IDX = 4
STR_IDX = 5
SYM_IDX = 6


def build_elf(
    table_a: list[int],
    table_b: list[int],
    *,
    build_id: bytes = b"\x01\x02\x03\x04buildid",
) -> bytes:
    text = bytes(
        [
            0xB8, 0x3C, 0x00, 0x00, 0x00,  # mov eax,60
            0x31, 0xFF,                    # xor edi,edi
            0x0F, 0x05,                    # syscall
        ]
    )
    rodata = b"".join(struct.pack("<I", word) for word in table_a + table_b)
    len_a = len(table_a) * 4
    note = _build_id_note(build_id)

    shstrtab, sh_names = _string_table(
        [".text", ".rodata", ".note.gnu.build-id", ".shstrtab", ".strtab",
         ".symtab"]
    )
    strtab, sym_names = _string_table(["calib_table_a", "calib_table_b"])

    # Layout allocated sections with matching file offsets and vaddrs.
    cursor_off = _align(EHDR_SIZE + PHDR_SIZE, 16)
    cursor_va = _align(BASE + cursor_off, 16)
    text_off, text_va = cursor_off, cursor_va
    cursor_off = _align(cursor_off + len(text), 16)
    cursor_va = _align(cursor_va + len(text), 16)
    ro_off, ro_va = cursor_off, cursor_va
    cursor_off = _align(cursor_off + len(rodata), 16)
    cursor_va = _align(cursor_va + len(rodata), 16)
    note_off, note_va = cursor_off, cursor_va
    cursor_off = _align(cursor_off + len(note), 16)

    shstr_off = cursor_off
    cursor_off = _align(cursor_off + len(shstrtab), 16)
    str_off = cursor_off
    cursor_off = _align(cursor_off + len(strtab), 16)
    sym_off = cursor_off

    addr_a = ro_va
    addr_b = ro_va + len_a
    symtab = _symbol_table(
        sym_names,
        (addr_a, len_a),
        (addr_b, len(rodata) - len_a),
        ro_va,
    )
    cursor_off = _align(cursor_off + len(symtab), 16)
    shoff = cursor_off

    elf = bytearray()
    elf += _elf_header(text_va, shoff)
    elf += _program_header(text_off, text_va)
    _pad_to(elf, text_off)
    elf += text
    _pad_to(elf, ro_off)
    elf += rodata
    _pad_to(elf, note_off)
    elf += note
    _pad_to(elf, shstr_off)
    elf += shstrtab
    _pad_to(elf, str_off)
    elf += strtab
    _pad_to(elf, sym_off)
    elf += symtab
    _pad_to(elf, shoff)

    elf += _shdr(
        sh_names,
        dict(
            text=(text_off, text_va, len(text), SHT_PROGBITS,
                  SHF_ALLOC | SHF_EXECINSTR, 0),
            rodata=(ro_off, ro_va, len(rodata), SHT_PROGBITS, SHF_ALLOC, 0),
            note=(note_off, note_va, len(note), SHT_NOTE, SHF_ALLOC, 0),
            shstr=(shstr_off, 0, len(shstrtab), SHT_STRTAB, 0, 1),
            str=(str_off, 0, len(strtab), SHT_STRTAB, 0, 1),
            sym=(sym_off, 0, len(symtab), SHT_SYMTAB, 0, 8),
        ),
    )
    return bytes(elf)


def _string_table(names: list[str]) -> tuple[bytes, dict[str, int]]:
    table = bytearray(b"\x00")
    offsets: dict[str, int] = {}
    for name in names:
        offsets[name] = len(table)
        table += name.encode() + b"\x00"
    return bytes(table), offsets


def _symbol_table(
    names: dict[str, int],
    table_a: tuple[int, int],
    table_b: tuple[int, int],
    ro_va: int,
) -> bytes:
    rows = [struct.pack("<IBBHQQ", 0, 0, 0, 0, 0, 0)]
    info = (STB_GLOBAL << 4) | STT_OBJECT
    for name, (addr, size) in (
        ("calib_table_a", table_a),
        ("calib_table_b", table_b),
    ):
        rows.append(
            struct.pack(
                "<IBBHQQ", names[name], info, 0, RODATA_IDX, addr, size
            )
        )
    return b"".join(rows)


def _build_id_note(build_id: bytes) -> bytes:
    name = b"GNU\x00"
    desc = build_id + b"\x00" * (_align(len(build_id), 4) - len(build_id))
    nhdr = struct.pack("<III", len(name), len(build_id), 3)
    return nhdr + name + desc


def _elf_header(entry: int, shoff: int) -> bytes:
    ident = bytearray(16)
    ident[0:4] = b"\x7fELF"
    ident[4] = ELFCLASS64
    ident[5] = ELFDATA2LSB
    ident[6] = EV_CURRENT
    return struct.pack(
        "<16sHHIQQQIHHHHHH",
        bytes(ident),
        ET_EXEC,
        EM_X86_64,
        EV_CURRENT,
        entry,
        EHDR_SIZE,
        shoff,
        0,
        EHDR_SIZE,
        PHDR_SIZE,
        1,
        SHDR_SIZE,
        7,
        SHSTR_IDX,
    )


def _program_header(text_off: int, text_va: int) -> bytes:
    return struct.pack(
        "<IIQQQQQQ",
        PT_LOAD,
        PF_R | PF_X,
        text_off,
        text_va,
        text_va,
        0x400,
        0x400,
        0x1000,
    )


def _shdr(names: dict[str, int], layout: dict) -> bytes:
    rows = [struct.pack("<IIQQQQIIQQ", 0, SHT_NULL, 0, 0, 0, 0, 0, 0, 0, 0)]

    def add(name_key, sec_name, link=0, entsize=0):
        offset, addr, size, sh_type, flags, _ = layout[name_key]
        rows.append(
            struct.pack(
                "<IIQQQQIIQQ",
                names[sec_name],
                sh_type,
                flags,
                addr,
                offset,
                size,
                link,
                0,
                entsize,
                8 if sh_type == SHT_SYMTAB else entsize,
            )
        )

    add("text", ".text")
    add("rodata", ".rodata")
    add("note", ".note.gnu.build-id")
    add("shstr", ".shstrtab")
    add("str", ".strtab")
    rows.append(
        struct.pack(
            "<IIQQQQIIQQ",
            names[".symtab"],
            SHT_SYMTAB,
            0,
            0,
            layout["sym"][0],
            layout["sym"][2],
            STR_IDX,
            0,
            8,
            24,
        )
    )
    return b"".join(rows)


def _pad_to(buf: bytearray, offset: int) -> None:
    if len(buf) < offset:
        buf += b"\x00" * (offset - len(buf))


def _align(value: int, alignment: int) -> int:
    return (value + alignment - 1) // alignment * alignment
