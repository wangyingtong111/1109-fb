"""Quick smoke test: parse the built ELF with the repository pyelftools."""

from __future__ import annotations

import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from elftools.elf.elffile import ELFFile  # noqa: E402


def main() -> int:
    name = sys.argv[1] if len(sys.argv) > 1 else "none"
    if not name.endswith(".elf"):
        name = f"measure_{name}.elf"
    path = ROOT / "measure" / "build" / name
    with path.open("rb") as handle:
        elf = ELFFile(handle)
        print("class", elf.elfclass, "machine", elf["e_machine"],
              "type", elf["e_type"], "entry", hex(elf["e_entry"]))
        print("--- segments ---")
        for seg in elf.iter_segments():
            print(seg["p_type"], "vaddr", hex(seg["p_vaddr"]),
                  "filesz", seg["p_filesz"], "flags", seg["p_flags"])
        print("--- sections ---")
        for sec in elf.iter_sections():
            print(sec.name, sec["sh_type"], "addr", hex(sec["sh_addr"]),
                  "off", sec["sh_offset"], "size", sec["sh_size"])
        print("--- symbols ---")
        for sec in elf.iter_sections():
            if sec["sh_type"] == "SHT_SYMTAB":
                for sym in sec.iter_symbols():
                    if sym.name:
                        info = sym["st_info"]
                        print(f"{sym.name:16} {info['type']:9} "
                              f"{hex(sym['st_value']):12} size={sym['st_size']:5} "
                              f"shndx={sym['st_shndx']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
