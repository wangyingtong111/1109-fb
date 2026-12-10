"""Decode the built firmware words to sanity-check instruction encoding."""

from __future__ import annotations

import pathlib
import struct
import sys

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))

from rv32asm import REG  # noqa: E402


def name_of(regnum: int) -> str:
    for name, value in REG.items():
        if value == regnum and not name.startswith("x"):
            return name
    return f"x{regnum}"


def signed(value: int, bits: int) -> int:
    if value & (1 << (bits - 1)):
        return value - (1 << bits)
    return value


def disasm(word: int) -> str:
    opcode = word & 0x7F
    rd = (word >> 7) & 0x1F
    f3 = (word >> 12) & 0x7
    rs1 = (word >> 15) & 0x1F
    rs2 = (word >> 20) & 0x1F
    f7 = (word >> 25) & 0x7F
    i_imm = signed((word >> 20) & 0xFFF, 12)
    if opcode == 0x37:
        return f"lui {name_of(rd)}, 0x{word & 0xFFFFF000:08x}"
    if opcode == 0x13:
        return f"op-immediate f3={f3} {name_of(rd)},{name_of(rs1)},{i_imm}"
    if opcode == 0x33:
        return f"op f3={f3} f7={f7:#x} {name_of(rd)},{name_of(rs1)},{name_of(rs2)}"
    if opcode == 0x23:
        imm = signed(((word >> 25) << 5) | ((word >> 7) & 0x1F), 12)
        return f"store f3={f3} {name_of(rs2)},{imm}({name_of(rs1)})"
    if opcode == 0x03:
        return f"load f3={f3} {name_of(rd)},{i_imm}({name_of(rs1)})"
    if opcode == 0x63:
        b12 = (word >> 31) & 1
        b11 = (word >> 7) & 1
        b10_5 = (word >> 25) & 0x3F
        b4_1 = (word >> 8) & 0xF
        imm = signed((b12 << 12) | (b11 << 11) | (b10_5 << 5) | (b4_1 << 1), 13)
        return f"branch f3={f3} {name_of(rs1)},{name_of(rs2)},off={imm}"
    if opcode == 0x6F:
        return f"jal {name_of(rd)}, ..."
    if opcode == 0x67:
        return f"jalr {name_of(rd)},{i_imm}({name_of(rs1)})"
    if opcode == 0x73:
        csr = (word >> 20) & 0xFFF
        return f"system csr=0x{csr:03x} f3={f3} rd={name_of(rd)} rs1={name_of(rs1)} word=0x{word:08x}"
    return f".word 0x{word:08x}"


def main() -> int:
    sys.path.insert(0, str(ROOT.parents[0]))
    from elftools.elf.elffile import ELFFile  # noqa: E402

    elf_name = sys.argv[1] if len(sys.argv) > 1 else "measure_none.elf"
    elf_path = ROOT / "build" / elf_name
    with elf_path.open("rb") as handle:
        parsed = ELFFile(handle)
        text = parsed.get_section_by_name(".text")
        text_off = text["sh_offset"]
        text_addr = text["sh_addr"]
        size = text["sh_size"]
        elf = elf_path.read_bytes()
    for index in range(size // 4):
        word = struct.unpack_from("<I", elf, text_off + index * 4)[0]
        print(f"{text_addr + index * 4:08x}: {word:08x}  {disasm(word)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
