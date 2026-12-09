"""Static catalog: calibration tables that exist in the ELF image.

This layer only reports what is *present in the file*. It never claims that a
run used any of the reported tables. Candidate identity is built from the
symbol plus image fingerprints so that two tables sharing a leading check
value remain distinct objects.
"""

from __future__ import annotations

import hashlib

from elftools.elf.elffile import ELFFile
from elftools.elf.sections import SymbolTableSection

from .model import CandidateTable

#: Default width of one calibration sample in bytes.
DEFAULT_ELEM_SIZE = 4


def catalog_candidates(
    elffile: ELFFile,
    image_sha256: str,
    *,
    name_predicate=lambda name: "calib" in name.lower(),
    elem_size: int = DEFAULT_ELEM_SIZE,
) -> list[CandidateTable]:
    """Enumerate static calibration-table candidates.

    A candidate is a defined ``STT_OBJECT`` symbol with a non-zero size whose
    name matches ``name_predicate``. Symbols (rather than raw sections) are
    used because the prompt's ambiguity is specifically between two named
    tables that may even live in the same section.
    """

    candidates: list[CandidateTable] = []
    sections = list(elffile.iter_sections())
    for section in sections:
        if not isinstance(section, SymbolTableSection):
            continue
        for symbol in section.iter_symbols():
            candidate = _maybe_candidate(
                symbol, elffile, image_sha256, name_predicate, elem_size
            )
            if candidate is not None:
                candidates.append(candidate)
    return candidates


def _maybe_candidate(
    symbol,
    elffile: ELFFile,
    image_sha256: str,
    name_predicate,
    elem_size: int,
) -> CandidateTable | None:
    name = symbol.name
    if not name or not name_predicate(name):
        return None
    if symbol["st_info"]["type"] != "STT_OBJECT":
        return None
    vaddr = int(symbol["st_value"])
    size = int(symbol["st_size"])
    if vaddr == 0 or size == 0:
        return None

    section = elffile.get_section(symbol["st_shndx"])
    section_name = section.name if section is not None else ""
    data = _read_symbol_bytes(elffile, symbol, size)
    if data is None or len(data) < elem_size:
        return None

    elem_count = size // elem_size
    check_value = _read_unsigned(data, 0, elem_size)
    table_id = _stable_id(image_sha256, name, vaddr, size)
    return CandidateTable(
        table_id=table_id,
        symbol=name,
        section=section_name,
        vaddr=vaddr,
        size=size,
        elem_size=elem_size,
        elem_count=elem_count,
        check_value=check_value,
        check_value_hex=f"0x{check_value:x}",
        sha256=hashlib.sha256(data).hexdigest(),
    )


def _read_symbol_bytes(elffile: ELFFile, symbol, size: int) -> bytes | None:
    """Resolve a symbol's bytes via its containing allocated section."""

    shndx = symbol["st_shndx"]
    section = elffile.get_section(shndx)
    if section is None:
        return None
    section_addr = int(section["sh_addr"])
    offset = int(symbol["st_value"]) - section_addr
    if offset < 0 or offset + size > section["sh_size"]:
        return None
    return section.data()[offset : offset + size]


def _read_unsigned(data: bytes, offset: int, elem_size: int) -> int:
    return int.from_bytes(data[offset : offset + elem_size], "little")


def _stable_id(image_sha256: str, name: str, vaddr: int, size: int) -> str:
    basis = f"{image_sha256}:{name}:0x{vaddr:x}:{size}".encode()
    return hashlib.sha256(basis).hexdigest()[:16]
