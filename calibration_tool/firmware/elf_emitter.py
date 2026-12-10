"""Pure-Python emitter for little-endian 32-bit ARM ELF firmware images.

The diagnostic toolchain cannot invoke a system linker, so the firmware and
its calibration data are packaged into a loadable ET_EXEC ELF directly. The
same file stays fully inspectable with pyelftools: every section, program
header and byte is discoverable through the standard API.

Allocatable sections are grouped into contiguous PT_LOAD segments by address,
so flash and RAM regions each get their own segment.
"""
import struct


def _u16(value):
    return struct.pack("<H", value & 0xFFFF)


def _u32(value):
    return struct.pack("<I", value & 0xFFFFFFFF)


class Section:
    def __init__(self, name, data, addr, sh_type=1, flags=1, addralign=4):
        self.name = name
        self.data = bytes(data)
        self.addr = addr
        self.sh_type = sh_type
        self.flags = flags
        self.addralign = addralign
        self.offset = 0


def emit_elf(path, entry_addr, sections, machine=40):
    sections = list(sections)
    name_table = b"\x00"
    name_offsets = {}
    for section in sections:
        name_offsets[section.name] = len(name_table)
        name_table += section.name.encode("ascii") + b"\x00"
    shstr_name = ".shstrtab"
    name_offsets[shstr_name] = len(name_table)
    name_table += shstr_name.encode("ascii") + b"\x00"

    ehsize, phentsize, shentsize = 52, 32, 40
    shnum = len(sections) + 2
    shstrndx = shnum - 1
    phoff = ehsize

    allocatable = sorted(
        (s for s in sections if s.flags & 2), key=lambda s: s.addr)
    segments = []
    current = []
    for section in allocatable:
        # Keep sections in the same address region together even across the
        # small 4-byte alignment padding inserted between flash sections.
        same_region = (
            current
            and section.addr - (current[-1].addr + len(current[-1].data)) <= 4
            and section.addr >= current[0].addr
            and (section.addr >> 28) == (current[0].addr >> 28)
        )
        if current and not same_region:
            segments.append(current)
            current = []
        current.append(section)
    if current:
        segments.append(current)

    phnum = len(segments)
    shoff = ehsize + phnum * phentsize
    cursor = shoff + shnum * shentsize

    segment_blobs = []
    for group in segments:
        seg_addr = group[0].addr
        seg_size = (group[-1].addr + len(group[-1].data)) - seg_addr
        blob = bytearray(seg_size)
        for section in group:
            section.offset = cursor + (section.addr - seg_addr)
            start = section.addr - seg_addr
            blob[start:start + len(section.data)] = section.data
        segment_blobs.append((seg_addr, seg_size, bytes(blob)))
        cursor += seg_size

    non_alloc = [s for s in sections if not (s.flags & 2)]
    for section in non_alloc:
        section.offset = cursor
        cursor += len(section.data)
    shstr_off = cursor

    elf = bytearray()
    elf += b"\x7fELF" + bytes([1, 1, 1, 0]) + b"\x00" * 8
    elf += _u16(2)              # ET_EXEC
    elf += _u16(machine)        # EM_ARM
    elf += _u32(1)
    elf += _u32(entry_addr)
    elf += _u32(phoff)
    elf += _u32(shoff)
    elf += _u32(0)
    elf += _u16(ehsize) + _u16(phentsize) + _u16(phnum)
    elf += _u16(shentsize) + _u16(shnum) + _u16(shstrndx)

    for seg_addr, seg_size, _blob in segment_blobs:
        first = next(s for s in allocatable if s.addr == seg_addr)
        elf += _u32(1) + _u32(first.offset) + _u32(seg_addr) + _u32(seg_addr)
        elf += _u32(seg_size) + _u32(seg_size) + _u32(7) + _u32(0x1000)

    def shdr(section):
        return (
            _u32(name_offsets[section.name])
            + _u32(section.sh_type)
            + _u32(section.flags)
            + _u32(section.addr)
            + _u32(section.offset)
            + _u32(len(section.data))
            + _u32(0) + _u32(0)
            + _u32(section.addralign) + _u32(0)
        )

    elf += _u32(0) * 10
    for section in sections:
        elf += shdr(section)
    elf += (
        _u32(name_offsets[shstr_name]) + _u32(3) + _u32(0) + _u32(0)
        + _u32(shstr_off) + _u32(len(name_table))
        + _u32(0) + _u32(0) + _u32(1) + _u32(0)
    )

    for _addr, _size, blob in segment_blobs:
        elf += blob
    for section in non_alloc:
        elf += section.data
    elf += name_table

    with open(path, "wb") as handle:
        handle.write(elf)
    return {
        "segments": [
            {"addr": addr, "size": size} for addr, size, _ in segment_blobs
        ],
        "sections": {s.name: {"addr": s.addr, "size": len(s.data)}
                     for s in sections},
    }
