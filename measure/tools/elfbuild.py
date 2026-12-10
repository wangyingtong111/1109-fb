"""Tiny ELF32 little-endian image builder for the bare-metal firmware.

The produced file is a real, standards-shaped ELF with section headers,
program headers and a symbol table so that pyelftools (the repository under
test) can report symbols and static entry ranges without special handling.
"""

from __future__ import annotations

import struct
from dataclasses import dataclass

ELFCLASS32 = 1
ELFDATA2LSB = 1
EV_CURRENT = 1
ET_EXEC = 2
EM_RISCV = 243

SHT_NULL = 0
SHT_PROGBITS = 1
SHT_SYMTAB = 2
SHT_STRTAB = 3
SHT_NOBITS = 8

SHF_WRITE = 0x1
SHF_ALLOC = 0x2
SHF_EXECINSTR = 0x4

PT_LOAD = 1
PF_X = 1
PF_W = 2
PF_R = 4

STB_GLOBAL = 1
STT_FUNC = 2
STT_OBJECT = 1


def align4(value: int) -> int:
    return (value + 3) & ~3


@dataclass
class Section:
    name: str
    sh_type: int
    flags: int
    addr: int
    data: bytes = b""
    nobits_size: int = 0
    symbols: list[tuple[str, int, int, int, int]] | None = None


class Elf32Builder:
    def __init__(self, entry: int):
        self.entry = entry
        self.sections: list[Section] = []

    def add(self, section: Section) -> None:
        self.sections.append(section)

    def build(self) -> bytes:
        # --- Section-header and symbol string tables ----------------------
        shstr = bytearray(b"\x00")
        sh_name: dict[str, int] = {}
        for name in [s.name for s in self.sections] + [".symtab", ".strtab", ".shstrtab"]:
            if name not in sh_name:
                sh_name[name] = len(shstr)
                shstr += name.encode() + b"\x00"

        strtab = bytearray(b"\x00")
        # (name_offset, value, size, info, other, section_index)
        symbols: list[tuple[int, int, int, int, int, int]] = [(0, 0, 0, 0, 0, 0)]
        for index, sec in enumerate(self.sections, start=1):
            for sym_name, value, size, bind, stype in sec.symbols or []:
                name_off = len(strtab)
                strtab += sym_name.encode() + b"\x00"
                symbols.append((name_off, value, size, (bind << 4) | stype, 0, index))

        symtab_bytes = b"".join(
            struct.pack("<IIIBBH", *entry) for entry in symbols
        )

        # --- Section indices ----------------------------------------------
        symtab_index = len(self.sections) + 1
        strtab_index = symtab_index + 1
        shstr_index = symtab_index + 2
        shnum = shstr_index + 1

        alloc_sections = [s for s in self.sections if s.flags & SHF_ALLOC]
        ehsize, phentsize, shentsize = 52, 32, 40
        phnum = len(alloc_sections)
        phoff = ehsize
        cursor = ehsize + phnum * phentsize

        # --- File layout: section data, symtab, strtab, shstr -------------
        layout: list[tuple[str, bytes]] = []
        offsets: dict[str, int] = {}

        def place(name: str, blob: bytes) -> None:
            nonlocal cursor
            cursor = align4(cursor)
            offsets[name] = cursor
            layout.append((name, blob))
            cursor += len(blob)

        for sec in self.sections:
            if sec.sh_type != SHT_NOBITS:
                place(sec.name, sec.data)
        place(".symtab", symtab_bytes)
        place(".strtab", bytes(strtab))
        place(".shstrtab", bytes(shstr))

        cursor = align4(cursor)
        shoff = cursor

        # --- ELF header ----------------------------------------------------
        out = bytearray()
        out += b"\x7fELF"
        out += bytes([ELFCLASS32, ELFDATA2LSB, EV_CURRENT, 0])
        out += b"\x00" * 8
        out += struct.pack(
            "<HHIIIIIHHHHHH",
            ET_EXEC, EM_RISCV, EV_CURRENT, self.entry, phoff, shoff,
            0, ehsize, phentsize, phnum, shentsize, shnum, shstr_index,
        )

        # --- Program headers ----------------------------------------------
        for sec in alloc_sections:
            p_flags = PF_R
            if sec.flags & SHF_EXECINSTR:
                p_flags |= PF_X
            if sec.flags & SHF_WRITE:
                p_flags |= PF_W
            file_size = sec.nobits_size if sec.sh_type == SHT_NOBITS else len(sec.data)
            out += struct.pack(
                "<IIIIIIII",
                PT_LOAD, sec.addr, sec.addr,
                offsets.get(sec.name, 0), file_size, file_size, p_flags, 4,
            )

        # --- Section blobs with alignment padding -------------------------
        for name, blob in layout:
            if len(out) < offsets[name]:
                out += b"\x00" * (offsets[name] - len(out))
            out += blob
        if len(out) < shoff:
            out += b"\x00" * (shoff - len(out))

        # --- Section headers: NULL then sections then tables --------------
        out += struct.pack("<IIIIIIIIII", 0, 0, 0, 0, 0, 0, 0, 0, 0, 0)
        for sec in self.sections:
            size = sec.nobits_size if sec.sh_type == SHT_NOBITS else len(sec.data)
            out += struct.pack(
                "<IIIIIIIIII",
                sh_name[sec.name], sec.sh_type, sec.flags, sec.addr,
                offsets.get(sec.name, 0), size, 0, 0, 4, 4,
            )
        out += struct.pack(
            "<IIIIIIIIII",
            sh_name[".symtab"], SHT_SYMTAB, 0, 0,
            offsets[".symtab"], len(symtab_bytes), strtab_index,
            1, 4, 16,
        )
        out += struct.pack(
            "<IIIIIIIIII",
            sh_name[".strtab"], SHT_STRTAB, 0, 0,
            offsets[".strtab"], len(strtab), 0, 0, 1, 0,
        )
        out += struct.pack(
            "<IIIIIIIIII",
            sh_name[".shstrtab"], SHT_STRTAB, 0, 0,
            offsets[".shstrtab"], len(shstr), 0, 0, 1, 0,
        )
        return bytes(out)
