"""Bounded, byte-preserving capture of GDB's stdout and stderr streams.

GDB's MI records are line framed, but the text inside textual MI records is
escaped.  Decoding a whole line before inspecting it loses two different kinds
of information:

* the exact bytes a target wrote, before GDB's escaping; and
* whether a failure came from malformed framing, invalid wire bytes, invalid
  escaped payload bytes, or a parser error.

This module keeps both the wire bytes and the reconstructed payload bytes.  It
does not replace the existing text parser; :class:`pygdbmi.IoManager.IoManager`
uses it alongside the parser.
"""

import copy
from collections import deque
from typing import Any, Deque, Dict, Iterable, List, Optional, Sequence, Tuple

from pygdbmi import gdbmiparser
from pygdbmi.gdbescapes import unescape_to_bytes


__all__ = [
    "DEFAULT_MAX_PENDING_BYTES",
    "DEFAULT_MAX_RAW_BYTES",
    "DEFAULT_MAX_RAW_RECORDS",
    "RawStreamCapture",
    "compare_raw_captures",
]


DEFAULT_MAX_PENDING_BYTES = 1024 * 1024
DEFAULT_MAX_RAW_RECORDS = 4096
DEFAULT_MAX_RAW_BYTES = 8 * 1024 * 1024


_RECORD_STATUS_COMPLETE = "complete"
_RECORD_STATUS_DECODE_ERROR = "decode_error"
_RECORD_STATUS_PARSE_ERROR = "parse_error"
_RECORD_STATUS_PENDING_OVERFLOW = "pending_overflow"
_RECORD_STATUS_TRUNCATED = "truncated"

_STREAM_STATE_OPEN = "open"
_STREAM_STATE_ENDED = "ended"
_STREAM_STATE_INTERRUPTED = "interrupted"

_TEXTUAL_MI_PREFIXES = {
    "console": "~",
    "log": "&",
    "target": "@",
}


def _decode_with_error(
    raw: bytes, encoding: str
) -> Tuple[Optional[str], Optional[Dict[str, Any]]]:
    """Decode bytes strictly and return structured failure information."""

    try:
        return raw.decode(encoding), None
    except UnicodeDecodeError as exc:
        return (
            raw.decode(encoding, errors="replace"),
            {
                "kind": "unicode-decode",
                "encoding": encoding,
                "start": exc.start,
                "end": exc.end,
                "reason": exc.reason,
            },
        )


def _channel_for_type(record_type: Optional[str]) -> str:
    if record_type == "output":
        return "target-output"
    if record_type == "target":
        return "target-mi"
    if record_type == "console":
        return "debugger-console"
    if record_type == "log":
        return "debugger-log"
    if record_type == "notify":
        return "debugger-notify"
    if record_type == "result":
        return "debugger-result"
    if record_type == "finished":
        return "debugger-prompt"
    return "unknown"


def _extract_escaped_mi_payload(text: str, record_type: str) -> str:
    prefix = _TEXTUAL_MI_PREFIXES[record_type]
    if not text.startswith(prefix + '"') or not text.endswith('"'):
        raise ValueError(f"Malformed textual MI record: {text!r}")
    return text[len(prefix) + 1 : -1]


def _record_size(record: Dict[str, Any]) -> int:
    wire_bytes = record.get("wire_bytes")
    payload_bytes = record.get("payload_bytes")
    return len(wire_bytes or b"") + len(payload_bytes or b"")


class RawStreamCapture:
    """Capture raw GDB stream bytes with bounded pending and retained evidence.

    A capture can be fed arbitrary byte chunks.  Records are completed only at
    newline boundaries, so feeding one byte at a time and feeding the same bytes
    in one call produces the same records and status.

    Raw evidence is retained in a deque.  ``max_raw_records`` and
    ``max_raw_bytes`` bound that deque; ``max_pending_bytes`` bounds each
    unfinished line.  Reaching a limit creates an explicit status record or
    status counter instead of silently merging or discarding data.
    """

    def __init__(
        self,
        streams: Iterable[str] = ("stdout", "stderr"),
        max_pending_bytes: Optional[int] = DEFAULT_MAX_PENDING_BYTES,
        max_raw_records: Optional[int] = DEFAULT_MAX_RAW_RECORDS,
        max_raw_bytes: Optional[int] = DEFAULT_MAX_RAW_BYTES,
        encoding: str = "utf-8",
    ) -> None:
        if max_pending_bytes is not None and max_pending_bytes < 0:
            raise ValueError("max_pending_bytes must be >= 0 or None")
        if max_raw_records is not None and max_raw_records < 0:
            raise ValueError("max_raw_records must be >= 0 or None")
        if max_raw_bytes is not None and max_raw_bytes < 0:
            raise ValueError("max_raw_bytes must be >= 0 or None")

        self.encoding = encoding
        self.max_pending_bytes = max_pending_bytes
        self.max_raw_records = max_raw_records
        self.max_raw_bytes = max_raw_bytes

        self._streams: Dict[str, Dict[str, Any]] = {}
        self._pending: Dict[str, bytearray] = {}
        self._dropping: Dict[str, bool] = {}
        self._overflow_discarded: Dict[str, int] = {}
        self._records: Deque[Dict[str, Any]] = deque()
        self._retained_raw_bytes = 0
        self._next_sequence = 1
        self._dropped_evidence_records = 0
        self._dropped_evidence_bytes = 0

        for stream in streams:
            self._ensure_stream(stream)

    def _ensure_stream(self, stream: str) -> None:
        if stream in self._streams:
            return
        self._streams[stream] = {
            "state": _STREAM_STATE_OPEN,
            "reason": None,
            "complete_records": 0,
            "decode_errors": 0,
            "parse_errors": 0,
            "truncated_records": 0,
            "pending_overflow_records": 0,
            "discarded_bytes": 0,
            "last_sequence": None,
        }
        self._pending[stream] = bytearray()
        self._dropping[stream] = False
        self._overflow_discarded[stream] = 0

    def feed(self, raw_output: bytes, stream: str) -> List[Dict[str, Any]]:
        """Feed bytes from one OS stream and return newly completed records."""

        if not raw_output:
            return []

        self._ensure_stream(stream)
        if self._streams[stream]["state"] != _STREAM_STATE_OPEN:
            raise ValueError(
                "cannot feed stream {!r}: it is already {}".format(
                    stream, self._streams[stream]["state"]
                )
            )

        emitted: List[Dict[str, Any]] = []
        position = 0
        data_length = len(raw_output)

        while position < data_length:
            if self._dropping[stream]:
                newline = raw_output.find(b"\n", position)
                if newline == -1:
                    self._discard_overflow_bytes(
                        stream, data_length - position
                    )
                    break
                self._discard_overflow_bytes(stream, newline - position + 1)
                emitted.append(
                    self._finish_overflow(
                        stream, terminated=True, end_reason=None
                    )
                )
                position = newline + 1
                continue

            newline = raw_output.find(b"\n", position)
            if newline == -1:
                chunk = raw_output[position:]
                if self.max_pending_bytes is None:
                    self._pending[stream].extend(chunk)
                    break

                room = max(
                    0, self.max_pending_bytes - len(self._pending[stream])
                )
                if len(chunk) <= room:
                    self._pending[stream].extend(chunk)
                    break

                if room:
                    self._pending[stream].extend(chunk[:room])
                self._discard_overflow_bytes(stream, len(chunk) - room)
                self._dropping[stream] = True
                break

            segment = raw_output[position : newline + 1]
            pending_length = len(self._pending[stream])
            if self._fits_pending_limit(pending_length + len(segment)):
                self._pending[stream].extend(segment)
                wire = bytes(self._pending[stream])
                self._pending[stream].clear()
                record = self._build_record(
                    stream=stream,
                    wire_bytes=wire,
                    terminated=True,
                )
                emitted.append(record)
                self._retain(record)
            else:
                prefix = bytes(self._pending[stream])
                remaining_prefix_room = max(
                    0, self.max_pending_bytes - len(prefix)
                )
                wire = prefix + segment[:remaining_prefix_room]
                dropped = pending_length + len(segment) - len(wire)
                self._pending[stream].clear()
                record = self._build_status_record(
                    stream=stream,
                    status=_RECORD_STATUS_PENDING_OVERFLOW,
                    wire_bytes=wire,
                    terminated=True,
                    reason="pending-limit",
                    discarded_bytes=dropped,
                )
                emitted.append(record)
                self._retain(record)
                self._streams[stream]["discarded_bytes"] += dropped
            position = newline + 1

        return emitted

    def _fits_pending_limit(self, length: int) -> bool:
        return self.max_pending_bytes is None or length <= self.max_pending_bytes

    def _discard_overflow_bytes(self, stream: str, count: int) -> None:
        if count <= 0:
            return
        self._overflow_discarded[stream] += count
        self._streams[stream]["discarded_bytes"] += count

    def _finish_overflow(
        self,
        stream: str,
        terminated: bool,
        end_reason: Optional[str],
    ) -> Dict[str, Any]:
        wire = bytes(self._pending[stream])
        self._pending[stream].clear()
        dropped = self._overflow_discarded[stream]
        self._overflow_discarded[stream] = 0
        self._dropping[stream] = False
        record = self._build_status_record(
            stream=stream,
            status=_RECORD_STATUS_PENDING_OVERFLOW,
            wire_bytes=wire,
            terminated=terminated,
            reason="pending-limit",
            discarded_bytes=dropped,
        )
        if end_reason is not None:
            record["error"]["stream_reason"] = end_reason
        self._retain(record)
        return record

    def _build_status_record(
        self,
        stream: str,
        status: str,
        wire_bytes: bytes,
        terminated: bool,
        reason: str,
        discarded_bytes: int = 0,
    ) -> Dict[str, Any]:
        record = {
            "sequence": self._next_sequence,
            "stream": stream,
            "channel": "capture-status",
            "type": "capture",
            "status": status,
            "outcome": status,
            "terminated": terminated,
            "wire_bytes": wire_bytes,
            "raw_bytes": wire_bytes,
            "raw": wire_bytes,
            "payload_bytes": None,
            "bytes": wire_bytes,
            "text": None,
            "decoded": None,
            "parsed": None,
            "error": {
                "kind": "limit",
                "reason": reason,
                "discarded_bytes": discarded_bytes,
            },
        }
        self._next_sequence += 1
        self._update_stream_counts(stream, record)
        return record

    def _build_record(
        self, stream: str, wire_bytes: bytes, terminated: bool
    ) -> Dict[str, Any]:
        record: Dict[str, Any] = {
            "sequence": self._next_sequence,
            "stream": stream,
            "channel": "unknown",
            "type": "unknown",
            "status": _RECORD_STATUS_COMPLETE,
            "outcome": _RECORD_STATUS_COMPLETE,
            "terminated": terminated,
            "wire_bytes": wire_bytes,
            "raw_bytes": wire_bytes,
            "raw": wire_bytes,
            "payload_bytes": None,
            "bytes": wire_bytes,
            "text": None,
            "decoded": None,
            "parsed": None,
            "error": None,
        }
        self._next_sequence += 1
        self._analyze_record(record)
        self._update_stream_counts(stream, record)
        return record

    def _analyze_record(self, record: Dict[str, Any]) -> None:
        wire_bytes = record["wire_bytes"]
        terminated = record["terminated"]
        content_bytes = wire_bytes[:-1] if terminated else wire_bytes
        if content_bytes.endswith(b"\r"):
            parse_bytes = content_bytes[:-1]
        else:
            parse_bytes = content_bytes

        text, wire_error = _decode_with_error(parse_bytes, self.encoding)
        record["text"] = text
        record["decoded"] = text
        record["raw_text"] = text

        if wire_error is not None:
            record["status"] = _RECORD_STATUS_DECODE_ERROR
            record["outcome"] = _RECORD_STATUS_DECODE_ERROR
            record["error"] = {
                "stage": "wire",
                "kind": "unicode-decode",
                "encoding": self.encoding,
                "start": wire_error["start"],
                "end": wire_error["end"],
                "reason": wire_error["reason"],
            }
            return

        assert text is not None
        if text == "":
            record["channel"] = "blank"
            record["type"] = "blank"
            record["payload_bytes"] = b""
            return

        if gdbmiparser.response_is_finished(text):
            record["channel"] = "debugger-prompt"
            record["type"] = "finished"
            record["payload_bytes"] = b""
            return

        try:
            parsed = gdbmiparser.parse_response(text)
        except Exception as exc:
            record["status"] = _RECORD_STATUS_PARSE_ERROR
            record["outcome"] = _RECORD_STATUS_PARSE_ERROR
            record["error"] = {
                "stage": "parse",
                "kind": "parse-error",
                "reason": str(exc),
                "exception": type(exc).__name__,
            }
            return

        record["parsed"] = parsed
        record_type = parsed.get("type")
        record["type"] = record_type
        record["channel"] = _channel_for_type(record_type)

        if record_type in _TEXTUAL_MI_PREFIXES:
            try:
                escaped_payload = _extract_escaped_mi_payload(text, record_type)
                payload_bytes = unescape_to_bytes(
                    escaped_payload, encoding=self.encoding
                )
            except ValueError as exc:
                record["status"] = _RECORD_STATUS_PARSE_ERROR
                record["outcome"] = _RECORD_STATUS_PARSE_ERROR
                record["error"] = {
                    "stage": "unescape",
                    "kind": "invalid-escape",
                    "reason": str(exc),
                    "exception": type(exc).__name__,
                }
                return

            payload_text, payload_error = _decode_with_error(
                payload_bytes, self.encoding
            )
            record["payload_bytes"] = payload_bytes
            record["text"] = payload_text
            record["decoded"] = payload_text
            if payload_error is not None:
                record["status"] = _RECORD_STATUS_DECODE_ERROR
                record["outcome"] = _RECORD_STATUS_DECODE_ERROR
                record["error"] = {
                    "stage": "payload",
                    "kind": "unicode-decode",
                    "encoding": self.encoding,
                    "start": payload_error["start"],
                    "end": payload_error["end"],
                    "reason": payload_error["reason"],
                }
            return

        if record_type == "output":
            record["payload_bytes"] = parse_bytes
            record["text"] = text
            record["decoded"] = text

    def _update_stream_counts(
        self, stream: str, record: Dict[str, Any]
    ) -> None:
        state = self._streams[stream]
        status = record["status"]
        if status == _RECORD_STATUS_COMPLETE:
            state["complete_records"] += 1
        elif status == _RECORD_STATUS_DECODE_ERROR:
            state["decode_errors"] += 1
        elif status == _RECORD_STATUS_PARSE_ERROR:
            state["parse_errors"] += 1
        elif status == _RECORD_STATUS_TRUNCATED:
            state["truncated_records"] += 1
        elif status == _RECORD_STATUS_PENDING_OVERFLOW:
            state["pending_overflow_records"] += 1
        state["last_sequence"] = record["sequence"]

    def _adjust_stream_count(self, stream: str, status: str, delta: int) -> None:
        state = self._streams[stream]
        key = {
            _RECORD_STATUS_COMPLETE: "complete_records",
            _RECORD_STATUS_DECODE_ERROR: "decode_errors",
            _RECORD_STATUS_PARSE_ERROR: "parse_errors",
            _RECORD_STATUS_TRUNCATED: "truncated_records",
            _RECORD_STATUS_PENDING_OVERFLOW: "pending_overflow_records",
        }.get(status)
        if key is not None:
            state[key] += delta

    def _retain(self, record: Dict[str, Any]) -> None:
        size = _record_size(record)

        if self.max_raw_records == 0 or self.max_raw_bytes == 0:
            self._dropped_evidence_records += 1
            self._dropped_evidence_bytes += size
            return
        if self.max_raw_bytes is not None and size > self.max_raw_bytes:
            self._dropped_evidence_records += 1
            self._dropped_evidence_bytes += size
            return

        self._records.append(record)
        self._retained_raw_bytes += size
        self._trim_retained()

    def _trim_retained(self) -> None:
        while (
            self.max_raw_records is not None
            and len(self._records) > self.max_raw_records
        ):
            self._drop_oldest_retained()

        while (
            self.max_raw_bytes is not None
            and self._retained_raw_bytes > self.max_raw_bytes
            and self._records
        ):
            self._drop_oldest_retained()

    def _drop_oldest_retained(self) -> None:
        record = self._records.popleft()
        size = _record_size(record)
        self._retained_raw_bytes -= size
        self._dropped_evidence_records += 1
        self._dropped_evidence_bytes += size

    def end_stream(
        self, stream: str, reason: str = "eof", interrupted: bool = False
    ) -> List[Dict[str, Any]]:
        """End a stream and classify its unfinished tail as truncated evidence."""

        self._ensure_stream(stream)
        state = self._streams[stream]
        if state["state"] != _STREAM_STATE_OPEN:
            return []

        emitted: List[Dict[str, Any]] = []
        if self._dropping[stream]:
            emitted.append(
                self._finish_overflow(
                    stream, terminated=False, end_reason=reason
                )
            )
        else:
            pending = bytes(self._pending[stream])
            self._pending[stream].clear()
            if pending:
                record = self._build_record(
                    stream=stream, wire_bytes=pending, terminated=False
                )
                previous_status = record["status"]
                self._adjust_stream_count(stream, previous_status, -1)
                record["status"] = _RECORD_STATUS_TRUNCATED
                record["outcome"] = _RECORD_STATUS_TRUNCATED
                record["error"] = {
                    "stage": "framing",
                    "kind": "incomplete-record",
                    "reason": reason,
                }
                state["truncated_records"] += 1
                emitted.append(record)
                self._retain(record)

        state["state"] = (
            _STREAM_STATE_INTERRUPTED if interrupted else _STREAM_STATE_ENDED
        )
        state["reason"] = reason
        self._dropping[stream] = False
        self._overflow_discarded[stream] = 0
        return emitted

    def pending_bytes(self, stream: str) -> Optional[bytes]:
        """Return the currently buffered, unfinished bytes for a stream."""

        self._ensure_stream(stream)
        pending = self._pending[stream]
        return bytes(pending) if pending else None

    def get_records(
        self,
        after_sequence: int = 0,
        limit: Optional[int] = None,
        include_pending: bool = False,
        streams: Optional[Sequence[str]] = None,
    ) -> List[Dict[str, Any]]:
        """Return retained records in sequence order without removing them."""

        if limit is not None and limit < 0:
            raise ValueError("limit must be >= 0 or None")
        if limit == 0:
            return []

        selected_streams = set(streams) if streams is not None else None
        records: List[Dict[str, Any]] = []
        for record in self._records:
            if record["sequence"] <= after_sequence:
                continue
            if (
                selected_streams is not None
                and record["stream"] not in selected_streams
            ):
                continue
            records.append(copy.deepcopy(record))
            if limit is not None and len(records) >= limit:
                return records

        if include_pending:
            for stream, pending in self._pending.items():
                if not pending and not self._dropping[stream]:
                    continue
                if selected_streams is not None and stream not in selected_streams:
                    continue
                pending_status = (
                    _RECORD_STATUS_PENDING_OVERFLOW
                    if self._dropping[stream]
                    else "pending"
                )
                pending_record = {
                    "sequence": None,
                    "stream": stream,
                    "channel": "capture-status",
                    "type": "capture",
                    "status": pending_status,
                    "outcome": pending_status,
                    "terminated": False,
                    "wire_bytes": bytes(pending),
                    "raw_bytes": bytes(pending),
                    "raw": bytes(pending),
                    "payload_bytes": None,
                    "bytes": bytes(pending),
                    "text": None,
                    "decoded": None,
                    "parsed": None,
                    "error": (
                        {
                            "kind": "limit",
                            "reason": "pending-limit",
                            "discarded_bytes": self._overflow_discarded[
                                stream
                            ],
                        }
                        if self._dropping[stream]
                        else None
                    ),
                }
                records.append(pending_record)
                if limit is not None and len(records) >= limit:
                    break

        return records

    def get_status(self) -> Dict[str, Any]:
        """Return a chunk-size-independent status report."""

        stream_status: Dict[str, Dict[str, Any]] = {}
        interrupted_streams: List[str] = []
        ended_streams: List[str] = []

        for stream, state in self._streams.items():
            public_state = copy.deepcopy(state)
            public_state["pending_bytes"] = len(self._pending[stream])
            public_state["dropping_oversized_record"] = self._dropping[stream]
            stream_status[stream] = public_state
            if state["state"] == _STREAM_STATE_INTERRUPTED:
                interrupted_streams.append(stream)
            elif state["state"] == _STREAM_STATE_ENDED:
                ended_streams.append(stream)

        oldest_sequence = (
            self._records[0]["sequence"] if self._records else None
        )
        latest_sequence = (
            self._records[-1]["sequence"] if self._records else None
        )

        return {
            "encoding": self.encoding,
            "streams": stream_status,
            "interrupted_streams": interrupted_streams,
            "ended_streams": ended_streams,
            "limits": {
                "max_pending_bytes": self.max_pending_bytes,
                "max_raw_records": self.max_raw_records,
                "max_raw_bytes": self.max_raw_bytes,
            },
            "retained": {
                "records": len(self._records),
                "raw_bytes": self._retained_raw_bytes,
                "oldest_sequence": oldest_sequence,
                "latest_sequence": latest_sequence,
                "next_sequence": self._next_sequence,
                "dropped_records": self._dropped_evidence_records,
                "dropped_raw_bytes": self._dropped_evidence_bytes,
            },
        }


def compare_raw_captures(
    left: RawStreamCapture, right: RawStreamCapture
) -> Dict[str, Any]:
    """Compare two captures, ignoring the provenance of their chunks.

    The records and status are expected to be identical when the same stream is
    replayed in different chunk sizes.  Sequence numbers are included because
    ordering is part of the evidence.
    """

    left_records = left.get_records()
    right_records = right.get_records()
    records_equal = left_records == right_records
    left_status = left.get_status()
    right_status = right.get_status()
    status_equal = left_status == right_status

    return {
        "records_equal": records_equal,
        "status_equal": status_equal,
        "equal": records_equal and status_equal,
        "left_records": len(left_records),
        "right_records": len(right_records),
        "left_interrupted_streams": left_status["interrupted_streams"],
        "right_interrupted_streams": right_status["interrupted_streams"],
    }
