"""Replayable records for shared-library images observed through GDB/MI.

GDB reports shared-library activity through asynchronous MI records such as
``=library-loaded`` and ``=library-unloaded``.  Those records are useful, but
they do not by themselves answer questions such as "which build of
``libfoo.so`` contained the address where thread 1 stopped two load cycles
ago?".

This module turns the stream of MI records into a small, ordered ledger:

* only records that change debugger state (load, unload, stop, thread-group
  exit) receive a semantic ordinal;
* ordinary target output and console/log text is ignored, so delayed output
  can never move a confirmed load or unload event;
* every load gets its own record, even when the file name is reused and the
  address ranges overlap a later load;
* a lookup takes both an address and the stop ordinal, which disambiguates
  overlapping ranges from different load cycles;
* a record whose identity could not be verified is still retained and can be
  found by file name, but address lookups report ``unknown`` instead of
  silently guessing.

The registry is transport agnostic.  Feed it parsed MI response dictionaries
from :class:`pygdbmi.gdbcontroller.GdbController`, or pass raw MI text to
:meth:`SharedImageRegistry.observe_mi`.
"""

from __future__ import annotations

import hashlib
import logging
import os
import re
import struct
import threading
from collections import OrderedDict
from copy import deepcopy
from dataclasses import dataclass, field, replace
from typing import (
    Any,
    Callable,
    Dict,
    Iterable,
    List,
    Mapping,
    Optional,
    Pattern,
    Sequence,
    Tuple,
    Union,
)

from pygdbmi import gdbmiparser


__all__ = [
    "AddressRange",
    "ImageLookupResult",
    "LoadListComparison",
    "LoadListEntry",
    "Observation",
    "RegistryStats",
    "SharedImageRecord",
    "SharedImageRegistry",
    "StopRecord",
    "parse_console_shared_library_list",
    "parse_shared_library_list",
    "read_elf_build_id",
    "sha256_file",
]


logger = logging.getLogger(__name__)

JsonDict = Dict[str, Any]
IdentityResolver = Callable[[Mapping[str, Any]], Optional[str]]


def _parse_int(value: Any) -> Optional[int]:
    """Parse an integer from the decimal/hex strings emitted by GDB."""
    if value is None:
        return None
    if isinstance(value, bool):
        return int(value)
    if isinstance(value, int):
        return value
    text = str(value).strip()
    if not text:
        return None
    try:
        return int(text, 0)
    except ValueError:
        try:
            return int(text, 16)
        except ValueError:
            return None


def _parse_bool(value: Any) -> Optional[bool]:
    if value is None:
        return None
    if isinstance(value, bool):
        return value
    if isinstance(value, int):
        return value != 0
    text = str(value).strip().lower()
    if text in ("1", "y", "yes", "true", "loaded"):
        return True
    if text in ("0", "n", "no", "false", "missing"):
        return False
    return None


def _basename(path: Optional[str]) -> Optional[str]:
    if not path:
        return None
    # GDB often reports POSIX paths while pygdbmi also runs on Windows, so do
    # not rely on the platform's path separator alone.
    value = str(path).replace("\\", "/").rstrip("/")
    if not value:
        return None
    return value.rsplit("/", 1)[-1]


def _as_dict(value: Any) -> JsonDict:
    if isinstance(value, Mapping):
        return {str(key): deepcopy(item) for key, item in value.items()}
    return {}


def _normalise_identity(value: Any) -> Optional[str]:
    if value is None:
        return None
    text = str(value).strip()
    if not text:
        return None
    return text


def _identity_from_payload(payload: Mapping[str, Any]) -> Tuple[Optional[str], Optional[str], bool]:
    """Return (identity, kind, verified) from fields that GDB may provide.

    A bare library path (or file name) is deliberately not treated as a
    verifiable identity.  It is kept as a search clue instead.
    """
    for key in (
        "build-id",
        "buildid",
        "build_id",
        "debug-id",
        "debug_id",
        "uuid",
        "checksum",
    ):
        value = _normalise_identity(payload.get(key))
        if value is not None:
            return value, key.replace("_", "-"), True

    gdb_id = _normalise_identity(payload.get("id"))
    if gdb_id is not None:
        lowered = gdb_id.lower()
        for prefix in ("build-id:", "buildid:", "sha256:", "sha1:"):
            if lowered.startswith(prefix):
                return gdb_id[len(prefix) :], prefix[:-1], True

    return None, None, False


def _ranges_from_payload(payload: Mapping[str, Any]) -> List["AddressRange"]:
    ranges: List[AddressRange] = []
    raw_ranges = payload.get("ranges")
    if isinstance(raw_ranges, Mapping):
        raw_ranges = [raw_ranges]
    if isinstance(raw_ranges, (list, tuple)):
        for item in raw_ranges:
            if isinstance(item, Mapping):
                address_range = AddressRange.from_gdb(item)
                if address_range is not None:
                    ranges.append(address_range)
    if not ranges and ("from" in payload or "to" in payload):
        address_range = AddressRange.from_gdb(payload)
        if address_range is not None:
            ranges.append(address_range)
    return ranges


def _ranges_overlap(left: "AddressRange", right: "AddressRange") -> bool:
    return max(left.start, right.start) < min(left.end, right.end)


def _ranges_cover(ranges: Sequence["AddressRange"], address: int) -> bool:
    return any(address_range.contains(address) for address_range in ranges)


@dataclass(frozen=True)
class AddressRange:
    """A half-open address interval ``[start, end)`` reported by GDB."""

    start: int
    end: int

    @classmethod
    def from_gdb(cls, value: Mapping[str, Any]) -> Optional["AddressRange"]:
        start = _parse_int(value.get("from", value.get("start", value.get("low"))))
        end = _parse_int(value.get("to", value.get("end", value.get("high"))))
        if start is None or end is None:
            return None
        if end < start:
            start, end = end, start
        return cls(start=start, end=end)

    @property
    def from_(self) -> int:
        return self.start

    @property
    def to(self) -> int:
        return self.end

    def contains(self, address: int) -> bool:
        return self.start <= address < self.end

    def overlaps(self, other: "AddressRange") -> bool:
        return _ranges_overlap(self, other)

    def as_dict(self) -> JsonDict:
        return {"from": hex(self.start), "to": hex(self.end)}


@dataclass
class SharedImageRecord:
    """One concrete load instance of a shared image.

    ``record_id`` and ``load_ordinal`` identify this load cycle, not just the
    file.  Reusing the same file name in a later round therefore produces a
    new record with a new identity (or, when identity cannot be verified, a
    record that is explicitly marked unverified).
    """

    record_id: int
    load_ordinal: int
    arrival_index: int
    file_name: Optional[str] = None
    target_name: Optional[str] = None
    host_name: Optional[str] = None
    gdb_id: Optional[str] = None
    thread_group: Optional[str] = None
    ranges: List[AddressRange] = field(default_factory=list)
    unload_ordinal: Optional[int] = None
    unload_arrival_index: Optional[int] = None
    identity: Optional[str] = None
    identity_kind: Optional[str] = None
    identity_verified: bool = False
    symbols_loaded: Optional[bool] = None
    load_source: str = "mi"
    load_ordinal_estimated: bool = False
    gdb_confirmed: bool = False
    raw_load: JsonDict = field(default_factory=dict)
    raw_unload: Optional[JsonDict] = None
    close_reason: Optional[str] = None

    @property
    def is_loaded(self) -> bool:
        return self.unload_ordinal is None

    @property
    def is_unloaded(self) -> bool:
        return self.unload_ordinal is not None

    @property
    def symbol_status(self) -> str:
        if self.symbols_loaded is True:
            return "loaded"
        if self.symbols_loaded is False:
            return "not-loaded"
        return "unknown"

    @property
    def search_clues(self) -> JsonDict:
        return {
            "record_id": self.record_id,
            "id": self.gdb_id,
            "file": self.file_name,
            "target-name": self.target_name,
            "host-name": self.host_name,
            "thread-group": self.thread_group,
            "identity-kind": self.identity_kind,
        }

    def active_at(self, ordinal: int) -> bool:
        if self.load_ordinal > ordinal:
            return False
        if self.unload_ordinal is not None and ordinal >= self.unload_ordinal:
            return False
        return True

    def contains(self, address: int, at_ordinal: Optional[int] = None) -> bool:
        if at_ordinal is not None and not self.active_at(at_ordinal):
            return False
        return _ranges_cover(self.ranges, address)

    def to_dict(self) -> JsonDict:
        return {
            "record_id": self.record_id,
            "file_name": self.file_name,
            "target_name": self.target_name,
            "host_name": self.host_name,
            "gdb_id": self.gdb_id,
            "thread_group": self.thread_group,
            "identity": self.identity,
            "identity_kind": self.identity_kind,
            "identity_verified": self.identity_verified,
            "load_ordinal": self.load_ordinal,
            "unload_ordinal": self.unload_ordinal,
            "load_ordinal_estimated": self.load_ordinal_estimated,
            "load_source": self.load_source,
            "gdb_confirmed": self.gdb_confirmed,
            "symbols_loaded": self.symbols_loaded,
            "symbol_status": self.symbol_status,
            "ranges": [address_range.as_dict() for address_range in self.ranges],
            "close_reason": self.close_reason,
            "search_clues": self.search_clues,
            "raw_load": deepcopy(self.raw_load),
            "raw_unload": deepcopy(self.raw_unload),
        }


@dataclass(frozen=True)
class StopRecord:
    """A target stop, tagged with the semantic ordinal at which it was seen."""

    ordinal: int
    arrival_index: int
    thread_id: Optional[str] = None
    thread_group: Optional[str] = None
    reason: Optional[str] = None
    signal: Optional[str] = None
    address: Optional[int] = None
    frame: JsonDict = field(default_factory=dict)
    raw: JsonDict = field(default_factory=dict)

    @property
    def stop_ordinal(self) -> int:
        return self.ordinal

    @property
    def pc(self) -> Optional[int]:
        return self.address

    def to_dict(self) -> JsonDict:
        return {
            "ordinal": self.ordinal,
            "thread_id": self.thread_id,
            "thread_group": self.thread_group,
            "reason": self.reason,
            "signal": self.signal,
            "address": hex(self.address) if self.address is not None else None,
            "frame": deepcopy(self.frame),
            "raw": deepcopy(self.raw),
        }


@dataclass(frozen=True)
class Observation:
    """A semantic event accepted by the registry."""

    kind: str
    ordinal: int
    arrival_index: int
    image: Optional[SharedImageRecord] = None
    stop: Optional[StopRecord] = None
    response: Optional[JsonDict] = None


@dataclass(frozen=True)
class ImageLookupResult:
    """Result of resolving an address at a stop ordinal."""

    status: str
    address: Optional[int]
    at_ordinal: Optional[int]
    stop: Optional[StopRecord] = None
    image: Optional[SharedImageRecord] = None
    matches: Tuple[SharedImageRecord, ...] = ()
    reason: Optional[str] = None

    @property
    def found(self) -> bool:
        return self.status == "found"

    @property
    def unknown(self) -> bool:
        return self.status == "unknown"

    @property
    def not_found(self) -> bool:
        return self.status == "not_found"

    @property
    def ambiguous(self) -> bool:
        return self.status == "ambiguous"

    @property
    def evicted(self) -> bool:
        return self.status == "evicted"

    def to_dict(self) -> JsonDict:
        return {
            "status": self.status,
            "address": hex(self.address) if self.address is not None else None,
            "at_ordinal": self.at_ordinal,
            "reason": self.reason,
            "stop": self.stop.to_dict() if self.stop is not None else None,
            "image": self.image.to_dict() if self.image is not None else None,
            "matches": [image.to_dict() for image in self.matches],
        }


@dataclass
class LoadListEntry:
    """One library row from GDB's load list."""

    file_name: Optional[str] = None
    target_name: Optional[str] = None
    host_name: Optional[str] = None
    gdb_id: Optional[str] = None
    ranges: List[AddressRange] = field(default_factory=list)
    identity: Optional[str] = None
    identity_kind: Optional[str] = None
    identity_verified: bool = False
    symbols_loaded: Optional[bool] = None
    raw: JsonDict = field(default_factory=dict)

    @property
    def symbol_status(self) -> str:
        if self.symbols_loaded is True:
            return "loaded"
        if self.symbols_loaded is False:
            return "not-loaded"
        return "unknown"

    def to_dict(self) -> JsonDict:
        return {
            "file_name": self.file_name,
            "target_name": self.target_name,
            "host_name": self.host_name,
            "gdb_id": self.gdb_id,
            "identity": self.identity,
            "identity_kind": self.identity_kind,
            "identity_verified": self.identity_verified,
            "symbols_loaded": self.symbols_loaded,
            "symbol_status": self.symbol_status,
            "ranges": [address_range.as_dict() for address_range in self.ranges],
            "raw": deepcopy(self.raw),
        }


@dataclass(frozen=True)
class LoadListComparison:
    """Comparison between MI-derived active images and GDB's load list."""

    matched: Tuple[Tuple[SharedImageRecord, LoadListEntry], ...] = ()
    only_in_registry: Tuple[SharedImageRecord, ...] = ()
    only_in_gdb: Tuple[LoadListEntry, ...] = ()
    range_mismatches: Tuple[Tuple[SharedImageRecord, LoadListEntry], ...] = ()
    identity_mismatches: Tuple[Tuple[SharedImageRecord, LoadListEntry], ...] = ()

    @property
    def is_consistent(self) -> bool:
        return not (
            self.only_in_registry
            or self.only_in_gdb
            or self.range_mismatches
            or self.identity_mismatches
        )

    def to_dict(self) -> JsonDict:
        return {
            "consistent": self.is_consistent,
            "matched": [
                {"registry": record.to_dict(), "gdb": entry.to_dict()}
                for record, entry in self.matched
            ],
            "only_in_registry": [record.to_dict() for record in self.only_in_registry],
            "only_in_gdb": [entry.to_dict() for entry in self.only_in_gdb],
            "range_mismatches": [
                {"registry": record.to_dict(), "gdb": entry.to_dict()}
                for record, entry in self.range_mismatches
            ],
            "identity_mismatches": [
                {"registry": record.to_dict(), "gdb": entry.to_dict()}
                for record, entry in self.identity_mismatches
            ],
        }


@dataclass(frozen=True)
class RegistryStats:
    retained_images: int
    active_images: int
    retained_stops: int
    next_ordinal: int
    evicted_through_ordinal: int
    window_size: Optional[int]

    def to_dict(self) -> JsonDict:
        return {
            "retained_images": self.retained_images,
            "active_images": self.active_images,
            "retained_stops": self.retained_stops,
            "next_ordinal": self.next_ordinal,
            "evicted_through_ordinal": self.evicted_through_ordinal,
            "window_size": self.window_size,
        }


def sha256_file(path: str) -> Optional[str]:
    """Return the SHA-256 of a host file, or ``None`` if it is unreadable."""
    try:
        digest = hashlib.sha256()
        with open(path, "rb") as file_obj:
            for chunk in iter(lambda: file_obj.read(1024 * 1024), b""):
                digest.update(chunk)
        return digest.hexdigest()
    except (OSError, ValueError):
        return None


def _align4(value: int) -> int:
    return (value + 3) & ~3


def _find_gnu_build_id_in_notes(notes: bytes, endian: str) -> Optional[str]:
    offset = 0
    size = len(notes)
    while offset + 12 <= size:
        namesz, descsz, note_type = struct.unpack_from(endian + "III", notes, offset)
        offset += 12
        name_end = offset + namesz
        desc_start = _align4(name_end)
        desc_end = desc_start + descsz
        if desc_end > size:
            return None
        name = notes[offset : min(name_end, size)].rstrip(b"\x00")
        description = notes[desc_start:desc_end]
        if note_type == 3 and name == b"GNU" and description:
            return description.hex()
        offset = _align4(desc_end)
    return None


def read_elf_build_id(path: str) -> Optional[str]:
    """Read the GNU build-id from an ELF file without external dependencies.

    This is used only when the caller asks the registry to derive an identity
    from a host path.  Failures are intentionally silent and produce ``None``:
    the library record must remain usable even when symbols or identity data
    cannot be resolved.
    """
    try:
        with open(path, "rb") as file_obj:
            data = file_obj.read()
    except OSError:
        return None

    if len(data) < 52 or data[:4] != b"\x7fELF":
        return None

    elf_class = data[4]
    elf_data = data[5]
    if elf_data not in (1, 2):
        return None
    endian = "<" if elf_data == 1 else ">"

    try:
        if elf_class == 2:  # ELF64
            section_offset = struct.unpack_from(endian + "Q", data, 40)[0]
            section_entry_size = struct.unpack_from(endian + "H", data, 58)[0]
            section_count = struct.unpack_from(endian + "H", data, 60)[0]
            program_offset = struct.unpack_from(endian + "Q", data, 32)[0]
            program_entry_size = struct.unpack_from(endian + "H", data, 54)[0]
            program_count = struct.unpack_from(endian + "H", data, 56)[0]
            section_format = endian + "IIQQQQIIQQ"
        elif elf_class == 1:  # ELF32
            section_offset = struct.unpack_from(endian + "I", data, 32)[0]
            section_entry_size = struct.unpack_from(endian + "H", data, 46)[0]
            section_count = struct.unpack_from(endian + "H", data, 48)[0]
            program_offset = struct.unpack_from(endian + "I", data, 28)[0]
            program_entry_size = struct.unpack_from(endian + "H", data, 42)[0]
            program_count = struct.unpack_from(endian + "H", data, 44)[0]
            section_format = endian + "IIIIIIIIII"
        else:
            return None
    except struct.error:
        return None

    if section_count and section_entry_size:
        for index in range(section_count):
            offset = section_offset + index * section_entry_size
            try:
                fields = struct.unpack_from(section_format, data, offset)
            except struct.error:
                break
            if elf_class == 2:
                _, section_type, _, _, file_offset, section_size_value = fields[:6]
            else:
                _, section_type, _, _, file_offset, section_size_value = fields[:6]
            if section_type == 7 and section_size_value:  # SHT_NOTE
                build_id = _find_gnu_build_id_in_notes(
                    data[file_offset : file_offset + section_size_value], endian
                )
                if build_id is not None:
                    return build_id

    if program_count and program_entry_size:
        program_format = endian + ("IIQQQQQQ" if elf_class == 2 else "IIIIIIII")
        for index in range(program_count):
            offset = program_offset + index * program_entry_size
            try:
                fields = struct.unpack_from(program_format, data, offset)
            except struct.error:
                break
            program_type = fields[0]
            if elf_class == 2:
                file_offset, file_size_value = fields[2], fields[5]
            else:
                file_offset, file_size_value = fields[1], fields[4]
            if program_type == 4 and file_size_value:  # PT_NOTE
                build_id = _find_gnu_build_id_in_notes(
                    data[file_offset : file_offset + file_size_value], endian
                )
                if build_id is not None:
                    return build_id

    return None


def _looks_like_library_entry(value: Mapping[str, Any]) -> bool:
    keys = {
        "id",
        "target-name",
        "host-name",
        "ranges",
        "from",
        "to",
        "shared-object",
        "file",
    }
    return any(key in value for key in keys)


def _extract_library_entries(value: Any) -> List[Mapping[str, Any]]:
    if isinstance(value, Mapping):
        if _looks_like_library_entry(value):
            return [value]
        payload = value.get("payload")
        if isinstance(payload, Mapping):
            return _extract_library_entries(payload)
        for key in (
            "shared-libraries",
            "shared_libraries",
            "sharedlibraries",
            "shared-library",
            "libraries",
        ):
            child = value.get(key)
            if child is not None:
                return _extract_library_entries(child)
        return []
    if isinstance(value, (list, tuple)):
        entries: List[Mapping[str, Any]] = []
        for item in value:
            if isinstance(item, Mapping):
                entries.extend(_extract_library_entries(item))
        return entries
    return []


def _build_load_list_entry(
    raw: Mapping[str, Any],
    *,
    identity_resolver: Optional[IdentityResolver] = None,
    resolve_host_identity: Optional[str] = None,
) -> LoadListEntry:
    payload = dict(raw)
    gdb_id = _normalise_identity(payload.get("id"))
    target_name = _normalise_identity(payload.get("target-name", payload.get("target_name")))
    host_name = _normalise_identity(payload.get("host-name", payload.get("host_name")))
    file_name = _basename(
        host_name or target_name or gdb_id or payload.get("file") or payload.get("shared-object")
    )
    ranges = _ranges_from_payload(payload)
    symbols_loaded = _parse_bool(payload.get("symbols-loaded", payload.get("symbols_loaded")))
    identity, identity_kind, identity_verified = _identity_from_payload(payload)
    if identity is None:
        identity, identity_kind, identity_verified = _resolve_identity(
            payload,
            host_name=host_name,
            target_name=target_name,
            gdb_id=gdb_id,
            identity_resolver=identity_resolver,
            resolve_host_identity=resolve_host_identity,
        )
    return LoadListEntry(
        file_name=file_name,
        target_name=target_name,
        host_name=host_name,
        gdb_id=gdb_id,
        ranges=ranges,
        identity=identity,
        identity_kind=identity_kind,
        identity_verified=identity_verified,
        symbols_loaded=symbols_loaded,
        raw=_as_dict(payload),
    )


def _resolve_identity(
    payload: Mapping[str, Any],
    *,
    host_name: Optional[str],
    target_name: Optional[str],
    gdb_id: Optional[str],
    identity_resolver: Optional[IdentityResolver],
    resolve_host_identity: Optional[str],
) -> Tuple[Optional[str], Optional[str], bool]:
    if identity_resolver is not None:
        info = {
            "id": gdb_id,
            "target-name": target_name,
            "host-name": host_name,
            "payload": dict(payload),
        }
        try:
            value = _normalise_identity(identity_resolver(info))
        except Exception:  # pragma: no cover - user supplied resolver
            logger.exception("shared-image identity resolver failed")
            value = None
        if value is not None:
            return value, "resolver", True

    if resolve_host_identity and host_name:
        if resolve_host_identity == "sha256":
            value = sha256_file(host_name)
            if value is not None:
                return value, "host-sha256", True
        elif resolve_host_identity in ("build-id", "elf-build-id"):
            value = read_elf_build_id(host_name)
            if value is not None:
                return value, "elf-build-id", True

    return None, None, False


def parse_shared_library_list(
    value: Any,
    *,
    identity_resolver: Optional[IdentityResolver] = None,
    resolve_host_identity: Optional[str] = None,
) -> List[LoadListEntry]:
    """Parse a GDB load list from an MI result, payload, or list of rows."""
    return [
        _build_load_list_entry(
            entry,
            identity_resolver=identity_resolver,
            resolve_host_identity=resolve_host_identity,
        )
        for entry in _extract_library_entries(value)
    ]


_CONSOLE_LIBRARY_ROW: Pattern[str] = re.compile(
    r"^\s*(?P<from>0x[0-9a-fA-F]+)\s+"
    r"(?P<to>0x[0-9a-fA-F]+)\s+"
    r"(?P<symbols>Yes|No)(?:\s*\(\*\))?\s+"
    r"(?P<path>.*?)\s*$"
)


def parse_console_shared_library_list(
    text: str,
    *,
    identity_resolver: Optional[IdentityResolver] = None,
    resolve_host_identity: Optional[str] = None,
) -> List[LoadListEntry]:
    """Parse the output of GDB's CLI ``info sharedlibrary`` command.

    Console parsing is deliberately explicit.  The registry does not consume
    console text automatically, because delayed console output must not alter
    an already confirmed MI load/unload order.
    """
    entries: List[LoadListEntry] = []
    for line in text.splitlines():
        match = _CONSOLE_LIBRARY_ROW.match(line)
        if match is None:
            continue
        raw = {
            "from": match.group("from"),
            "to": match.group("to"),
            "symbols-loaded": "1" if match.group("symbols") == "Yes" else "0",
            "shared-object": match.group("path"),
        }
        entries.append(
            _build_load_list_entry(
                raw,
                identity_resolver=identity_resolver,
                resolve_host_identity=resolve_host_identity,
            )
        )
    return entries


def _stop_from_payload(
    payload: Optional[Mapping[str, Any]],
    *,
    ordinal: int,
    arrival_index: int,
) -> StopRecord:
    data = _as_dict(payload)
    frame = data.get("frame")
    if isinstance(frame, (list, tuple)):
        frame = frame[0] if frame else {}
    frame_dict = _as_dict(frame)
    raw_address = data.get("addr", frame_dict.get("addr"))
    return StopRecord(
        ordinal=ordinal,
        arrival_index=arrival_index,
        thread_id=_normalise_identity(data.get("thread-id", data.get("thread_id"))),
        thread_group=_normalise_identity(
            data.get("thread-group", data.get("thread_group"))
        ),
        reason=_normalise_identity(data.get("reason")),
        signal=_normalise_identity(
            data.get("signal-name", data.get("signal_name"))
        ),
        address=_parse_int(raw_address),
        frame=frame_dict,
        raw=data,
    )


class SharedImageRegistry:
    """An ordered, optionally bounded ledger of shared-image load cycles.

    Args:
        window_size: Maximum number of image records to retain.  Closed
            records are evicted oldest-first.  Open/currently loaded records
            are never silently discarded.  ``None`` keeps unlimited history.
        max_stops: Maximum number of stop records to retain.  Defaults to
            ``window_size`` when a window is supplied.
        identity_resolver: Optional callable receiving a mapping with
            ``id``, ``target-name``, ``host-name`` and ``payload``.  A non-empty
            return value is treated as a verified identity.
        resolve_host_identity: Optional built-in host-side identity derivation.
            Use ``"sha256"`` for file content or ``"build-id"``/
            ``"elf-build-id"`` for the GNU ELF build id.
    """

    def __init__(
        self,
        window_size: Optional[int] = None,
        max_stops: Optional[int] = None,
        *,
        identity_resolver: Optional[IdentityResolver] = None,
        resolve_host_identity: Optional[str] = None,
    ) -> None:
        if window_size is not None and window_size < 1:
            raise ValueError("window_size must be >= 1 or None")
        if max_stops is not None and max_stops < 1:
            raise ValueError("max_stops must be >= 1 or None")
        self._window_size = window_size
        self._max_stops = max_stops if max_stops is not None else window_size
        self._identity_resolver = identity_resolver
        self._resolve_host_identity = resolve_host_identity

        self._lock = threading.RLock()
        self._records: List[SharedImageRecord] = []
        self._open: List[SharedImageRecord] = []
        self._stops: "OrderedDict[int, StopRecord]" = OrderedDict()
        self._next_ordinal = 0
        self._arrival_index = 0
        self._next_record_id = 0
        self._evicted_through = -1
        self._last_load_list_report: Optional[LoadListComparison] = None

    # ------------------------------------------------------------------
    # Public state
    # ------------------------------------------------------------------
    @property
    def window_size(self) -> Optional[int]:
        return self._window_size

    @property
    def records(self) -> List[SharedImageRecord]:
        """All retained image records, in load order."""
        with self._lock:
            return list(self._records)

    @property
    def history(self) -> List[SharedImageRecord]:
        return self.records

    @property
    def active_images(self) -> List[SharedImageRecord]:
        with self._lock:
            return list(self._open)

    @property
    def stops(self) -> List[StopRecord]:
        with self._lock:
            return list(self._stops.values())

    @property
    def latest_stop(self) -> Optional[StopRecord]:
        with self._lock:
            if not self._stops:
                return None
            return self._stops[next(reversed(self._stops))]

    @property
    def last_load_list_report(self) -> Optional[LoadListComparison]:
        with self._lock:
            return self._last_load_list_report

    @property
    def stats(self) -> RegistryStats:
        with self._lock:
            return RegistryStats(
                retained_images=len(self._records),
                active_images=len(self._open),
                retained_stops=len(self._stops),
                next_ordinal=self._next_ordinal,
                evicted_through_ordinal=self._evicted_through,
                window_size=self._window_size,
            )

    def set_window_size(self, window_size: Optional[int]) -> None:
        if window_size is not None and window_size < 1:
            raise ValueError("window_size must be >= 1 or None")
        with self._lock:
            self._window_size = window_size
            self._evict_closed_records()

    def clear(self) -> None:
        with self._lock:
            self._records.clear()
            self._open.clear()
            self._stops.clear()
            self._next_ordinal = 0
            self._arrival_index = 0
            self._next_record_id = 0
            self._evicted_through = -1
            self._last_load_list_report = None

    def get_record(self, record_id: int) -> Optional[SharedImageRecord]:
        with self._lock:
            for record in self._records:
                if record.record_id == record_id:
                    return record
        return None

    # ------------------------------------------------------------------
    # Ingestion
    # ------------------------------------------------------------------
    def observe(
        self, responses: Union[Mapping[str, Any], Iterable[Mapping[str, Any]], str]
    ) -> List[Observation]:
        """Consume parsed GDB/MI response dictionaries.

        A single mapping or an iterable of mappings is accepted.  Raw MI text
        is routed through :meth:`observe_mi`.  Only state-changing records
        return observations and receive an ordinal.
        """
        if isinstance(responses, str):
            return self.observe_mi(responses)
        if isinstance(responses, Mapping):
            items: Iterable[Mapping[str, Any]] = [responses]
        else:
            items = responses

        observations: List[Observation] = []
        with self._lock:
            for response in items:
                if not isinstance(response, Mapping):
                    continue
                self._arrival_index += 1
                observations.extend(
                    self._observe_one(response, self._arrival_index)
                )
        return observations

    def feed(
        self, responses: Union[Mapping[str, Any], Iterable[Mapping[str, Any]], str]
    ) -> List[Observation]:
        return self.observe(responses)

    def observe_mi(self, gdb_mi_text: str) -> List[Observation]:
        """Parse and consume raw MI text containing one or more records."""
        parsed: List[Mapping[str, Any]] = []
        for line in gdb_mi_text.splitlines():
            if not line.strip() or gdbmiparser.response_is_finished(line):
                continue
            parsed.append(gdbmiparser.parse_response(line))
        return self.observe(parsed)

    # ------------------------------------------------------------------
    # Stop and event recording
    # ------------------------------------------------------------------
    def record_stop(
        self,
        address: Optional[Union[int, str]],
        *,
        thread_id: Optional[str] = None,
        thread_group: Optional[str] = None,
        reason: Optional[str] = None,
        frame: Optional[Mapping[str, Any]] = None,
        raw: Optional[Mapping[str, Any]] = None,
        ordinal: Optional[int] = None,
    ) -> StopRecord:
        """Record a stop whose address came from a register read or caller.

        If ``ordinal`` is supplied, the new record replaces the stop at that
        ordinal.  This is the usual way to attach a PC read with
        ``-data-list-register-values`` to an earlier ``*stopped`` notification.
        """
        with self._lock:
            if ordinal is None:
                stop_ordinal = self._next_ordinal
                self._next_ordinal += 1
            else:
                stop_ordinal = ordinal
            stop = StopRecord(
                ordinal=stop_ordinal,
                arrival_index=self._arrival_index,
                thread_id=_normalise_identity(thread_id),
                thread_group=_normalise_identity(thread_group),
                reason=_normalise_identity(reason),
                address=_parse_int(address),
                frame=_as_dict(frame),
                raw=_as_dict(raw),
            )
            self._store_stop(stop)
            return stop

    def attach_stop_address(
        self, stop: StopRecord, address: Union[int, str]
    ) -> StopRecord:
        """Return a copy of ``stop`` with the supplied PC, and store it."""
        updated = replace(stop, address=_parse_int(address))
        with self._lock:
            self._store_stop(updated)
        return updated

    def close_thread_group(
        self, thread_group: Optional[str], *, ordinal: Optional[int] = None
    ) -> List[SharedImageRecord]:
        """Close images belonging to an exited/removed inferior."""
        with self._lock:
            if ordinal is None:
                ordinal = self._next_ordinal
                self._next_ordinal += 1
            closed: List[SharedImageRecord] = []
            for record in list(self._open):
                if thread_group and record.thread_group:
                    if record.thread_group != thread_group:
                        continue
                record.unload_ordinal = ordinal
                record.unload_arrival_index = self._arrival_index
                record.close_reason = "thread-group-exited"
                closed.append(record)
                self._open.remove(record)
            return closed

    # ------------------------------------------------------------------
    # Lookup
    # ------------------------------------------------------------------
    def lookup(
        self,
        address: Optional[Union[int, str]] = None,
        *,
        at: Optional[Union[int, str, StopRecord]] = None,
        file_name: Optional[str] = None,
        include_unverified: bool = True,
    ) -> ImageLookupResult:
        """Resolve an address as of a stop ordinal.

        ``at`` may be an ordinal, a :class:`StopRecord`, or ``"current"``.
        Passing the stop object is preferred: it carries both the PC and the
        exact semantic time used for disambiguation.
        """
        with self._lock:
            stop: Optional[StopRecord] = None
            if isinstance(at, StopRecord):
                stop = at
                ordinal = at.ordinal
                if address is None:
                    address = at.address
            elif isinstance(at, int):
                ordinal = at
            elif isinstance(at, str):
                text = at.strip().lower()
                if text in ("current", "latest", "now"):
                    ordinal = self._next_ordinal
                else:
                    parsed = _parse_int(at)
                    if parsed is None:
                        return self._lookup_failure(
                            "not_found",
                            address,
                            None,
                            stop,
                            "invalid stop ordinal",
                        )
                    ordinal = parsed
            else:
                ordinal = self._next_ordinal

            parsed_address = _parse_int(address)
            if parsed_address is None:
                return self._lookup_by_name_or_failure(
                    file_name,
                    ordinal,
                    stop,
                    include_unverified,
                )

            matches = self._active_matches(parsed_address, ordinal, file_name)
            if not include_unverified:
                matches = [
                    record
                    for record in matches
                    if record.identity_verified and record.identity is not None
                ]
            if not matches:
                return self._lookup_failure(
                    self._no_match_status(ordinal),
                    parsed_address,
                    ordinal,
                    stop,
                    "no image range contains this address at the requested stop",
                )

            verified = [
                record
                for record in matches
                if record.identity_verified and record.identity is not None
            ]
            identities = {record.identity for record in verified}
            matches_tuple = tuple(matches)
            if len(identities) > 1:
                return ImageLookupResult(
                    status="ambiguous",
                    address=parsed_address,
                    at_ordinal=ordinal,
                    stop=stop,
                    image=matches[0],
                    matches=matches_tuple,
                    reason="multiple verified image identities cover this address",
                )
            if verified:
                return ImageLookupResult(
                    status="found",
                    address=parsed_address,
                    at_ordinal=ordinal,
                    stop=stop,
                    image=verified[0],
                    matches=matches_tuple,
                    reason=None,
                )
            return ImageLookupResult(
                status="unknown",
                address=parsed_address,
                at_ordinal=ordinal,
                stop=stop,
                image=matches[0],
                matches=matches_tuple,
                reason=(
                    "matching image has searchable clues but no verifiable "
                    "identity"
                ),
            )

    def lookup_stop(
        self, stop: StopRecord, *, file_name: Optional[str] = None
    ) -> ImageLookupResult:
        return self.lookup(at=stop, file_name=file_name)

    def resolve_stop(
        self, stop: StopRecord, *, file_name: Optional[str] = None
    ) -> ImageLookupResult:
        return self.lookup_stop(stop, file_name=file_name)

    def lookup_by_filename(
        self,
        file_name: str,
        *,
        at: Optional[Union[int, str, StopRecord]] = None,
    ) -> List[SharedImageRecord]:
        """Return every retained load instance matching a file name.

        Both unloaded and currently loaded records are returned by default.
        Pass a stop ordinal/record via ``at`` to restrict the result to images
        that were active at that point.
        """
        target_name = _basename(file_name)
        if target_name is None:
            return []
        with self._lock:
            records = [
                record
                for record in self._records
                if record.file_name == target_name
            ]
            if at is not None:
                if isinstance(at, StopRecord):
                    ordinal = at.ordinal
                elif isinstance(at, int):
                    ordinal = at
                else:
                    parsed = _parse_int(at)
                    ordinal = parsed if parsed is not None else self._next_ordinal
                records = [
                    record for record in records if record.active_at(ordinal)
                ]
            return records

    def find_by_filename(
        self,
        file_name: str,
        *,
        at: Optional[Union[int, str, StopRecord]] = None,
    ) -> List[SharedImageRecord]:
        return self.lookup_by_filename(file_name, at=at)

    # ------------------------------------------------------------------
    # GDB load-list reconciliation
    # ------------------------------------------------------------------
    def reconcile_load_list(
        self,
        value: Any,
        *,
        adopt: bool = False,
        fill_missing_ranges: bool = True,
    ) -> LoadListComparison:
        """Compare active MI records with GDB's current shared-library list.

        ``value`` may be a parsed ``-info-sharedlibrary`` result, its payload,
        a list of row dictionaries, or pre-parsed :class:`LoadListEntry`
        objects.  Entries already present in the registry are matched and,
        when the MI notification omitted ranges, the list can fill them in.
        """
        if isinstance(value, (list, tuple)) and all(
            isinstance(item, LoadListEntry) for item in value
        ):
            entries = list(value)
        else:
            entries = parse_shared_library_list(
                value,
                identity_resolver=self._identity_resolver,
                resolve_host_identity=self._resolve_host_identity,
            )

        with self._lock:
            entry_matches: List[Tuple[SharedImageRecord, LoadListEntry]] = []
            unmatched_records = list(self._open)
            unmatched_entries = list(entries)
            for entry in entries:
                record = self._best_match(entry, unmatched_records)
                if record is None:
                    continue
                unmatched_records.remove(record)
                unmatched_entries.remove(entry)
                entry_matches.append((record, entry))

            range_mismatches: List[Tuple[SharedImageRecord, LoadListEntry]] = []
            identity_mismatches: List[Tuple[SharedImageRecord, LoadListEntry]] = []
            for record, entry in entry_matches:
                if fill_missing_ranges and not record.ranges and entry.ranges:
                    record.ranges = list(entry.ranges)
                elif record.ranges and entry.ranges and not _range_sets_equal(
                    record.ranges, entry.ranges
                ):
                    range_mismatches.append((record, entry))
                if entry.identity_verified and entry.identity:
                    if record.identity_verified and record.identity:
                        if record.identity != entry.identity:
                            identity_mismatches.append((record, entry))
                    else:
                        record.identity = entry.identity
                        record.identity_kind = entry.identity_kind
                        record.identity_verified = True
                if record.symbols_loaded is None and entry.symbols_loaded is not None:
                    record.symbols_loaded = entry.symbols_loaded
                record.gdb_confirmed = True

            adopted_records: List[SharedImageRecord] = []
            if adopt:
                for entry in unmatched_entries:
                    record = self._record_from_entry(entry, estimated=True)
                    adopted_records.append(record)

            report = LoadListComparison(
                matched=tuple(entry_matches),
                only_in_registry=tuple(unmatched_records),
                only_in_gdb=tuple(unmatched_entries),
                range_mismatches=tuple(range_mismatches),
                identity_mismatches=tuple(identity_mismatches),
            )
            self._last_load_list_report = report
            return report

    def reconcile_console_load_list(
        self,
        text: str,
        *,
        adopt: bool = False,
        fill_missing_ranges: bool = True,
    ) -> LoadListComparison:
        entries = parse_console_shared_library_list(
            text,
            identity_resolver=self._identity_resolver,
            resolve_host_identity=self._resolve_host_identity,
        )
        return self.reconcile_load_list(
            entries, adopt=adopt, fill_missing_ranges=fill_missing_ranges
        )

    # ------------------------------------------------------------------
    # Internal ingestion helpers
    # ------------------------------------------------------------------
    def _observe_one(
        self, response: Mapping[str, Any], arrival_index: int
    ) -> List[Observation]:
        response_type = response.get("type")
        message = response.get("message")
        payload = response.get("payload")
        if response_type == "notify":
            if message == "library-loaded":
                image = self._handle_load(payload, arrival_index)
                return [
                    Observation(
                        kind="image-loaded",
                        ordinal=image.load_ordinal,
                        arrival_index=arrival_index,
                        image=image,
                        response=_as_dict(response),
                    )
                ]
            if message == "library-unloaded":
                record, orphan = self._handle_unload(payload, arrival_index)
                return [
                    Observation(
                        kind="image-unloaded" if orphan is False else "image-unload-only",
                        ordinal=self._next_ordinal,
                        arrival_index=arrival_index,
                        image=record,
                        response=_as_dict(response),
                    )
                ]
            if message == "stopped":
                stop = self._handle_stop(payload, arrival_index)
                return [
                    Observation(
                        kind="stop",
                        ordinal=stop.ordinal,
                        arrival_index=arrival_index,
                        stop=stop,
                        response=_as_dict(response),
                    )
                ]
            if message == "running":
                self._next_ordinal += 1
                return [
                    Observation(
                        kind="running",
                        ordinal=self._next_ordinal - 1,
                        arrival_index=arrival_index,
                        response=_as_dict(response),
                    )
                ]
            if message in ("thread-group-exited", "thread-group-removed"):
                data = _as_dict(payload)
                group = _normalise_identity(data.get("id"))
                self._next_ordinal += 1
                self.close_thread_group(group, ordinal=self._next_ordinal - 1)
                return [
                    Observation(
                        kind=str(message),
                        ordinal=self._next_ordinal - 1,
                        arrival_index=arrival_index,
                        response=_as_dict(response),
                    )
                ]
            return []

        if response_type == "result" and message == "done":
            entries = _extract_library_entries(payload)
            if entries:
                self.reconcile_load_list(payload)
                return [
                    Observation(
                        kind="load-list",
                        ordinal=max(self._next_ordinal - 1, 0),
                        arrival_index=arrival_index,
                        response=_as_dict(response),
                    )
                ]
        return []

    def _handle_load(
        self, payload: Optional[Mapping[str, Any]], arrival_index: int
    ) -> SharedImageRecord:
        data = _as_dict(payload)
        self._next_ordinal += 1
        ordinal = self._next_ordinal
        record = self._record_from_payload(data, ordinal, arrival_index)
        self._records.append(record)
        self._open.append(record)
        self._evict_closed_records()
        return record

    def _handle_unload(
        self, payload: Optional[Mapping[str, Any]], arrival_index: int
    ) -> Tuple[SharedImageRecord, bool]:
        data = _as_dict(payload)
        self._next_ordinal += 1
        ordinal = self._next_ordinal
        record = self._find_open_for_unload(data)
        if record is not None:
            record.unload_ordinal = ordinal
            record.unload_arrival_index = arrival_index
            record.raw_unload = data
            record.close_reason = "library-unloaded"
            if record.symbols_loaded is None:
                record.symbols_loaded = _parse_bool(
                    data.get("symbols-loaded", data.get("symbols_loaded"))
                )
            if self._open:
                self._open.remove(record)
            return record, False

        # An unload without a retained/known load still leaves a searchable
        # clue.  It never covers an address or an earlier stop.
        orphan = self._record_from_payload(
            data, ordinal, arrival_index, estimated=True
        )
        orphan.load_source = "mi-unload-only"
        orphan.load_ordinal = ordinal
        orphan.unload_ordinal = ordinal
        orphan.close_reason = "library-unloaded-without-load"
        self._records.append(orphan)
        self._evict_closed_records()
        return orphan, True

    def _handle_stop(
        self, payload: Optional[Mapping[str, Any]], arrival_index: int
    ) -> StopRecord:
        self._next_ordinal += 1
        stop = _stop_from_payload(
            payload, ordinal=self._next_ordinal, arrival_index=arrival_index
        )
        self._store_stop(stop)
        return stop

    def _store_stop(self, stop: StopRecord) -> None:
        self._stops[stop.ordinal] = stop
        self._stops.move_to_end(stop.ordinal)
        if self._max_stops is not None:
            while len(self._stops) > self._max_stops:
                self._stops.popitem(last=False)

    def _record_from_payload(
        self,
        payload: Mapping[str, Any],
        ordinal: int,
        arrival_index: int,
        *,
        estimated: bool = False,
    ) -> SharedImageRecord:
        self._next_record_id += 1
        gdb_id = _normalise_identity(payload.get("id"))
        target_name = _normalise_identity(
            payload.get("target-name", payload.get("target_name"))
        )
        host_name = _normalise_identity(
            payload.get("host-name", payload.get("host_name"))
        )
        file_name = _basename(
            host_name
            or target_name
            or gdb_id
            or payload.get("file")
            or payload.get("shared-object")
        )
        identity, identity_kind, identity_verified = _identity_from_payload(payload)
        if identity is None:
            identity, identity_kind, identity_verified = _resolve_identity(
                payload,
                host_name=host_name,
                target_name=target_name,
                gdb_id=gdb_id,
                identity_resolver=self._identity_resolver,
                resolve_host_identity=self._resolve_host_identity,
            )
        return SharedImageRecord(
            record_id=self._next_record_id,
            load_ordinal=ordinal,
            arrival_index=arrival_index,
            file_name=file_name,
            target_name=target_name,
            host_name=host_name,
            gdb_id=gdb_id,
            thread_group=_normalise_identity(
                payload.get("thread-group", payload.get("thread_group"))
            ),
            ranges=_ranges_from_payload(payload),
            identity=identity,
            identity_kind=identity_kind,
            identity_verified=identity_verified,
            symbols_loaded=_parse_bool(
                payload.get("symbols-loaded", payload.get("symbols_loaded"))
            ),
            load_source="mi" if not estimated else "gdb-load-list",
            load_ordinal_estimated=estimated,
            raw_load=deepcopy(dict(payload)),
        )

    def _record_from_entry(
        self, entry: LoadListEntry, *, estimated: bool
    ) -> SharedImageRecord:
        self._next_record_id += 1
        record = SharedImageRecord(
            record_id=self._next_record_id,
            load_ordinal=self._next_ordinal,
            arrival_index=self._arrival_index,
            file_name=entry.file_name,
            target_name=entry.target_name,
            host_name=entry.host_name,
            gdb_id=entry.gdb_id,
            ranges=list(entry.ranges),
            identity=entry.identity,
            identity_kind=entry.identity_kind,
            identity_verified=entry.identity_verified,
            symbols_loaded=entry.symbols_loaded,
            load_source="gdb-load-list",
            load_ordinal_estimated=estimated,
            gdb_confirmed=True,
            raw_load=deepcopy(entry.raw),
        )
        self._records.append(record)
        self._open.append(record)
        self._evict_closed_records()
        return record

    def _find_open_for_unload(
        self, payload: Mapping[str, Any]
    ) -> Optional[SharedImageRecord]:
        if not self._open:
            return None
        gdb_id = _normalise_identity(payload.get("id"))
        target_name = _normalise_identity(
            payload.get("target-name", payload.get("target_name"))
        )
        host_name = _normalise_identity(
            payload.get("host-name", payload.get("host_name"))
        )
        file_name = _basename(host_name or target_name or gdb_id)
        ranges = _ranges_from_payload(payload)

        candidates = list(self._open)
        if gdb_id:
            matching = [
                record for record in candidates if record.gdb_id == gdb_id
            ]
            if matching:
                candidates = matching
        if target_name:
            matching = [
                record for record in candidates if record.target_name == target_name
            ]
            if matching:
                candidates = matching
        if host_name:
            matching = [
                record for record in candidates if record.host_name == host_name
            ]
            if matching:
                candidates = matching
        if file_name:
            matching = [
                record for record in candidates if record.file_name == file_name
            ]
            if matching:
                candidates = matching
        if ranges:
            matching = [
                record
                for record in candidates
                if record.ranges
                and any(
                    _ranges_overlap(record_range, unload_range)
                    for record_range in record.ranges
                    for unload_range in ranges
                )
            ]
            if matching:
                candidates = matching
        if not candidates:
            return None
        # Without unambiguous ranges/identity, close the oldest open instance
        # first.  This mirrors the order in which re-loads normally happen.
        return min(candidates, key=lambda record: record.load_ordinal)

    def _evict_closed_records(self) -> None:
        if self._window_size is None:
            return
        while len(self._records) > self._window_size:
            victim = next(
                (
                    record
                    for record in self._records
                    if record.unload_ordinal is not None
                ),
                None,
            )
            if victim is None:
                return
            self._records.remove(victim)
            end_ordinal = (
                victim.unload_ordinal
                if victim.unload_ordinal is not None
                else victim.load_ordinal
            )
            self._evicted_through = max(self._evicted_through, end_ordinal)

    def _active_matches(
        self,
        address: int,
        ordinal: int,
        file_name: Optional[str],
    ) -> List[SharedImageRecord]:
        target_name = _basename(file_name) if file_name else None
        matches = [
            record
            for record in self._records
            if record.active_at(ordinal)
            and record.contains(address, ordinal)
            and (target_name is None or record.file_name == target_name)
        ]
        return sorted(matches, key=lambda record: record.load_ordinal, reverse=True)

    def _lookup_by_name_or_failure(
        self,
        file_name: Optional[str],
        ordinal: int,
        stop: Optional[StopRecord],
        include_unverified: bool,
    ) -> ImageLookupResult:
        if not file_name:
            return self._lookup_failure(
                "not_found",
                None,
                ordinal,
                stop,
                "an address or file name is required",
            )
        records = [
            record
            for record in self.lookup_by_filename(file_name, at=ordinal)
            if include_unverified
            or (record.identity_verified and record.identity is not None)
        ]
        if not records:
            return self._lookup_failure(
                self._no_match_status(ordinal),
                None,
                ordinal,
                stop,
                "no matching image was active at the requested stop",
            )
        identities = {
            record.identity
            for record in records
            if record.identity_verified and record.identity is not None
        }
        if len(identities) > 1:
            return ImageLookupResult(
                status="ambiguous",
                address=None,
                at_ordinal=ordinal,
                stop=stop,
                image=records[-1],
                matches=tuple(records),
                reason="multiple distinct identities match this file name",
            )
        if identities:
            return ImageLookupResult(
                status="found",
                address=None,
                at_ordinal=ordinal,
                stop=stop,
                image=records[-1],
                matches=tuple(records),
                reason=None,
            )
        return ImageLookupResult(
            status="unknown",
            address=None,
            at_ordinal=ordinal,
            stop=stop,
            image=records[-1],
            matches=tuple(records),
            reason="matching images have searchable clues but no verifiable identity",
        )

    def _lookup_failure(
        self,
        status: str,
        address: Optional[Union[int, str]],
        ordinal: Optional[int],
        stop: Optional[StopRecord],
        reason: str,
    ) -> ImageLookupResult:
        return ImageLookupResult(
            status=status,
            address=_parse_int(address),
            at_ordinal=ordinal,
            stop=stop,
            reason=reason,
        )

    def _no_match_status(self, ordinal: int) -> str:
        if ordinal <= self._evicted_through:
            return "evicted"
        return "not_found"

    def _best_match(
        self, entry: LoadListEntry, records: Sequence[SharedImageRecord]
    ) -> Optional[SharedImageRecord]:
        best_record: Optional[SharedImageRecord] = None
        best_score = 0
        for record in records:
            score = _match_score(record, entry)
            if score > best_score:
                best_score = score
                best_record = record
        return best_record


def _range_sets_equal(
    left: Sequence[AddressRange], right: Sequence[AddressRange]
) -> bool:
    left_sorted = sorted((item.start, item.end) for item in left)
    right_sorted = sorted((item.start, item.end) for item in right)
    return left_sorted == right_sorted


def _match_score(record: SharedImageRecord, entry: LoadListEntry) -> int:
    if (
        record.identity_verified
        and record.identity
        and entry.identity_verified
        and entry.identity
    ):
        return 100 if record.identity == entry.identity else 0
    if record.gdb_id and entry.gdb_id and record.gdb_id == entry.gdb_id:
        return 80
    if record.host_name and entry.host_name and record.host_name == entry.host_name:
        return 70
    if (
        record.target_name
        and entry.target_name
        and record.target_name == entry.target_name
    ):
        return 60
    if (
        record.file_name
        and entry.file_name
        and record.file_name == entry.file_name
        and record.ranges
        and entry.ranges
        and any(
            _ranges_overlap(record_range, entry_range)
            for record_range in record.ranges
            for entry_range in entry.ranges
        )
    ):
        return 50
    if record.file_name and entry.file_name and record.file_name == entry.file_name:
        return 30
    if record.ranges and entry.ranges and any(
        _ranges_overlap(record_range, entry_range)
        for record_range in record.ranges
        for entry_range in entry.ranges
    ):
        return 20
    return 0
