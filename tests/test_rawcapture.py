import io
from typing import Any, Dict, List

import pytest

from pygdbmi import IoManager as io_manager_module
from pygdbmi.IoManager import IoManager
from pygdbmi.gdbescapes import unescape_to_bytes
from pygdbmi.rawcapture import RawStreamCapture, compare_raw_captures


CHINESE_OCTAL = b"\\344\\270\\255\\346\\226\\207"


def _feed_one_byte_at_a_time(
    raw_output: bytes, capture: RawStreamCapture, stream: str = "stdout"
) -> None:
    for byte in raw_output:
        capture.feed(bytes([byte]), stream)


def _record_bytes(records: List[Dict[str, Any]]) -> List[bytes]:
    return [record["wire_bytes"] for record in records]


def test_unescape_to_bytes_preserves_target_bytes() -> None:
    escaped = (
        CHINESE_OCTAL
        + b" C:\\\\logs\\\\dev literal=\\\\n actual=\\n"
    )
    payload = unescape_to_bytes(escaped.decode("ascii"))

    assert payload == (
        b"\xe4\xb8\xad\xe6\x96\x87"
        b" C:\\logs\\dev literal=\\n actual=\n"
    )


def test_debugger_payload_bytes_and_readable_text_are_both_available() -> None:
    wire = (
        b'~"device: '
        + CHINESE_OCTAL
        + b' C:\\\\logs\\\\dev literal=\\\\n actual=\\n"\n'
    )
    capture = RawStreamCapture()
    records = capture.feed(wire, "stdout")

    assert len(records) == 1
    record = records[0]
    assert record["status"] == "complete"
    assert record["channel"] == "debugger-console"
    assert record["type"] == "console"
    assert record["wire_bytes"] == wire
    assert record["payload_bytes"] == (
        b"device: \xe4\xb8\xad\xe6\x96\x87"
        b" C:\\logs\\dev literal=\\n actual=\n"
    )
    assert record["text"] == (
        "device: \u4e2d\u6587 C:\\logs\\dev literal=\\n actual=\n"
    )


def test_legal_replacement_character_is_not_a_decode_error() -> None:
    capture = RawStreamCapture()

    plain = capture.feed(b"\xef\xbf\xbd\n", "stdout")[0]
    assert plain["status"] == "complete"
    assert plain["channel"] == "target-output"
    assert plain["text"] == "\ufffd"
    assert plain["payload_bytes"] == b"\xef\xbf\xbd"
    assert plain["error"] is None

    debugger = capture.feed(b'~"\\357\\277\\275"\n', "stdout")[0]
    assert debugger["status"] == "complete"
    assert debugger["channel"] == "debugger-console"
    assert debugger["payload_bytes"] == b"\xef\xbf\xbd"
    assert debugger["text"] == "\ufffd"
    assert debugger["error"] is None


def test_complete_decode_failure_is_distinct_from_truncated_tail() -> None:
    complete_capture = RawStreamCapture()
    complete = complete_capture.feed(b'~"bad \\377"\n', "stdout")[0]

    truncated_capture = RawStreamCapture()
    truncated_capture.feed(b'~"bad \\377"', "stdout")
    tail = truncated_capture.end_stream(
        "stdout", reason="target-ended", interrupted=True
    )[0]

    assert complete["terminated"] is True
    assert complete["status"] == "decode_error"
    assert complete["payload_bytes"] == b"bad \xff"
    assert complete["error"]["stage"] == "payload"

    assert tail["terminated"] is False
    assert tail["status"] == "truncated"
    assert tail["wire_bytes"] == b'~"bad \\377"'
    assert tail["error"] == {
        "stage": "framing",
        "kind": "incomplete-record",
        "reason": "target-ended",
    }
    assert truncated_capture.get_status()["streams"]["stdout"][
        "truncated_records"
    ] == 1
    assert truncated_capture.get_status()["streams"]["stdout"][
        "decode_errors"
    ] == 0


def test_a_decode_failure_does_not_block_the_next_query(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(io_manager_module, "_make_non_blocking", lambda _: None)

    class FakeBinary(io.BytesIO):
        def fileno(self) -> int:
            return 1

    manager = IoManager(FakeBinary(), FakeBinary(), None)
    responses = manager._get_responses_list(
        b"\xff\n^done\n", "stdout"
    )

    records = manager.get_raw_records()
    assert len(records) == 2
    assert records[0]["status"] == "decode_error"
    assert records[1]["status"] == "complete"
    assert responses == [
        {
            "type": "result",
            "message": "done",
            "payload": None,
            "token": None,
            "stream": "stdout",
        }
    ]


def test_iomanager_chunked_playback_matches_whole_read(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(io_manager_module, "_make_non_blocking", lambda _: None)

    class FakeBinary(io.BytesIO):
        def fileno(self) -> int:
            return 1

    raw_output = (
        b'~"debug: '
        + CHINESE_OCTAL
        + b' "\n'
        + b"target: "
        + "\u8bca\u65ad".encode()
        + b"\n"
        + b'^done,index={}\n'
    )
    whole_manager = IoManager(FakeBinary(), FakeBinary(), None)
    chunked_manager = IoManager(FakeBinary(), FakeBinary(), None)

    whole_responses = whole_manager._get_responses_list(raw_output, "stdout")
    chunked_responses = []
    for byte in raw_output:
        chunked_responses += chunked_manager._get_responses_list(
            bytes([byte]), "stdout"
        )

    assert chunked_responses == whole_responses
    comparison = compare_raw_captures(
        chunked_manager.raw_capture, whole_manager.raw_capture
    )
    assert comparison["equal"] is True
    assert comparison["left_records"] == comparison["right_records"] == 3


def test_optional_raw_fields_do_not_change_default_response_shape(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(io_manager_module, "_make_non_blocking", lambda _: None)

    class FakeBinary(io.BytesIO):
        def fileno(self) -> int:
            return 1

    wire = b'~"device: \\344\\270\\255"\n'
    plain_manager = IoManager(FakeBinary(), FakeBinary(), None)
    raw_manager = IoManager(FakeBinary(), FakeBinary(), None)
    plain_response = plain_manager._get_responses_list(wire, "stdout")[0]
    raw_response = raw_manager._get_responses_list(
        wire, "stdout", include_raw=True
    )[0]

    assert set(plain_response.keys()) == {
        "type",
        "message",
        "payload",
        "stream",
    }
    assert raw_response["type"] == plain_response["type"]
    assert raw_response["payload"] == plain_response["payload"]
    assert raw_response["raw"] == wire
    assert raw_response["payload_bytes"] == "device: \u4e2d".encode()
    assert raw_response["raw_record"]["wire_bytes"] == wire


def test_one_byte_replay_matches_whole_read_and_reports_interruption() -> None:
    raw_output = (
        b"=thread-created,id=\"1\"\n"
        + b"worker-A: "
        + "\u4e2d\u6587".encode()
        + b"\n"
        + b'~"bad octet \\377, valid octet \\344\\270\\255"\n'
        + b"literal-backslash: C:\\logs\\dev\\n\n"
        + b"\xff\xfe\n"
        + b'*stopped,reason="breakpoint-hit",thread-id="1"\n'
        + b'~"tail without newline'
    )

    whole_capture = RawStreamCapture()
    whole_capture.feed(raw_output, "stdout")
    whole_capture.end_stream(
        "stdout", reason="target-ended", interrupted=True
    )
    whole_capture.end_stream("stderr", reason="eof", interrupted=False)

    chunked_capture = RawStreamCapture()
    _feed_one_byte_at_a_time(raw_output, chunked_capture, "stdout")
    chunked_capture.end_stream(
        "stdout", reason="target-ended", interrupted=True
    )
    chunked_capture.end_stream("stderr", reason="eof", interrupted=False)

    comparison = compare_raw_captures(chunked_capture, whole_capture)
    assert comparison["records_equal"] is True
    assert comparison["status_equal"] is True
    assert comparison["equal"] is True
    assert comparison["left_records"] == comparison["right_records"] == 7
    assert comparison["left_interrupted_streams"] == ["stdout"]
    assert comparison["right_interrupted_streams"] == ["stdout"]

    status = chunked_capture.get_status()
    assert status["interrupted_streams"] == ["stdout"]
    assert status["ended_streams"] == ["stderr"]
    assert status["streams"]["stdout"]["reason"] == "target-ended"

    records = chunked_capture.get_records()
    assert records[1]["text"].startswith("worker-A: \u4e2d\u6587")
    assert records[1]["payload_bytes"].startswith(
        b"worker-A: \xe4\xb8\xad\xe6\x96\x87"
    )
    assert records[2]["status"] == "decode_error"
    assert records[2]["error"]["stage"] == "payload"
    assert records[3]["payload_bytes"] == b"literal-backslash: C:\\logs\\dev\\n"
    assert records[3]["text"] == "literal-backslash: C:\\logs\\dev\\n"
    assert records[4]["status"] == "decode_error"
    assert records[4]["error"]["stage"] == "wire"
    assert records[6]["status"] == "truncated"
    assert records[6]["error"]["kind"] == "incomplete-record"


def test_pending_limit_keeps_earlier_confirmed_records_queryable() -> None:
    capture = RawStreamCapture(
        max_pending_bytes=16,
        max_raw_records=None,
        max_raw_bytes=None,
    )
    first = capture.feed(b"^done\n", "stdout")[0]
    capture.feed(b"A" * 32, "stdout")
    pending = capture.get_records(include_pending=True)[-1]
    assert pending["status"] == "pending_overflow"
    assert pending["wire_bytes"] == b"A" * 16
    assert pending["error"]["discarded_bytes"] == 16
    assert capture.get_records() == [first]

    capture.feed(b"discarded-tail\n^done\n", "stdout")

    records = capture.get_records()
    assert first in records
    assert [record["sequence"] for record in records] == [1, 2, 3]
    assert records[1]["status"] == "pending_overflow"
    assert records[1]["wire_bytes"] == b"A" * 16
    assert records[1]["terminated"] is True
    assert records[1]["error"]["discarded_bytes"] == 31
    assert records[-1]["parsed"]["message"] == "done"
    assert capture.get_records(after_sequence=1) == records[1:]
    status = capture.get_status()
    assert status["streams"]["stdout"]["pending_overflow_records"] == 1
    assert status["streams"]["stdout"]["discarded_bytes"] == 16 + 15


def test_raw_evidence_history_limit_is_explicit() -> None:
    capture = RawStreamCapture(
        max_pending_bytes=None,
        max_raw_records=2,
        max_raw_bytes=None,
    )
    for index in range(3):
        capture.feed("^done,index={}\n".format(index).encode(), "stdout")

    records = capture.get_records()
    assert _record_bytes(records) == [
        b"^done,index=1\n",
        b"^done,index=2\n",
    ]
    status = capture.get_status()
    assert status["retained"]["records"] == 2
    assert status["retained"]["dropped_records"] == 1
    assert status["retained"]["oldest_sequence"] == 2


def test_oversized_line_replay_is_chunk_independent() -> None:
    raw_output = b"B" * 40 + b"\n^done\n"
    whole = RawStreamCapture(
        max_pending_bytes=8, max_raw_records=None, max_raw_bytes=None
    )
    chunked = RawStreamCapture(
        max_pending_bytes=8, max_raw_records=None, max_raw_bytes=None
    )

    whole.feed(raw_output, "stdout")
    _feed_one_byte_at_a_time(raw_output, chunked)

    comparison = compare_raw_captures(whole, chunked)
    assert comparison["equal"] is True
    records = whole.get_records()
    assert records[0]["status"] == "pending_overflow"
    assert records[0]["wire_bytes"] == b"B" * 8
    assert records[0]["terminated"] is True
    assert records[0]["error"]["discarded_bytes"] == 33
    assert records[1]["parsed"]["message"] == "done"


def test_oversized_tail_at_stream_end_keeps_limit_evidence() -> None:
    raw_output = b"C" * 20
    whole = RawStreamCapture(
        max_pending_bytes=8, max_raw_records=None, max_raw_bytes=None
    )
    chunked = RawStreamCapture(
        max_pending_bytes=8, max_raw_records=None, max_raw_bytes=None
    )
    whole.feed(raw_output, "stdout")
    _feed_one_byte_at_a_time(raw_output, chunked)
    whole.end_stream("stdout", reason="target-ended", interrupted=True)
    chunked.end_stream("stdout", reason="target-ended", interrupted=True)

    comparison = compare_raw_captures(whole, chunked)
    assert comparison["equal"] is True
    record = whole.get_records()[0]
    assert record["status"] == "pending_overflow"
    assert record["terminated"] is False
    assert record["wire_bytes"] == b"C" * 8
    assert record["error"] == {
        "kind": "limit",
        "reason": "pending-limit",
        "discarded_bytes": 12,
        "stream_reason": "target-ended",
    }


def test_stream_end_reports_which_stream_was_interrupted() -> None:
    capture = RawStreamCapture()
    capture.feed(b"^done\n", "stdout")
    capture.feed(b"^done\n", "stderr")
    capture.end_stream("stdout", reason="target-ended", interrupted=True)
    capture.end_stream("stderr", reason="eof", interrupted=False)

    status = capture.get_status()
    assert status["interrupted_streams"] == ["stdout"]
    assert status["ended_streams"] == ["stderr"]
    assert status["streams"]["stdout"]["reason"] == "target-ended"
    assert status["streams"]["stderr"]["reason"] == "eof"
