import os
import shutil
import subprocess
import time
from typing import Any, Dict, List

import pytest

from pygdbmi.constants import USING_WINDOWS
from pygdbmi.gdbcontroller import GdbController
from pygdbmi.rawcapture import RawStreamCapture, compare_raw_captures


MAKE_CMD = "mingw32-make.exe" if USING_WINDOWS else "make"
SAMPLE_DIR = os.path.join(
    os.path.dirname(os.path.realpath(__file__)), "sample_c_app"
)


def _build_diagnostic() -> str:
    make = shutil.which(MAKE_CMD)
    gdb = shutil.which("gdb")
    if make is None or gdb is None:
        pytest.skip("diagnostic requires make and gdb")

    subprocess.check_output([make, "diagnostic", "-C", SAMPLE_DIR, "--quiet"])
    binary = os.path.join(SAMPLE_DIR, "diagnostic.exe")
    if USING_WINDOWS:
        binary = binary.replace("\\", "/")
    return binary


def _output_text(records: List[Dict[str, Any]]) -> str:
    return "".join(
        record["text"] or ""
        for record in records
        if record["channel"] in ("target-output", "debugger-console")
    )


def _read_until_stop(
    controller: GdbController,
    responses: List[Dict[str, Any]],
    timeout_sec: float = 10,
) -> List[Dict[str, Any]]:
    deadline = time.time() + timeout_sec
    while True:
        stops = [
            response
            for response in responses
            if response["type"] == "notify"
            and response.get("message") == "stopped"
        ]
        if stops or time.time() >= deadline:
            return stops
        responses += controller.get_gdb_response(
            timeout_sec=1, raise_error_on_timeout=False
        )


def test_two_worker_markers_stop_and_raw_byte_evidence() -> None:
    binary = _build_diagnostic()
    terminal_gdb = shutil.which("gdb")
    assert terminal_gdb is not None

    controller = GdbController(
        max_raw_records=2000,
        max_raw_bytes=20_000_000,
    )
    try:
        controller.write("-file-exec-and-symbols " + binary, timeout_sec=3)
        controller.write("-break-insert diagnostic_stop", timeout_sec=3)
        responses = controller.write("-exec-run", timeout_sec=10)

        stops = _read_until_stop(controller, responses)
        assert len(stops) == 1
        stop = stops[0]
        assert stop["payload"]["reason"] == "breakpoint-hit"
        assert stop["payload"]["thread-id"]

        records = controller.get_raw_records()
        stop_records = [
            record
            for record in records
            if record["type"] == "notify"
            and (record.get("parsed") or {}).get("message") == "stopped"
        ]
        assert len(stop_records) == 1

        marker_a = next(
            record
            for record in records
            if "worker-A" in (record["text"] or "")
        )
        marker_b = next(
            record
            for record in records
            if "worker-B" in (record["text"] or "")
        )
        assert marker_a["sequence"] < stop_records[0]["sequence"]
        assert marker_b["sequence"] < stop_records[0]["sequence"]

        readable = _output_text(records)
        assert "worker-A" in readable
        assert "worker-B" in readable
        assert "\u8bca\u65ad" in readable
        assert "literal=\\n" in readable
        channels = {record["channel"] for record in records}
        if USING_WINDOWS:
            assert "target-output" in channels
            assert "debugger-console" in channels

        payload_bytes = b"".join(
            record["payload_bytes"] or b"" for record in records
        )
        assert b"worker-A" in payload_bytes
        assert b"worker-B" in payload_bytes
        assert "\u8bca\u65ad".encode("utf-8") in payload_bytes
        assert b"C:\\logs\\device literal=\\n" in payload_bytes
        assert any(
            b"\x80\xff\xfe" in record["wire_bytes"]
            or b"\x80\xff\xfe" in (record["payload_bytes"] or b"")
            for record in records
        )

        status = controller.get_capture_status()
        assert status["streams"]["stdout"]["decode_errors"] >= 2
        assert status["streams"]["stdout"]["complete_records"] > 0

        thread_info = controller.write(
            "-thread-info", timeout_sec=3, include_raw=True
        )
        assert all("raw_record" in response for response in thread_info)
        assert any(
            response["type"] == "result"
            and response.get("message") == "done"
            and response["payload"].get("threads")
            for response in thread_info
        )
    finally:
        controller.exit()

    final_status = controller.get_capture_status()
    assert final_status["interrupted_streams"]
    assert "stdout" in final_status["interrupted_streams"]

    raw_by_stream: Dict[str, bytes] = {}
    for record in controller.get_raw_records():
        raw_by_stream[record["stream"]] = (
            raw_by_stream.get(record["stream"], b"") + record["wire_bytes"]
        )

    whole_replay = RawStreamCapture()
    chunked_replay = RawStreamCapture()
    for stream, stream_state in final_status["streams"].items():
        raw_output = raw_by_stream.get(stream, b"")
        interrupted = stream in final_status["interrupted_streams"]
        reason = stream_state["reason"]
        if raw_output:
            whole_replay.feed(raw_output, stream)
        whole_replay.end_stream(stream, reason=reason, interrupted=interrupted)
        if raw_output:
            for byte in raw_output:
                chunked_replay.feed(bytes([byte]), stream)
        chunked_replay.end_stream(stream, reason=reason, interrupted=interrupted)

    replay_comparison = compare_raw_captures(whole_replay, chunked_replay)
    assert replay_comparison["equal"] is True
    assert replay_comparison["left_interrupted_streams"] == final_status[
        "interrupted_streams"
    ]

    terminal = subprocess.run(
        [
            terminal_gdb,
            "--batch",
            "--nx",
            "-ex",
            "break diagnostic_stop",
            "-ex",
            "run",
            "-ex",
            "info threads",
            binary,
        ],
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        timeout=10,
        check=False,
    )
    terminal_output = terminal.stdout
    assert b"worker-A" in terminal_output
    assert b"worker-B" in terminal_output
    assert "\u8bca\u65ad".encode("utf-8") in terminal_output
    assert b"C:\\logs\\device literal=\\n" in terminal_output
    assert b"hit Breakpoint" in terminal_output
