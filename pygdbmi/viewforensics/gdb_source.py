"""Read-only evidence source backed by a live GDB/MI session.

The source assumes the caller has already attached to or launched the
debuggee and stopped it.  It issues only inspecting MI commands
(``-data-read-memory-bytes`` and the CLI command ``info proc mappings``); it
never writes memory and never changes the target's run state on its own.
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional

from pygdbmi.gdbcontroller import GdbController
from pygdbmi.viewforensics.sources import EvidenceSource, MemoryReadError


class GdbEvidenceSource(EvidenceSource):
    """Obtain native evidence through :class:`GdbController`."""

    source_kind = "gdb-mi"

    def __init__(self, controller: GdbController) -> None:
        self.controller = controller

    def _records(self, command: str) -> List[Dict[str, Any]]:
        return self.controller.write(command)

    def read_maps(self) -> str:
        records = self._records("info proc mappings")
        console_parts = []
        for record in records:
            if record.get("type") == "console":
                payload = record.get("payload")
                if isinstance(payload, str):
                    console_parts.append(payload)
        text = "".join(console_parts)
        if not text.strip():
            raise MemoryReadError("GDB returned no mappings text")
        return text

    def read_memory(self, address: int, size: int) -> bytes:
        command = "-data-read-memory-bytes %s %d" % (hex(address), size)
        records = self._records(command)
        result: Optional[Dict[str, Any]] = None
        for record in records:
            if record.get("type") == "result" and record.get("message") == "done":
                result = record.get("payload")
                break
        if result is None:
            raise MemoryReadError(
                "GDB could not read %d bytes at %s" % (size, hex(address))
            )

        memory = result.get("memory")
        if not memory:
            raise MemoryReadError("GDB response contained no memory payload")
        row = memory[0]
        begin = int(str(row.get("begin", address)), 16)
        if begin != address:
            raise MemoryReadError(
                "GDB read began at %s, expected %s" % (hex(begin), hex(address))
            )
        try:
            data = bytes.fromhex(str(row["contents"]))
        except (KeyError, ValueError) as exc:
            raise MemoryReadError("invalid GDB memory contents") from exc
        if len(data) != size:
            raise MemoryReadError(
                "short GDB read at %s: wanted %d, got %d"
                % (hex(address), size, len(data))
            )
        return data
