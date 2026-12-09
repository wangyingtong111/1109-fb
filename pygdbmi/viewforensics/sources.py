"""Read-only evidence sources used to capture native forensics.

Every source exposes exactly two read-only operations: fetch the mapping
table text and read a bounded memory chunk.  No source in this module can
write to, stop, or resume a target on its own.
"""

from __future__ import annotations

import abc
import os
import time
from typing import Dict, Optional


class MemoryReadError(OSError):
    """Raised when a bounded native read cannot be satisfied."""


class EvidenceSource(abc.ABC):
    """Abstract read-only evidence source."""

    source_kind: str = "abstract"

    @abc.abstractmethod
    def read_maps(self) -> str:
        """Return the raw native mapping table text."""

    @abc.abstractmethod
    def read_memory(self, address: int, size: int) -> bytes:
        """Read at most ``size`` bytes starting at ``address``.

        Implementations raise :class:`MemoryReadError` for inaccessible
        ranges instead of returning partial data silently.
        """


class InMemorySource(EvidenceSource):
    """Deterministic source backed by an explicit memory dict.

    Keys are either bare start addresses or ``(address, size)`` tuples; the
    tuple form mirrors a bounded native read and is preferred by the tests.
    It makes replay semantics testable on every operating system, including
    hosts without ``/proc`` or GDB.
    """

    source_kind = "in-memory"

    def __init__(self, maps_text: str, memory: Optional[Dict[int, bytes]] = None):
        self._maps_text = maps_text
        self._memory: Dict[int, bytes] = dict(memory or {})
        self.read_count = 0

    def read_maps(self) -> str:
        return self._maps_text

    def read_memory(self, address: int, size: int) -> bytes:
        self.read_count += 1
        data = self._memory.get((address, size))
        if data is None:
            data = self._memory.get(address)
        if data is None or len(data) < size:
            raise MemoryReadError(
                "no stored chunk at %s of size %d" % (hex(address), size)
            )
        return data[:size]


class ProcfsSource(EvidenceSource):
    """Read-only Linux ``/proc/<pid>`` evidence source.

    ``root`` defaults to the real procfs but can be pointed at a fixture
    directory, which keeps the code testable without a live process.
    """

    source_kind = "procfs"

    def __init__(self, pid: int, root: str = "/proc") -> None:
        self.pid = pid
        self.root = root
        self._mem_handle = None

    @property
    def maps_path(self) -> str:
        return os.path.join(self.root, str(self.pid), "maps")

    @property
    def mem_path(self) -> str:
        return os.path.join(self.root, str(self.pid), "mem")

    def read_maps(self) -> str:
        with open(self.maps_path, "r", encoding="utf-8", errors="replace") as handle:
            return handle.read()

    def _open_mem(self):
        if self._mem_handle is None:
            self._mem_handle = open(self.mem_path, "rb", buffering=0)
        return self._mem_handle

    def read_memory(self, address: int, size: int) -> bytes:
        handle = self._open_mem()
        try:
            handle.seek(address)
            data = handle.read(size)
        except OSError as exc:
            raise MemoryReadError(str(exc)) from exc
        if len(data) != size:
            raise MemoryReadError(
                "short read at %s: wanted %d bytes, got %d"
                % (hex(address), size, len(data))
            )
        return data

    def close(self) -> None:
        if self._mem_handle is not None:
            self._mem_handle.close()
            self._mem_handle = None


def timed_read(source: EvidenceSource, address: int, size: int):
    """Perform a bounded read, returning ``(data, elapsed_microseconds)``."""

    started = time.perf_counter()
    data = source.read_memory(address, size)
    elapsed_us = int((time.perf_counter() - started) * 1_000_000)
    return data, elapsed_us
