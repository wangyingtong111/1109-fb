"""Assemble the measurement firmware and emit one ELF per run configuration.

Run configurations differ only in the MODE_MAGIC initial word in ``.data``, so
each produced ELF is a self-contained, reproducible measurement image and mode
selection does not depend on any runtime loader injection.
"""

from __future__ import annotations

import json
import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))

from elfbuild import (  # noqa: E402
    Elf32Builder,
    Section,
    SHF_ALLOC,
    SHF_EXECINSTR,
    SHF_WRITE,
    SHT_PROGBITS,
    STB_GLOBAL,
    STT_FUNC,
    STT_OBJECT,
)
from rv32asm import assemble, to_bytes  # noqa: E402

RAM_BASE = 0x80000000
TEXT_BASE = 0x80000000
RODATA_BASE = 0x80004000
DATA_BASE = 0x80001000
MODE_DIAG_BIT = 0x100

# (variant name, low mode byte, diagnostics enabled)
RUN_VARIANTS = [
    ("none", 0, False),
    ("entry1", 1, False),
    ("entry1_diag", 1, True),
    ("entry2", 2, False),
    ("entry2_diag", 2, True),
    ("both_diag", 3, True),
]


def _flat_image(builder: Elf32Builder) -> bytes:
    image = bytearray()
    cursor = None
    for sec in builder.sections:
        if not (sec.flags & SHF_ALLOC):
            continue
        if cursor is None:
            cursor = sec.addr
        if sec.addr < cursor:
            raise SystemExit("sections are not address-sorted for the flat image")
        image += b"\x00" * (sec.addr - cursor)
        image += sec.data
        cursor = sec.addr + len(sec.data)
    return bytes(image)


def build_variant(root: pathlib.Path, program, text_bytes: bytes,
                  rodata_symbols, text_symbols, name: str, mode_word: int) -> dict:
    data_blob = bytearray(0x400)
    data_blob[0:4] = mode_word.to_bytes(4, "little", signed=False)

    builder = Elf32Builder(entry=TEXT_BASE)
    builder.add(Section(
        name=".text",
        sh_type=SHT_PROGBITS,
        flags=SHF_ALLOC | SHF_EXECINSTR,
        addr=TEXT_BASE,
        data=text_bytes,
        symbols=text_symbols,
    ))
    builder.add(Section(
        name=".data",
        sh_type=SHT_PROGBITS,
        flags=SHF_ALLOC | SHF_WRITE,
        addr=DATA_BASE,
        data=bytes(data_blob),
        symbols=[
            ("MODE_MAGIC", DATA_BASE, 4, STB_GLOBAL, STT_OBJECT),
            ("trap_frame", DATA_BASE, 64, STB_GLOBAL, STT_OBJECT),
            ("event_log", DATA_BASE + 64, 0x400 - 64, STB_GLOBAL, STT_OBJECT),
        ],
    ))
    builder.add(Section(
        name=".rodata",
        sh_type=SHT_PROGBITS,
        flags=SHF_ALLOC,
        addr=RODATA_BASE,
        data=bytes(program.rodata),
        symbols=rodata_symbols,
    ))

    build_dir = root / "build"
    elf_path = build_dir / f"{name}.elf"
    bin_path = build_dir / f"{name}.bin"
    map_path = build_dir / f"{name}.map.json"
    elf_path.write_bytes(builder.build())
    bin_path.write_bytes(_flat_image(builder))

    address_map = {
        "variant": name,
        "mode_word": mode_word,
        "ram_base": RAM_BASE,
        "text_base": TEXT_BASE,
        "rodata_base": RODATA_BASE,
        "data_base": DATA_BASE,
        "mode_magic": DATA_BASE,
        "event_log": DATA_BASE + 64,
        "entry_points": {
            "1": {
                "function": "test_exc_1",
                "illegal": program.labels["exc1_illegal"],
                "resume": program.labels["exc1_resume"],
                "range": [program.labels["test_exc_1"], program.labels["test_exc_2"]],
            },
            "2": {
                "function": "test_exc_2",
                "illegal": program.labels["exc2_illegal"],
                "resume": program.labels["exc2_resume"],
                "range": [program.labels["test_exc_2"], program.labels["shared_tail"]],
            },
        },
        "trap_entry": program.labels["trap_entry"],
        "symbols": {n: {"addr": a, "size": s} for n, a, s, _ in program.func_symbols},
        "rodata": dict(program.rodata_labels),
    }
    map_path.write_text(json.dumps(address_map, indent=2))
    return {"elf": elf_path, "bin": bin_path, "map": map_path,
            "mode_word": mode_word, "variant": name}


def main() -> int:
    root = pathlib.Path(__file__).resolve().parents[1]
    source = (root / "firmware" / "firmware.s").read_text().splitlines()
    program = assemble(source, TEXT_BASE, rodata_base=RODATA_BASE)
    text_bytes = to_bytes(program)
    if len(text_bytes) > RODATA_BASE - TEXT_BASE:
        raise SystemExit(".text overlaps .rodata region")

    ordered_ro = sorted(program.rodata_labels.items(), key=lambda kv: kv[1])
    rodata_symbols = []
    for position, (name, addr) in enumerate(ordered_ro):
        end = ordered_ro[position + 1][1] if position + 1 < len(ordered_ro) else RODATA_BASE + len(program.rodata)
        rodata_symbols.append((name, addr, end - addr, STB_GLOBAL, STT_OBJECT))

    text_symbols = [
        (name, addr, size, STB_GLOBAL, STT_FUNC)
        for name, addr, size, _stt in program.func_symbols
    ]

    for suffix, mode_byte, diag in RUN_VARIANTS:
        mode_word = mode_byte | (MODE_DIAG_BIT if diag else 0)
        item = build_variant(root, program, text_bytes, rodata_symbols,
                             text_symbols, f"measure_{suffix}", mode_word)
        print(f"built {item['elf'].name:26} mode=0x{mode_word:03x} "
              f"bin={item['bin'].stat().st_size}B")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
