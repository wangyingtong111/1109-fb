"""Tests for the read-only GDB/MI evidence source."""

import pytest

from pygdbmi.viewforensics.gdb_source import GdbEvidenceSource
from pygdbmi.viewforensics.sources import MemoryReadError


class FakeController:
    """Records commands and returns canned MI records."""

    def __init__(self, responses):
        self._responses = responses
        self.commands = []

    def write(self, command):
        self.commands.append(command)
        return self._responses[command]


def test_gdb_source_reads_maps_from_console_stream():
    controller = FakeController(
        {
            "info proc mappings": [
                {
                    "type": "console",
                    "payload": "0x1000 0x2000 0x1000 0x0 rw-p /run/app\n",
                },
                {"type": "result", "message": "done", "payload": {}},
            ]
        }
    )
    source = GdbEvidenceSource(controller)
    text = source.read_maps()
    assert "0x1000" in text
    assert controller.commands == ["info proc mappings"]


def test_gdb_source_reads_memory_bytes():
    contents = bytes([0xDE, 0xAD, 0xBE, 0xEF]).hex()
    controller = FakeController(
        {
            "-data-read-memory-bytes 0x1000 4": [
                {
                    "type": "result",
                    "message": "done",
                    "payload": {
                        "memory": [
                            {"begin": "0x1000", "offset": "0x0", "contents": contents}
                        ]
                    },
                }
            ]
        }
    )
    source = GdbEvidenceSource(controller)
    assert source.read_memory(0x1000, 4) == b"\xde\xad\xbe\xef"


def test_gdb_source_rejects_short_and_failed_reads():
    controller = FakeController(
        {
            "-data-read-memory-bytes 0x2000 8": [
                {"type": "result", "message": "error", "payload": {"msg": "denied"}}
            ],
            "-data-read-memory-bytes 0x3000 8": [
                {
                    "type": "result",
                    "message": "done",
                    "payload": {
                        "memory": [
                            {"begin": "0x3000", "contents": "abcd"}
                        ]
                    },
                }
            ],
        }
    )
    source = GdbEvidenceSource(controller)
    with pytest.raises(MemoryReadError):
        source.read_memory(0x2000, 8)
    with pytest.raises(MemoryReadError):
        source.read_memory(0x3000, 8)


def test_gdb_source_never_issues_mutating_commands():
    controller = FakeController(
        {
            "info proc mappings": [
                {"type": "console", "payload": "0x1 0x2 0x1 0x0 rw-p\n"}
            ]
        }
    )
    GdbEvidenceSource(controller).read_maps()
    for command in controller.commands:
        assert not command.startswith("-data-write-memory")
        assert command not in {"continue", "run", "kill"}
