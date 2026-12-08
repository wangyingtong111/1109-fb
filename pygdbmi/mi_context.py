"""Track which MI attachment/run an event belongs to.

GDB/MI notifications are deliberately low level: a ``*stopped`` record
contains only a thread number, and the same thread number can be reused
after a thread exits, after an inferior is detached, or when a process is
attached again in the same GDB session.  A thread number is therefore not
an identity.

This module adds an opt-in bookkeeping layer on top of the parsed MI
records.  It is intentionally independent from :mod:`pygdbmi.gdbmiparser`:
the raw dictionaries returned by the parser and by
``GdbController.get_gdb_response()`` are not modified.  Existing callers
can continue to consume only the original MI notification fields, while
new callers can ask the trace report which attachment epoch, inferior,
process, thread generation, and stop location a particular event belonged
to.
"""

from __future__ import annotations

import re
import time
from dataclasses import dataclass, field
from typing import Any, Dict, Iterator, List, Optional, Sequence, Tuple, Union


__all__ = [
    "AttachmentContext",
    "AttachmentTracker",
    "EventRecord",
    "EventContext",
    "InferiorContext",
    "MiContext",
    "MiContextTracker",
    "MiTrace",
    "MiTraceRecorder",
    "RunContext",
    "StopLocation",
    "ThreadContext",
    "TraceEvent",
    "TraceRecord",
    "TraceRecorder",
    "TraceReport",
]


_TOKEN_PREFIX_RE = re.compile(r"^\s*(?P<token>\d+)-(?P<command>.*)$")
_CONSOLE_COMMAND_RE = re.compile(
    r'^\s*-interpreter-exec\s+console\s+(?:"(?P<quoted>.*)"|(?P<plain>.*))\s*$',
    re.IGNORECASE | re.DOTALL,
)
_ATTACH_RE = re.compile(
    r"^\s*(?:-target-attach|attach)\b(?:\s+(?P<arg>.*))?\s*$", re.IGNORECASE
)
_DETACH_RE = re.compile(
    r"^\s*(?:-target-detach|detach)\b(?:\s+(?P<arg>.*))?\s*$", re.IGNORECASE
)
_RUN_RE = re.compile(r"^\s*(?:-exec-run|run)\b", re.IGNORECASE)
_SELECT_RE = re.compile(
    r"^\s*(?:-inferior-select|inferior-select|inferior)\b(?:\s+(?P<arg>\S+))?\s*$",
    re.IGNORECASE,
)
_ADD_INFERIOR_RE = re.compile(r"^\s*-add-inferior\b", re.IGNORECASE)
_REMOVE_INFERIOR_RE = re.compile(
    r"^\s*-remove-inferior\b(?:\s+(?P<arg>\S+))?", re.IGNORECASE
)
_KILL_RE = re.compile(r"^\s*(?:-exec-kill|kill)\b", re.IGNORECASE)
_GDB_EXIT_RE = re.compile(r"^\s*(?:-gdb-exit|quit|exit)\b", re.IGNORECASE)

_ATTACH_FAILURE_HINTS = (
    "attach",
    "can't attach",
    "cannot attach",
    "unable to attach",
    "permission denied",
)


def _as_int(value: Any) -> Optional[int]:
    """Return an integer when *value* has an unambiguous integer spelling."""
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value
    text = str(value).strip()
    if re.fullmatch(r"[+-]?\d+", text):
        try:
            return int(text, 10)
        except ValueError:
            return None
    return None


def _inferior_number(inferior_id: Optional[str]) -> Optional[int]:
    if inferior_id is None:
        return None
    match = re.fullmatch(r"i?(\d+)", str(inferior_id).strip())
    if match is None:
        return None
    return int(match.group(1), 10)


def _normalize_group_id(value: Any) -> Optional[str]:
    if value is None:
        return None
    text = str(value).strip().lower()
    if re.fullmatch(r"i\d+", text):
        return text
    if re.fullmatch(r"\d+", text):
        return "i%s" % text
    return text or None


def _strip_mi_token(command: str) -> Tuple[Optional[int], str]:
    match = _TOKEN_PREFIX_RE.match(command)
    if match is None:
        return None, command.strip()
    return int(match.group("token"), 10), match.group("command").strip()


def _unquote_console_command(command: str) -> str:
    command = command.strip()
    if len(command) >= 2 and command[0] == '"' and command[-1] == '"':
        return command[1:-1].replace('\\"', '"').replace("\\\\", "\\")
    return command


def _payload(response: Dict[str, Any]) -> Dict[str, Any]:
    payload = response.get("payload")
    return payload if isinstance(payload, dict) else {}


def _thread_id_from_payload(
    response: Dict[str, Any], message: Optional[str], payload: Dict[str, Any]
) -> Optional[str]:
    thread_id = payload.get("thread-id")
    if thread_id is not None:
        return str(thread_id)
    thread_id = payload.get("current-thread-id")
    if thread_id is not None:
        return str(thread_id)
    if message in (
        "thread-created",
        "thread-exited",
        "thread-selected",
        "thread-group-started",
    ):
        value = payload.get("id")
        if value is not None and str(value) not in ("all", ""):
            return str(value)
    if message == "stopped":
        stopped_threads = payload.get("stopped-threads")
        if stopped_threads is not None and str(stopped_threads) != "all":
            return str(stopped_threads)
    return None


def _group_id_from_payload(
    response: Dict[str, Any], message: Optional[str], payload: Dict[str, Any]
) -> Optional[str]:
    group_id = payload.get("group-id")
    if group_id is None:
        group_id = payload.get("thread-group")
    if group_id is not None:
        return str(group_id)
    for key in ("inferior-id", "inferior"):
        inferior = payload.get(key)
        if inferior is not None:
            normalized = _normalize_group_id(inferior)
            if normalized is not None:
                return normalized
    if message in (
        "thread-group-added",
        "thread-group-started",
        "thread-group-exited",
    ):
        value = payload.get("id")
        if value is not None:
            return str(value)
    groups = payload.get("thread-groups")
    if isinstance(groups, list) and len(groups) == 1:
        return str(groups[0])
    return None


@dataclass
class StopLocation:
    """A stable snapshot of the stop site carried by a stopped event."""

    addr: Optional[str] = None
    func: Optional[str] = None
    file: Optional[str] = None
    fullname: Optional[str] = None
    line: Optional[str] = None
    arch: Optional[str] = None
    reason: Optional[str] = None
    bkptno: Optional[str] = None
    signal_name: Optional[str] = None
    signal_meaning: Optional[str] = None
    stopped_threads: Optional[Any] = None
    raw_frame: Optional[Dict[str, Any]] = None

    @property
    def function(self) -> Optional[str]:
        return self.func

    @property
    def line_number(self) -> Optional[int]:
        return _as_int(self.line)

    @property
    def location(self) -> Optional[str]:
        path = self.fullname or self.file
        if path is not None and self.line is not None:
            return "%s:%s" % (path, self.line)
        return path

    @property
    def address(self) -> Optional[str]:
        return self.addr

    def to_dict(self) -> Dict[str, Any]:
        return {
            "addr": self.addr,
            "address": self.addr,
            "func": self.func,
            "function": self.func,
            "file": self.file,
            "fullname": self.fullname,
            "line": self.line,
            "line_number": self.line_number,
            "arch": self.arch,
            "reason": self.reason,
            "bkptno": self.bkptno,
            "signal_name": self.signal_name,
            "signal_meaning": self.signal_meaning,
            "stopped_threads": self.stopped_threads,
            "location": self.location,
            "raw_frame": self.raw_frame,
        }

    def __getitem__(self, key: str) -> Any:
        if hasattr(self, key):
            return getattr(self, key)
        return self.to_dict()[key]


@dataclass
class ThreadContext:
    """One concrete thread generation inside an attachment epoch."""

    thread_id: str
    context_id: int
    generation: int = 1
    inferior_id: Optional[str] = None
    pid: Optional[int] = None
    attached: bool = True
    exited: bool = False
    state: Optional[str] = None
    target_id: Optional[str] = None
    created_event_id: Optional[int] = None
    exited_event_id: Optional[int] = None
    last_event_id: Optional[int] = None
    last_stop: Optional[StopLocation] = None
    last_frame: Optional[Dict[str, Any]] = None

    @property
    def attachment_id(self) -> int:
        return self.context_id

    @property
    def attachment_epoch(self) -> int:
        return self.context_id

    @property
    def process_id(self) -> Optional[int]:
        return self.pid

    @property
    def still_attached(self) -> bool:
        return self.attached

    @property
    def stop_location(self) -> Optional[StopLocation]:
        return self.last_stop

    def to_dict(self) -> Dict[str, Any]:
        return {
            "thread_id": self.thread_id,
            "thread_generation": self.generation,
            "generation": self.generation,
            "context_id": self.context_id,
            "attachment_id": self.context_id,
            "inferior_id": self.inferior_id,
            "inferior_number": _inferior_number(self.inferior_id),
            "pid": self.pid,
            "process_id": self.pid,
            "attached": self.attached,
            "still_attached": self.attached,
            "exited": self.exited,
            "state": self.state,
            "target_id": self.target_id,
            "created_event_id": self.created_event_id,
            "exited_event_id": self.exited_event_id,
            "last_event_id": self.last_event_id,
            "last_stop": self.last_stop.to_dict() if self.last_stop else None,
            "stop_location": self.last_stop.to_dict() if self.last_stop else None,
            "last_frame": self.last_frame,
        }

    def __getitem__(self, key: str) -> Any:
        if hasattr(self, key):
            return getattr(self, key)
        return self.to_dict()[key]


@dataclass
class AttachmentContext:
    """State associated with one successful attach/run of a process."""

    context_id: int
    status: str = "attached"
    attached: bool = True
    inferior_id: Optional[str] = None
    pid: Optional[int] = None
    attach_command: Optional[str] = None
    attach_target: Optional[int] = None
    created_event_id: Optional[int] = None
    started_event_id: Optional[int] = None
    ended_event_id: Optional[int] = None
    last_event_id: Optional[int] = None
    ended_reason: Optional[str] = None
    failure_reason: Optional[str] = None
    process_exited: bool = False
    threads: Dict[str, ThreadContext] = field(default_factory=dict)
    thread_generations: Dict[str, List[ThreadContext]] = field(default_factory=dict)
    last_stop: Optional[StopLocation] = None
    event_ids: List[int] = field(default_factory=list)

    @property
    def attachment_id(self) -> int:
        return self.context_id

    @property
    def attachment_epoch(self) -> int:
        return self.context_id

    @property
    def run_id(self) -> int:
        return self.context_id

    @property
    def window_id(self) -> int:
        return self.context_id

    @property
    def process_id(self) -> Optional[int]:
        return self.pid

    @property
    def thread_group_id(self) -> Optional[str]:
        return self.inferior_id

    @property
    def inferior_number(self) -> Optional[int]:
        return _inferior_number(self.inferior_id)

    @property
    def inferior_index(self) -> Optional[int]:
        return self.inferior_number

    @property
    def still_attached(self) -> bool:
        return self.attached

    @property
    def is_attached(self) -> bool:
        return self.attached

    @property
    def stop_location(self) -> Optional[StopLocation]:
        return self.last_stop

    def thread(
        self, thread_id: Union[str, int], include_exited: bool = True
    ) -> Optional[ThreadContext]:
        generations = self.thread_generations.get(str(thread_id))
        if not generations:
            return None
        for thread_context in reversed(generations):
            if include_exited or not thread_context.exited:
                return thread_context
        return None

    def to_dict(self) -> Dict[str, Any]:
        return {
            "context_id": self.context_id,
            "attachment_id": self.context_id,
            "attachment_epoch": self.context_id,
            "run_id": self.context_id,
            "window_id": self.context_id,
            "status": self.status,
            "attached": self.attached,
            "still_attached": self.attached,
            "inferior_id": self.inferior_id,
            "inferior_number": self.inferior_number,
            "thread_group_id": self.inferior_id,
            "pid": self.pid,
            "process_id": self.pid,
            "attach_command": self.attach_command,
            "attach_target": self.attach_target,
            "created_event_id": self.created_event_id,
            "started_event_id": self.started_event_id,
            "ended_event_id": self.ended_event_id,
            "last_event_id": self.last_event_id,
            "ended_reason": self.ended_reason,
            "failure_reason": self.failure_reason,
            "process_exited": self.process_exited,
            "threads": {
                thread_id: thread_context.to_dict()
                for thread_id, thread_context in self.threads.items()
            },
            "thread_generations": {
                thread_id: [thread_context.to_dict() for thread_context in generations]
                for thread_id, generations in self.thread_generations.items()
            },
            "last_stop": self.last_stop.to_dict() if self.last_stop else None,
            "stop_location": self.last_stop.to_dict() if self.last_stop else None,
            "event_ids": list(self.event_ids),
        }

    def __getitem__(self, key: str) -> Any:
        if hasattr(self, key):
            return getattr(self, key)
        return self.to_dict()[key]


@dataclass
class TraceEvent:
    """A parsed MI record plus the identity it had at the time it arrived."""

    event_id: int
    sequence: int
    timestamp: float
    response: Dict[str, Any]
    type: Optional[str] = None
    message: Optional[str] = None
    payload: Any = None
    token: Optional[int] = None
    stream: Optional[str] = None
    context_id: Optional[int] = None
    inferior_id: Optional[str] = None
    pid: Optional[int] = None
    thread_id: Optional[str] = None
    thread_generation: Optional[int] = None
    attached: Optional[bool] = None
    attached_before: Optional[bool] = None
    attached_after: Optional[bool] = None
    status: Optional[str] = None
    process_exited: bool = False
    stop: Optional[StopLocation] = None
    command: Optional[str] = None
    notes: List[str] = field(default_factory=list)
    context: Optional[AttachmentContext] = field(
        default=None, repr=False, compare=False
    )

    @property
    def record_id(self) -> int:
        return self.event_id

    @property
    def attachment_id(self) -> Optional[int]:
        return self.context_id

    @property
    def attachment_epoch(self) -> Optional[int]:
        return self.context_id

    @property
    def run_id(self) -> Optional[int]:
        return self.context_id

    @property
    def window_id(self) -> Optional[int]:
        return self.context_id

    @property
    def process_id(self) -> Optional[int]:
        return self.pid

    @property
    def inferior_number(self) -> Optional[int]:
        return _inferior_number(self.inferior_id)

    @property
    def still_attached(self) -> Optional[bool]:
        return self.attached

    @property
    def attachment(self) -> Optional[AttachmentContext]:
        return self.context

    @property
    def owner(self) -> Optional[AttachmentContext]:
        return self.context

    @property
    def inferior(self) -> Optional[str]:
        return self.inferior_id

    @property
    def inferior_index(self) -> Optional[int]:
        return self.inferior_number

    @property
    def thread_group_id(self) -> Optional[str]:
        return self.inferior_id

    @property
    def is_attached(self) -> Optional[bool]:
        return self.attached

    @property
    def stop_location(self) -> Optional[StopLocation]:
        return self.stop

    @property
    def address(self) -> Optional[str]:
        return self.stop.addr if self.stop is not None else None

    @property
    def function(self) -> Optional[str]:
        return self.stop.func if self.stop is not None else None

    @property
    def file(self) -> Optional[str]:
        return self.stop.file if self.stop is not None else None

    @property
    def line(self) -> Optional[str]:
        return self.stop.line if self.stop is not None else None

    @property
    def location(self) -> Optional[str]:
        return self.stop.location if self.stop is not None else None

    @property
    def raw_notification(self) -> Dict[str, Any]:
        return self.response

    @property
    def notification(self) -> Dict[str, Any]:
        return self.response

    @property
    def is_stop(self) -> bool:
        return self.message == "stopped"

    @property
    def is_exit(self) -> bool:
        return (
            self.process_exited
            or (
                self.message in ("thread-group-exited", "exited")
                and self.status == "exited"
            )
            or (
                self.stop is not None
                and self.stop.reason is not None
                and str(self.stop.reason).startswith("exited")
            )
        )

    @property
    def is_attach(self) -> bool:
        return self.message in ("thread-group-started", "thread-group-added") or (
            self.type == "result"
            and self.command is not None
            and bool(_ATTACH_RE.match(self.command))
        )

    @property
    def is_detach(self) -> bool:
        return self.status in ("detached", "gdb-exited") or (
            self.command is not None and bool(_DETACH_RE.match(self.command))
        )

    def to_dict(self) -> Dict[str, Any]:
        return {
            "event_id": self.event_id,
            "record_id": self.event_id,
            "sequence": self.sequence,
            "timestamp": self.timestamp,
            "type": self.type,
            "message": self.message,
            "payload": self.payload,
            "token": self.token,
            "stream": self.stream,
            "context_id": self.context_id,
            "attachment_id": self.context_id,
            "attachment_epoch": self.context_id,
            "run_id": self.context_id,
            "window_id": self.context_id,
            "inferior_id": self.inferior_id,
            "inferior_number": self.inferior_number,
            "pid": self.pid,
            "process_id": self.pid,
            "thread_id": self.thread_id,
            "thread_generation": self.thread_generation,
            "attached": self.attached,
            "still_attached": self.attached,
            "attached_before": self.attached_before,
            "attached_after": self.attached_after,
            "status": self.status,
            "process_exited": self.process_exited,
            "stop": self.stop.to_dict() if self.stop else None,
            "stop_location": self.stop.to_dict() if self.stop else None,
            "address": self.address,
            "function": self.function,
            "file": self.file,
            "line": self.line,
            "location": self.location,
            "command": self.command,
            "notes": list(self.notes),
            "response": self.response,
            "raw_response": self.response,
        }

    def get(self, key: str, default: Any = None) -> Any:
        try:
            return self[key]
        except KeyError:
            return default

    def keys(self) -> List[str]:
        return list(self.to_dict().keys())

    def items(self) -> List[Tuple[str, Any]]:
        return list(self.to_dict().items())

    def values(self) -> List[Any]:
        return list(self.to_dict().values())

    def __getitem__(self, key: str) -> Any:
        if hasattr(self, key):
            return getattr(self, key)
        if key in ("raw", "record", "raw_notification"):
            return self.response
        if key in self.response:
            return self.response[key]
        raise KeyError(key)

    def __contains__(self, key: object) -> bool:
        return isinstance(key, str) and (hasattr(self, key) or key in self.response)


@dataclass
class TraceReport:
    """A snapshot of the events and attachment epochs in a trace."""

    events: List[TraceEvent]
    contexts: List[AttachmentContext]

    @property
    def records(self) -> List[TraceEvent]:
        return self.events

    @property
    def latest_context(self) -> Optional[AttachmentContext]:
        return self.contexts[-1] if self.contexts else None

    @property
    def current_context(self) -> Optional[AttachmentContext]:
        return self.latest_context

    def resolve(self, record: Any) -> Optional[TraceEvent]:
        if isinstance(record, TraceEvent):
            return record
        if isinstance(record, int):
            for event in self.events:
                if event.event_id == record:
                    return event
            return None
        if isinstance(record, str):
            event_id = _as_int(record)
            return self.resolve(event_id) if event_id is not None else None
        if isinstance(record, dict):
            event_id = _as_int(record.get("event_id", record.get("record_id")))
            if event_id is not None:
                return self.resolve(event_id)
            for event in self.events:
                if event.response == record:
                    return event
        return None

    def get_event(self, record: Any) -> Optional[TraceEvent]:
        return self.resolve(record)

    def get_event_context(self, record: Any) -> Optional[TraceEvent]:
        return self.resolve(record)

    def get_context(self, context_id: Union[int, str]) -> Optional[AttachmentContext]:
        wanted = _as_int(context_id)
        if wanted is None:
            return None
        for context in self.contexts:
            if context.context_id == wanted:
                return context
        return None

    def thread_context(
        self,
        thread_id: Union[str, int],
        context_id: Optional[Union[int, str]] = None,
        inferior_id: Optional[str] = None,
    ) -> Optional[ThreadContext]:
        thread_id_str = str(thread_id)
        context_filter = _as_int(context_id)
        candidates: List[Tuple[bool, int, int, ThreadContext]] = []
        for context in self.contexts:
            if context_filter is not None and context.context_id != context_filter:
                continue
            if inferior_id is not None and context.inferior_id != inferior_id:
                continue
            generations = context.thread_generations.get(thread_id_str)
            if generations:
                for thread_context in generations:
                    candidates.append(
                        (
                            context.attached,
                            context.context_id,
                            thread_context.generation,
                            thread_context,
                        )
                    )
        if not candidates:
            return None
        return max(
            candidates, key=lambda item: (item[0], item[1], item[2])
        )[3]

    def get_thread_context(
        self,
        thread_id: Union[str, int],
        context_id: Optional[Union[int, str]] = None,
        inferior_id: Optional[str] = None,
    ) -> Optional[ThreadContext]:
        return self.thread_context(
            thread_id, context_id=context_id, inferior_id=inferior_id
        )

    def __len__(self) -> int:
        return len(self.events)

    def __iter__(self) -> Iterator[TraceEvent]:
        return iter(self.events)

    def __getitem__(self, index: Union[int, str]) -> Any:
        if isinstance(index, str):
            return self.to_dict()[index]
        return self.events[index]

    def get(self, key: str, default: Any = None) -> Any:
        try:
            return self[key]
        except KeyError:
            return default

    def keys(self) -> List[str]:
        return list(self.to_dict().keys())

    def items(self) -> List[Tuple[str, Any]]:
        return list(self.to_dict().items())

    def values(self) -> List[Any]:
        return list(self.to_dict().values())

    def __contains__(self, key: object) -> bool:
        return isinstance(key, str) and key in self.to_dict()

    def to_dict(self) -> Dict[str, Any]:
        return {
            "events": [event.to_dict() for event in self.events],
            "records": [event.to_dict() for event in self.events],
            "contexts": [context.to_dict() for context in self.contexts],
            "latest_context": (
                self.latest_context.to_dict() if self.latest_context else None
            ),
        }


@dataclass
class _InferiorSlot:
    inferior_id: str
    pid: Optional[int] = None
    added_event_id: Optional[int] = None
    current_context_id: Optional[int] = None


@dataclass
class _PendingAction:
    kind: str
    command: str
    token: Optional[int] = None
    target_pid: Optional[int] = None
    target_inferior: Optional[str] = None
    context_id: Optional[int] = None
    group_id: Optional[str] = None


class MiTraceRecorder:
    """Keep MI events attributed to the attach/run that produced them."""

    def __init__(
        self,
        max_windows: Optional[int] = None,
        max_events: Optional[int] = None,
    ) -> None:
        self.max_windows = max_windows
        self.max_events = max_events
        self._next_event_id = 0
        self._next_context_id = 0
        self._next_thread_generation: Dict[Tuple[int, str], int] = {}
        self._events: List[TraceEvent] = []
        self._contexts: List[AttachmentContext] = []
        self._contexts_by_id: Dict[int, AttachmentContext] = {}
        self._group_contexts: Dict[str, List[AttachmentContext]] = {}
        self._group_slots: Dict[str, _InferiorSlot] = {}
        self._thread_index: Dict[str, List[ThreadContext]] = {}
        self._response_index: Dict[int, TraceEvent] = {}
        self._group_added_events: Dict[str, List[TraceEvent]] = {}
        self._pending_actions: List[_PendingAction] = []
        self._pending_detach_context_id: Optional[int] = None
        self._selected_context_id: Optional[int] = None
        self._selected_inferior_id: Optional[str] = None
        self.last_attach_failure: Optional[Dict[str, Any]] = None

    # ------------------------------------------------------------------
    # Public snapshots and queries
    # ------------------------------------------------------------------
    @property
    def events(self) -> List[TraceEvent]:
        return self._events

    @property
    def contexts(self) -> List[AttachmentContext]:
        return self._contexts

    @property
    def windows(self) -> List[AttachmentContext]:
        return self._contexts

    @property
    def runs(self) -> List[AttachmentContext]:
        return self._contexts

    @property
    def latest_context(self) -> Optional[AttachmentContext]:
        return self._contexts[-1] if self._contexts else None

    @property
    def last_context(self) -> Optional[AttachmentContext]:
        return self.latest_context

    @property
    def last_event(self) -> Optional[TraceEvent]:
        return self._events[-1] if self._events else None

    @property
    def current_context(self) -> Optional[AttachmentContext]:
        if self._selected_context_id is not None:
            context = self._contexts_by_id.get(self._selected_context_id)
            if context is not None and context.attached:
                return context
        for context in reversed(self._contexts):
            if context.attached:
                return context
        return self.latest_context

    @property
    def selected_context(self) -> Optional[AttachmentContext]:
        return self.current_context

    @property
    def retain_windows(self) -> Optional[int]:
        return self.max_windows

    @retain_windows.setter
    def retain_windows(self, value: Optional[int]) -> None:
        self.max_windows = value
        self._prune_windows()

    @property
    def max_runs(self) -> Optional[int]:
        return self.max_windows

    @max_runs.setter
    def max_runs(self, value: Optional[int]) -> None:
        self.max_windows = value
        self._prune_windows()

    def reset(self) -> None:
        """Begin a new GDB session, discarding all previous bookkeeping."""
        self._next_event_id = 0
        self._next_context_id = 0
        self._next_thread_generation.clear()
        self._events.clear()
        self._contexts.clear()
        self._contexts_by_id.clear()
        self._group_contexts.clear()
        self._group_slots.clear()
        self._thread_index.clear()
        self._response_index.clear()
        self._group_added_events.clear()
        self._pending_actions.clear()
        self._pending_detach_context_id = None
        self._selected_context_id = None
        self._selected_inferior_id = None
        self.last_attach_failure = None

    def clear(self) -> None:
        self.reset()

    def close_session(self, reason: str = "gdb-exited") -> None:
        """Mark active attachments closed without inventing target events."""
        for context in self._contexts:
            if context.attached:
                context.attached = False
                context.status = reason
                context.ended_reason = reason
                for thread_context in context.threads.values():
                    thread_context.attached = False
        self._pending_actions.clear()
        self._pending_detach_context_id = None
        self._selected_context_id = None
        self._selected_inferior_id = None

    def close(self, reason: str = "gdb-exited") -> None:
        self.close_session(reason=reason)

    def report(self) -> TraceReport:
        return TraceReport(events=list(self._events), contexts=list(self._contexts))

    def get_report(self) -> TraceReport:
        return self.report()

    def trace_report(self) -> TraceReport:
        return self.report()

    def resolve(self, record: Any) -> Optional[TraceEvent]:
        if isinstance(record, TraceEvent):
            return record
        if isinstance(record, int):
            for event in self._events:
                if event.event_id == record:
                    return event
            return None
        if isinstance(record, str):
            event_id = _as_int(record)
            return self.resolve(event_id) if event_id is not None else None
        if isinstance(record, dict):
            event_id = _as_int(record.get("event_id", record.get("record_id")))
            if event_id is not None:
                return self.resolve(event_id)
            event = self._response_index.get(id(record))
            if event is not None:
                return event
            for candidate in self._events:
                if candidate.response == record:
                    return candidate
        return None

    def get_event(self, record: Any) -> Optional[TraceEvent]:
        return self.resolve(record)

    def get_event_context(self, record: Any) -> Optional[TraceEvent]:
        """Return the self-contained trace event for *record*."""
        return self.resolve(record)

    def attribute_event(self, record: Any) -> Optional[TraceEvent]:
        return self.resolve(record)

    def get_event_attribution(self, record: Any) -> Optional[TraceEvent]:
        return self.resolve(record)

    def get_mi_context(self, record: Any) -> Optional[TraceEvent]:
        return self.resolve(record)

    def get_context(
        self, context_id: Union[int, str, None]
    ) -> Optional[AttachmentContext]:
        wanted = _as_int(context_id)
        if wanted is None:
            return None
        return self._contexts_by_id.get(wanted)

    def get_thread_context(
        self,
        thread_id: Union[str, int],
        context_id: Optional[Union[int, str]] = None,
        inferior_id: Optional[str] = None,
        include_exited: bool = True,
    ) -> Optional[ThreadContext]:
        if context_id is None and inferior_id is None:
            selected = (
                self._contexts_by_id.get(self._selected_context_id)
                if self._selected_context_id is not None
                else None
            )
            if selected is not None:
                selected_thread = selected.thread(
                    thread_id, include_exited=include_exited
                )
                if selected_thread is not None:
                    return selected_thread
        candidates = self._thread_candidates(
            thread_id, context_id=context_id, inferior_id=inferior_id
        )
        for thread_context in candidates:
            if include_exited or not thread_context.exited:
                return thread_context
        return None

    def get_thread(
        self,
        thread_id: Union[str, int],
        context_id: Optional[Union[int, str]] = None,
        inferior_id: Optional[str] = None,
    ) -> Optional[ThreadContext]:
        return self.get_thread_context(
            thread_id, context_id=context_id, inferior_id=inferior_id
        )

    def thread_context(
        self,
        thread_id: Union[str, int],
        context_id: Optional[Union[int, str]] = None,
        inferior_id: Optional[str] = None,
    ) -> Optional[ThreadContext]:
        return self.get_thread_context(
            thread_id, context_id=context_id, inferior_id=inferior_id
        )

    def get_thread_owner(
        self,
        thread_id: Union[str, int],
        context_id: Optional[Union[int, str]] = None,
        inferior_id: Optional[str] = None,
    ) -> Optional[AttachmentContext]:
        thread_context = self.get_thread_context(
            thread_id, context_id=context_id, inferior_id=inferior_id
        )
        if thread_context is None:
            return None
        return self._contexts_by_id.get(thread_context.context_id)

    def get_context_for_thread(
        self,
        thread_id: Union[str, int],
        context_id: Optional[Union[int, str]] = None,
        inferior_id: Optional[str] = None,
    ) -> Optional[AttachmentContext]:
        return self.get_thread_owner(
            thread_id, context_id=context_id, inferior_id=inferior_id
        )

    def prune(self, keep_windows: Optional[int] = None) -> None:
        if keep_windows is not None:
            self.max_windows = keep_windows
        self._prune_windows()
        self._prune_events()

    def set_retention(
        self,
        max_windows: Optional[int] = None,
        max_events: Optional[int] = None,
    ) -> None:
        self.max_windows = max_windows
        self.max_events = max_events
        self._prune_windows()
        self._prune_events()

    # ------------------------------------------------------------------
    # Ingestion
    # ------------------------------------------------------------------
    def observe_command(self, command: Union[str, Sequence[str]]) -> None:
        if isinstance(command, str):
            lines = command.splitlines()
        elif isinstance(command, (list, tuple)):
            lines = []
            for item in command:
                lines.extend(str(item).splitlines())
        else:
            return
        for line in lines:
            if line.strip():
                self._observe_one_command(line)

    def observe_response(
        self, response: Dict[str, Any], stream: Optional[str] = None
    ) -> Optional[TraceEvent]:
        if not isinstance(response, dict):
            return None
        response_type = response.get("type")
        message = response.get("message")
        payload = _payload(response)
        if stream is None:
            stream = response.get("stream")

        if response_type == "result":
            return self._observe_result(response, message, payload, stream)
        if response_type == "notify":
            return self._observe_notify(response, message, payload, stream)
        if response_type == "console" and isinstance(payload, str):
            self._observe_console(payload)
        return self._record_response(response, stream=stream)

    def observe_responses(
        self, responses: Sequence[Dict[str, Any]]
    ) -> List[Optional[TraceEvent]]:
        return [self.observe_response(response) for response in responses]

    # Compatibility aliases used by callers which feed one record at a time.
    def record_response(
        self, response: Dict[str, Any], stream: Optional[str] = None
    ) -> Optional[TraceEvent]:
        return self.observe_response(response, stream=stream)

    def process_response(
        self, response: Dict[str, Any], stream: Optional[str] = None
    ) -> Optional[TraceEvent]:
        return self.observe_response(response, stream=stream)

    # ------------------------------------------------------------------
    # Command tracking
    # ------------------------------------------------------------------
    def _observe_one_command(self, line: str) -> None:
        token, command = _strip_mi_token(line)
        console_match = _CONSOLE_COMMAND_RE.match(command)
        if console_match is not None:
            inner = console_match.group("quoted")
            if inner is None:
                inner = console_match.group("plain")
            command = _unquote_console_command(inner or "")

        action: Optional[_PendingAction] = None
        attach_match = _ATTACH_RE.match(command)
        detach_match = _DETACH_RE.match(command)
        select_match = _SELECT_RE.match(command)

        if attach_match is not None:
            arg = attach_match.group("arg")
            # A timeout can leave an older attach action without a result.
            # A new attach supersedes it; keeping stale actions would grow
            # without bound and could steal the next result record.
            self._pending_actions = [
                pending
                for pending in self._pending_actions
                if pending.kind != "attach"
            ]
            action = _PendingAction(
                kind="attach",
                command=command,
                token=token,
                target_pid=self._first_integer(arg),
            )
        elif detach_match is not None:
            arg = detach_match.group("arg")
            target_inferior = self._inferior_from_arg(arg)
            target_pid = self._first_integer(arg)
            context = None
            if target_inferior is not None:
                context = self._active_context_for_inferior(target_inferior)
            elif target_pid is not None:
                context = self._latest_context_for_pid(target_pid)
            else:
                context = self.current_context
            action = _PendingAction(
                kind="detach",
                command=command,
                token=token,
                target_pid=target_pid,
                target_inferior=target_inferior,
                context_id=context.context_id if context is not None else None,
                group_id=context.inferior_id if context is not None else None,
            )
            self._pending_detach_context_id = action.context_id
        elif _RUN_RE.match(command):
            action = _PendingAction(kind="run", command=command, token=token)
        elif _ADD_INFERIOR_RE.match(command):
            action = _PendingAction(kind="add-inferior", command=command, token=token)
        elif _REMOVE_INFERIOR_RE.match(command):
            match = _REMOVE_INFERIOR_RE.match(command)
            target = None
            if match is not None and match.group("arg") is not None:
                target = self._normalize_inferior(match.group("arg"))
            action = _PendingAction(
                kind="remove-inferior",
                command=command,
                token=token,
                target_inferior=target,
            )
        elif select_match is not None:
            target = None
            if select_match.group("arg") is not None:
                target = self._normalize_inferior(select_match.group("arg"))
            previous_inferior = self._selected_inferior_id
            previous_context = self._selected_context_id
            action = _PendingAction(
                kind="select-inferior",
                command=command,
                token=token,
                target_inferior=target,
                context_id=previous_context,
                group_id=previous_inferior,
            )
            # ``=thread-selected`` can be emitted before the result record.
            # Select immediately; a later error record restores the old
            # selection below.
            self._select_inferior(target)
        elif _KILL_RE.match(command):
            action = _PendingAction(kind="kill", command=command, token=token)
        elif _GDB_EXIT_RE.match(command):
            action = _PendingAction(kind="gdb-exit", command=command, token=token)
        else:
            action = _PendingAction(kind="other", command=command, token=token)

        self._pending_actions.append(action)
        if len(self._pending_actions) > 1024:
            del self._pending_actions[: len(self._pending_actions) - 1024]

    @staticmethod
    def _first_integer(value: Optional[str]) -> Optional[int]:
        if value is None:
            return None
        match = re.search(r"\b(\d+)\b", value)
        if match is None:
            return None
        return int(match.group(1), 10)

    @staticmethod
    def _normalize_inferior(value: str) -> str:
        value = value.strip().lower()
        if value.startswith("i"):
            return value
        match = re.fullmatch(r"(\d+)", value)
        if match is not None:
            return "i%s" % match.group(1)
        return value

    def _inferior_from_arg(self, arg: Optional[str]) -> Optional[str]:
        if arg is None:
            return None
        match = re.match(
            r"^\s*inferior\s+(?P<id>i?\d+)\b", arg, re.IGNORECASE
        )
        if match is None:
            return None
        return self._normalize_inferior(match.group("id"))

    def _take_pending_action(self, token: Optional[int]) -> Optional[_PendingAction]:
        if token is not None:
            for index, action in enumerate(self._pending_actions):
                if action.token == token:
                    return self._pending_actions.pop(index)
        for index, action in enumerate(self._pending_actions):
            if action.token is None:
                return self._pending_actions.pop(index)
        if self._pending_actions:
            return self._pending_actions.pop(0)
        return None

    # ------------------------------------------------------------------
    # MI result records
    # ------------------------------------------------------------------
    def _observe_result(
        self,
        response: Dict[str, Any],
        message: Optional[str],
        payload: Dict[str, Any],
        stream: Optional[str],
    ) -> TraceEvent:
        token = response.get("token")
        if not isinstance(token, int):
            token = None
        action = self._take_pending_action(token)
        context: Optional[AttachmentContext] = None
        before: Optional[bool] = None
        notes: List[str] = []
        suppress_context_fallback = False

        if action is not None and action.context_id is not None:
            context = self._contexts_by_id.get(action.context_id)
        if context is not None:
            before = context.attached

        if action is not None and action.kind == "attach":
            if message == "done":
                if context is None:
                    group_id = action.group_id
                    if group_id is None:
                        group_id = self._selected_inferior_id or "i1"
                    context = self._start_context(
                        group_id=group_id,
                        pid=payload.get("pid") or action.target_pid,
                        command=action.command,
                        target_pid=action.target_pid,
                        status="attached",
                    )
                    action.context_id = context.context_id
                self._pending_detach_context_id = None
            elif message == "error":
                reason = self._error_message(payload)
                failed_context = context
                context = None
                suppress_context_fallback = True
                if failed_context is not None:
                    failed_context.status = "failed"
                    failed_context.attached = False
                    failed_context.failure_reason = reason
                self.last_attach_failure = {
                    "target_pid": action.target_pid,
                    "inferior_id": (
                        failed_context.inferior_id
                        if failed_context is not None
                        else action.group_id
                    ),
                    "reason": reason,
                    "command": action.command,
                    "event_id": self._next_event_id + 1,
                }
                notes.append("attach-failed")

        elif action is not None and action.kind == "detach":
            if message == "done":
                if context is None:
                    context = self._context_for_detach_action(action)
                if context is not None and context.attached:
                    self._finish_context(context, status="detached", reason="detach")
                self._pending_detach_context_id = None
            elif message == "error":
                # A failed detach leaves the attachment as it was.
                self._pending_detach_context_id = None
                notes.append("detach-failed")

        elif action is not None and action.kind == "add-inferior":
            if message == "done":
                suppress_context_fallback = True
                group_id = payload.get("inferior")
                if group_id is not None:
                    slot = self._slot_for(str(group_id))
                    slot.added_event_id = self._next_event_id + 1
                    self._selected_inferior_id = str(group_id)
                    self._selected_context_id = slot.current_context_id
                    notes.append("inferior-added")

        elif action is not None and action.kind == "select-inferior":
            if message == "done":
                self._select_inferior(action.target_inferior)
                notes.append("inferior-selected")
            elif message == "error":
                self._selected_context_id = action.context_id
                self._selected_inferior_id = action.group_id
                notes.append("select-inferior-failed")

        elif action is not None and action.kind == "run":
            if context is None:
                context = self.current_context
            if context is not None and message in ("done", "running"):
                context.status = "running"

        elif action is not None and action.kind == "remove-inferior":
            if message == "done":
                self._remove_inferior(action.target_inferior)

        elif action is not None and action.kind in ("kill", "gdb-exit"):
            if message == "done" and context is not None and context.attached:
                context.status = "detached"
                context.attached = False
                context.ended_reason = action.kind

        if context is None and action is not None and action.kind == "other":
            if message == "error":
                reason = self._error_message(payload)
                if any(hint in reason.lower() for hint in _ATTACH_FAILURE_HINTS):
                    self.last_attach_failure = {
                        "target_pid": None,
                        "inferior_id": None,
                        "reason": reason,
                        "command": action.command,
                        "event_id": self._next_event_id + 1,
                    }
                    notes.append("attach-failed")

        if context is None and not suppress_context_fallback:
            context = self._resolve_context(response, message, payload, action=action)

        if context is not None and message in ("done", "running"):
            self._sync_result_payload(context, payload)

        after = context.attached if context is not None else None
        if (
            after is None
            and action is not None
            and action.kind == "attach"
            and message == "error"
        ):
            after = False
        return self._record_response(
            response,
            stream=stream,
            context=context,
            command=action.command if action is not None else None,
            attached_before=before,
            attached_after=after,
            notes=notes,
        )

    # ------------------------------------------------------------------
    # MI async notification records
    # ------------------------------------------------------------------
    def _observe_notify(
        self,
        response: Dict[str, Any],
        message: Optional[str],
        payload: Dict[str, Any],
        stream: Optional[str],
    ) -> TraceEvent:
        message = message or ""
        group_id = _group_id_from_payload(response, message, payload)
        thread_id = _thread_id_from_payload(response, message, payload)

        if message == "thread-group-added":
            slot: Optional[_InferiorSlot] = None
            if group_id is not None:
                slot = self._slot_for(group_id)
            context = (
                self._latest_context_for_inferior(group_id)
                if group_id is not None
                else None
            )
            event = self._record_response(
                response,
                stream=stream,
                context=context,
                attached_before=context.attached if context is not None else None,
                attached_after=context.attached if context is not None else False,
            )
            if slot is not None:
                slot.added_event_id = event.event_id
            if group_id is not None and context is None:
                self._group_added_events.setdefault(group_id, []).append(event)
            return event

        if message == "thread-group-started":
            pid = _as_int(payload.get("pid"))
            if group_id is None:
                group_id = self._selected_inferior_id or "i1"
            slot = self._slot_for(group_id)
            if pid is not None:
                slot.pid = pid
            action = self._find_pending_action(("attach", "run"), group_id)
            context: Optional[AttachmentContext] = None
            if action is not None and action.context_id is not None:
                context = self._contexts_by_id.get(action.context_id)
            if context is None and action is None:
                latest = self._latest_context_for_inferior(group_id)
                if latest is not None and latest.attached and latest.pid == pid:
                    context = latest
            if context is None:
                context = self._start_context(
                    group_id=group_id,
                    pid=pid,
                    command=action.command if action is not None else None,
                    target_pid=action.target_pid if action is not None else None,
                    status="running",
                )
            if action is not None:
                action.context_id = context.context_id
            context.status = "running"
            event = self._record_response(
                response,
                stream=stream,
                context=context,
                command=action.command if action is not None else None,
                attached_before=True,
                attached_after=context.attached,
            )
            if context.started_event_id is None:
                context.started_event_id = event.event_id
            if context.created_event_id is None:
                context.created_event_id = event.event_id
            return event

        if message == "thread-group-exited":
            context = (
                self._latest_context_for_inferior(group_id)
                if group_id is not None
                else None
            )
            if context is None and self._pending_detach_context_id is not None:
                context = self._contexts_by_id.get(self._pending_detach_context_id)
            if context is None and group_id is None:
                context = self.current_context
            before = context.attached if context is not None else None
            notes: List[str] = []
            stale_context: Optional[AttachmentContext] = None
            if context is not None:
                detach_pending = (
                    self._pending_detach_context_id == context.context_id
                )
                has_exit_code = "exit-code" in payload
                kill_pending = self._has_pending_kind("kill", "gdb-exit")
                if (
                    context.attached
                    and not detach_pending
                    and not has_exit_code
                    and not kill_pending
                    and not context.process_exited
                    and group_id is not None
                ):
                    stale_context = self._previous_detached_context(
                        group_id, context.context_id
                    )
                if stale_context is not None:
                    # A detached inferior can be replaced in the same thread
                    # group id.  A stale group-exit belongs to the old epoch;
                    # it must not end the process which is attached now.
                    notes.append("stale-detached-group-exit")
                    before = stale_context.attached
                elif detach_pending and context.attached:
                    self._finish_context(
                        context, status="detached", reason="detach"
                    )
                    notes.append("target-detached")
                elif not context.attached:
                    context.status = "detached"
                    context.ended_reason = context.ended_reason or "detached"
                    notes.append("already-detached")
                elif has_exit_code or context.process_exited:
                    self._finish_context(
                        context,
                        status="exited",
                        reason="process-exited",
                        process_exited=True,
                    )
                    notes.append("process-exited")
                else:
                    # A group-exit without an exit code is produced by detach
                    # (and by some kill paths).  Do not invent a process exit
                    # for another still-debugged inferior.
                    self._finish_context(
                        context, status="detached", reason="thread-group-exited"
                    )
                    notes.append("detached-without-exit-code")
            if context is not None and (
                self._pending_detach_context_id == context.context_id
            ):
                self._pending_detach_context_id = None
            event = self._record_response(
                response,
                stream=stream,
                context=stale_context if stale_context is not None else context,
                attached_before=before,
                attached_after=(
                    stale_context.attached
                    if stale_context is not None
                    else False
                ),
                notes=notes,
            )
            target_context = stale_context if stale_context is not None else context
            if target_context is not None and target_context.ended_event_id is None:
                target_context.ended_event_id = event.event_id
            return event

        if message == "thread-created":
            context = self._context_for_thread_creation(group_id, thread_id)
            thread: Optional[ThreadContext] = None
            if context is not None and thread_id is not None:
                thread = self._thread_context(context, thread_id, create=True)
                thread.state = "created"
            event = self._record_response(
                response,
                stream=stream,
                context=context,
                thread=thread,
                attached_before=context.attached if context is not None else None,
                attached_after=context.attached if context is not None else False,
            )
            if thread is not None and thread.created_event_id is None:
                thread.created_event_id = event.event_id
            return event

        if message == "thread-exited":
            context = self._resolve_context(response, message, payload)
            thread = None
            if context is not None and thread_id is not None:
                thread = self._thread_context(context, thread_id, create=True)
                thread.exited = True
                thread.state = "exited"
            event = self._record_response(
                response,
                stream=stream,
                context=context,
                thread=thread,
                attached_before=context.attached if context is not None else None,
                attached_after=context.attached if context is not None else False,
            )
            if thread is not None:
                thread.exited_event_id = event.event_id
            return event

        if message == "thread-selected":
            context = self._resolve_context(response, message, payload)
            thread = None
            if context is not None and thread_id is not None:
                thread = self._thread_context(context, thread_id, create=True)
                thread.state = "selected"
                self._selected_context_id = context.context_id
                self._selected_inferior_id = context.inferior_id
                frame = payload.get("frame")
                stop = self._stop_from_frame(frame, payload)
                if stop is not None:
                    thread.last_stop = stop
                    thread.last_frame = frame if isinstance(frame, dict) else None
                    context.last_stop = stop
            event = self._record_response(
                response,
                stream=stream,
                context=context,
                thread=thread,
                attached_before=context.attached if context is not None else None,
                attached_after=context.attached if context is not None else False,
            )
            return event

        if message == "running":
            context = self._resolve_context(response, message, payload)
            thread = None
            if context is not None and thread_id is not None:
                thread = self._thread_context(context, thread_id, create=True)
                thread.state = "running"
                context.status = "running"
            event = self._record_response(
                response,
                stream=stream,
                context=context,
                thread=thread,
                attached_before=context.attached if context is not None else None,
                attached_after=context.attached if context is not None else False,
            )
            return event

        if message == "stopped":
            context = self._resolve_context(response, message, payload)
            thread = None
            stop = self._stop_from_frame(payload.get("frame"), payload)
            process_exited = False
            if context is not None:
                reason = str(payload.get("reason") or "")
                if reason.startswith("exited") and context.attached:
                    context.process_exited = True
                    context.status = "exited"
                    process_exited = True
                else:
                    context.status = "stopped"
                if stop is not None:
                    context.last_stop = stop
                if thread_id is not None:
                    thread = self._thread_context(context, thread_id, create=True)
                    thread.state = "stopped"
                    if stop is not None:
                        thread.last_stop = stop
                        thread.last_frame = payload.get("frame") if isinstance(
                            payload.get("frame"), dict
                        ) else None
            event = self._record_response(
                response,
                stream=stream,
                context=context,
                thread=thread,
                attached_before=context.attached if context is not None else None,
                attached_after=context.attached if context is not None else False,
                process_exited=process_exited,
                stop=stop,
            )
            return event

        if message in ("library-loaded", "library-unloaded"):
            context = (
                self._latest_context_for_inferior(group_id)
                if group_id is not None
                else None
            )
            return self._record_response(
                response,
                stream=stream,
                context=context,
                attached_before=context.attached if context is not None else None,
                attached_after=context.attached if context is not None else False,
            )

        context = self._resolve_context(response, message, payload)
        return self._record_response(
            response,
            stream=stream,
            context=context,
            attached_before=context.attached if context is not None else None,
            attached_after=context.attached if context is not None else False,
        )

    def _observe_console(self, text: str) -> None:
        # Console text is only a hint.  The command/state machine above is
        # authoritative; this keeps a detach hint for older GDB releases that
        # omit the exit-code field from ``thread-group-exited``.
        if " detached" in text.lower() or "detached]" in text.lower():
            return

    # ------------------------------------------------------------------
    # Event construction
    # ------------------------------------------------------------------
    def _record_response(
        self,
        response: Dict[str, Any],
        stream: Optional[str] = None,
        context: Optional[AttachmentContext] = None,
        thread: Optional[ThreadContext] = None,
        command: Optional[str] = None,
        attached_before: Optional[bool] = None,
        attached_after: Optional[bool] = None,
        notes: Optional[List[str]] = None,
        process_exited: Optional[bool] = None,
        stop: Optional[StopLocation] = None,
    ) -> TraceEvent:
        self._next_event_id += 1
        message = response.get("message")
        payload = _payload(response)
        group_id = _group_id_from_payload(response, message, payload)
        thread_id = _thread_id_from_payload(response, message, payload)
        if stream is None:
            stream = response.get("stream")

        if context is not None:
            if attached_after is None:
                attached_after = context.attached
            if thread is None and thread_id is not None:
                existing = context.threads.get(str(thread_id))
                if existing is not None:
                    thread = existing
            if stop is None and payload.get("frame") is not None:
                stop = self._stop_from_frame(payload.get("frame"), payload)
        else:
            if thread_id is not None:
                candidates = self._thread_candidates(thread_id)
                if candidates:
                    thread = candidates[0]
                    context = self._contexts_by_id.get(thread.context_id)
                    if context is not None:
                        attached_after = context.attached

        if context is None and group_id is not None:
            slot = self._group_slots.get(group_id)
            if slot is not None and slot.current_context_id is not None:
                context = self._contexts_by_id.get(slot.current_context_id)

        event_id = self._next_event_id
        context_id = context.context_id if context is not None else None
        if attached_after is None and context is not None:
            attached_after = context.attached
        if attached_before is None and context is not None:
            attached_before = attached_after
        attached = attached_after

        event = TraceEvent(
            event_id=event_id,
            sequence=event_id,
            timestamp=time.time(),
            response=response,
            type=response.get("type"),
            message=message,
            payload=response.get("payload"),
            token=response.get("token") if isinstance(response.get("token"), int) else None,
            stream=stream,
            context_id=context_id,
            inferior_id=(
                context.inferior_id
                if context is not None
                else group_id
            ),
            pid=context.pid if context is not None else None,
            thread_id=str(thread_id) if thread_id is not None else None,
            thread_generation=thread.generation if thread is not None else None,
            attached=attached,
            attached_before=attached_before,
            attached_after=attached_after,
            status=context.status if context is not None else None,
            process_exited=(
                process_exited
                if process_exited is not None
                else (context.process_exited if context is not None else False)
            ),
            stop=stop,
            command=command,
            notes=list(notes or []),
            context=context,
        )
        self._events.append(event)
        self._response_index[id(response)] = event
        if context is not None:
            context.event_ids.append(event.event_id)
            context.last_event_id = event.event_id
        if thread is not None:
            thread.last_event_id = event.event_id
        self._prune_events()
        return event

    # ------------------------------------------------------------------
    # Context and thread lifecycle
    # ------------------------------------------------------------------
    def _start_context(
        self,
        group_id: Optional[str],
        pid: Optional[Any],
        command: Optional[str] = None,
        target_pid: Optional[int] = None,
        status: str = "attached",
    ) -> AttachmentContext:
        self._next_context_id += 1
        context = AttachmentContext(
            context_id=self._next_context_id,
            status=status,
            attached=True,
            inferior_id=group_id,
            pid=_as_int(pid),
            attach_command=command,
            attach_target=target_pid,
        )
        self._contexts.append(context)
        self._contexts_by_id[context.context_id] = context
        if group_id is not None:
            self._group_contexts.setdefault(group_id, []).append(context)
            slot = self._slot_for(group_id)
            slot.current_context_id = context.context_id
            if context.pid is not None:
                slot.pid = context.pid
        self._selected_context_id = context.context_id
        if group_id is not None:
            self._selected_inferior_id = group_id

        for event in self._group_added_events.pop(group_id or "", []):
            event.context_id = context.context_id
            event.inferior_id = group_id
            event.pid = context.pid
            event.attached = context.attached
            event.attached_before = False
            event.attached_after = context.attached
            event.status = context.status
            event.context = context
            if event.event_id not in context.event_ids:
                context.event_ids.append(event.event_id)
            if context.created_event_id is None:
                context.created_event_id = event.event_id

        self._prune_windows()
        return context

    def _finish_context(
        self,
        context: AttachmentContext,
        status: str,
        reason: str,
        process_exited: bool = False,
    ) -> None:
        context.attached = False
        context.status = status
        context.ended_reason = reason
        if process_exited:
            context.process_exited = True
        for thread_context in context.threads.values():
            thread_context.attached = False
        if self._selected_context_id == context.context_id:
            replacement = self._latest_active_context(exclude=context.context_id)
            self._selected_context_id = (
                replacement.context_id if replacement is not None else None
            )
            self._selected_inferior_id = (
                replacement.inferior_id if replacement is not None else None
            )

    def _thread_context(
        self, context: AttachmentContext, thread_id: Union[str, int], create: bool
    ) -> Optional[ThreadContext]:
        thread_id_str = str(thread_id)
        latest = context.threads.get(thread_id_str)
        if latest is not None and not latest.exited:
            return latest
        if not create:
            return latest

        key = (context.context_id, thread_id_str)
        generation = self._next_thread_generation.get(key, 0) + 1
        self._next_thread_generation[key] = generation
        thread_context = ThreadContext(
            thread_id=thread_id_str,
            context_id=context.context_id,
            generation=generation,
            inferior_id=context.inferior_id,
            pid=context.pid,
            attached=context.attached,
            state="created",
        )
        context.threads[thread_id_str] = thread_context
        context.thread_generations.setdefault(thread_id_str, []).append(
            thread_context
        )
        self._thread_index.setdefault(thread_id_str, []).append(thread_context)
        return thread_context

    def _thread_candidates(
        self,
        thread_id: Union[str, int],
        context_id: Optional[Union[int, str]] = None,
        inferior_id: Optional[str] = None,
    ) -> List[ThreadContext]:
        context_filter = _as_int(context_id)
        candidates: List[ThreadContext] = []
        for thread_context in self._thread_index.get(str(thread_id), []):
            owner = self._contexts_by_id.get(thread_context.context_id)
            if owner is None:
                continue
            if context_filter is not None and owner.context_id != context_filter:
                continue
            if inferior_id is not None and owner.inferior_id != inferior_id:
                continue
            candidates.append(thread_context)
        candidates.sort(
            key=lambda thread: (
                bool(
                    self._contexts_by_id.get(thread.context_id)
                    and self._contexts_by_id[thread.context_id].attached
                ),
                thread.context_id,
                thread.generation,
            ),
            reverse=True,
        )
        return candidates

    def _context_for_thread_creation(
        self, group_id: Optional[str], thread_id: Optional[str]
    ) -> Optional[AttachmentContext]:
        context: Optional[AttachmentContext] = None
        action: Optional[_PendingAction] = None
        if group_id is not None:
            context = self._latest_context_for_inferior(group_id)
            if context is not None and not context.attached:
                context = None
            if context is None:
                action = self._find_pending_action(("attach", "run"), group_id)
                if action is not None and action.context_id is not None:
                    context = self._contexts_by_id.get(action.context_id)
            if context is None:
                slot = self._group_slots.get(group_id)
                context = self._start_context(
                    group_id=group_id,
                    pid=slot.pid if slot is not None else None,
                    command=(
                        action.command
                        if action is not None and action.command is not None
                        else None
                    ),
                )
        elif thread_id is not None:
            candidates = self._thread_candidates(thread_id)
            if candidates:
                context = self._contexts_by_id.get(candidates[0].context_id)
        if context is None:
            context = self.current_context
        return context

    def _resolve_context(
        self,
        response: Dict[str, Any],
        message: Optional[str],
        payload: Dict[str, Any],
        action: Optional[_PendingAction] = None,
    ) -> Optional[AttachmentContext]:
        group_id = _group_id_from_payload(response, message, payload)
        if group_id is not None:
            context = self._latest_context_for_inferior(group_id)
            if context is not None:
                return context

        thread_id = _thread_id_from_payload(response, message, payload)
        if thread_id is not None and thread_id != "all":
            selected = (
                self._contexts_by_id.get(self._selected_context_id)
                if self._selected_context_id is not None
                else None
            )
            if selected is not None and selected.thread(thread_id) is not None:
                return selected
            candidates = self._thread_candidates(thread_id)
            if candidates:
                attached_candidates = [
                    thread
                    for thread in candidates
                    if self._contexts_by_id[thread.context_id].attached
                ]
                chosen = attached_candidates[0] if attached_candidates else candidates[0]
                return self._contexts_by_id.get(chosen.context_id)

        if action is not None and action.context_id is not None:
            context = self._contexts_by_id.get(action.context_id)
            if context is not None:
                return context

        selected = (
            self._contexts_by_id.get(self._selected_context_id)
            if self._selected_context_id is not None
            else None
        )
        if selected is not None:
            return selected

        active = [context for context in self._contexts if context.attached]
        if len(active) == 1:
            return active[0]
        return self.latest_context

    @staticmethod
    def _stop_from_frame(
        frame: Any, payload: Dict[str, Any]
    ) -> Optional[StopLocation]:
        if not isinstance(frame, dict):
            reason = payload.get("reason")
            if reason is None:
                return None
            return StopLocation(
                reason=str(reason),
                bkptno=(
                    str(payload["bkptno"])
                    if payload.get("bkptno") is not None
                    else None
                ),
                signal_name=(
                    str(payload["signal-name"])
                    if payload.get("signal-name") is not None
                    else None
                ),
                signal_meaning=(
                    str(payload["signal-meaning"])
                    if payload.get("signal-meaning") is not None
                    else None
                ),
                stopped_threads=payload.get("stopped-threads"),
            )
        return StopLocation(
            addr=str(frame["addr"]) if frame.get("addr") is not None else None,
            func=str(frame["func"]) if frame.get("func") is not None else None,
            file=str(frame["file"]) if frame.get("file") is not None else None,
            fullname=(
                str(frame["fullname"]) if frame.get("fullname") is not None else None
            ),
            line=str(frame["line"]) if frame.get("line") is not None else None,
            arch=str(frame["arch"]) if frame.get("arch") is not None else None,
            reason=(
                str(payload["reason"]) if payload.get("reason") is not None else None
            ),
            bkptno=(
                str(payload["bkptno"]) if payload.get("bkptno") is not None else None
            ),
            signal_name=(
                str(payload["signal-name"])
                if payload.get("signal-name") is not None
                else None
            ),
            signal_meaning=(
                str(payload["signal-meaning"])
                if payload.get("signal-meaning") is not None
                else None
            ),
            stopped_threads=payload.get("stopped-threads"),
            raw_frame=frame,
        )

    def _sync_result_payload(
        self, context: AttachmentContext, payload: Dict[str, Any]
    ) -> None:
        threads = payload.get("threads")
        if isinstance(threads, list):
            self._sync_threads(context, threads)
        current_thread_id = payload.get("current-thread-id")
        if current_thread_id is not None:
            thread = self._thread_context(context, str(current_thread_id), create=True)
            if thread is not None:
                thread.state = "selected"
                self._selected_context_id = context.context_id
        new_thread_id = payload.get("new-thread-id")
        if new_thread_id is not None:
            self._thread_context(context, str(new_thread_id), create=True)
        inferior = payload.get("inferior")
        if inferior is not None and context.inferior_id is None:
            context.inferior_id = str(inferior)

    def _sync_threads(
        self, context: AttachmentContext, threads: List[Any]
    ) -> None:
        for thread_payload in threads:
            if not isinstance(thread_payload, dict):
                continue
            thread_id = thread_payload.get("id")
            if thread_id is None:
                continue
            thread = self._thread_context(context, str(thread_id), create=True)
            if thread is None:
                continue
            state = thread_payload.get("state")
            if state is not None:
                thread.state = str(state)
            details = thread_payload.get("details")
            if details is not None:
                thread.state = str(details)
            if thread_payload.get("target-id") is not None:
                thread.target_id = str(thread_payload["target-id"])
            frame = thread_payload.get("frame")
            stop = self._stop_from_frame(frame, {})
            if stop is not None:
                thread.last_stop = stop
                thread.last_frame = frame if isinstance(frame, dict) else None

    # ------------------------------------------------------------------
    # Inferior/slot helpers
    # ------------------------------------------------------------------
    def _slot_for(self, group_id: str) -> _InferiorSlot:
        slot = self._group_slots.get(group_id)
        if slot is None:
            slot = _InferiorSlot(inferior_id=group_id)
            self._group_slots[group_id] = slot
        return slot

    def _latest_context_for_inferior(
        self, group_id: Optional[str]
    ) -> Optional[AttachmentContext]:
        if group_id is None:
            return None
        contexts = self._group_contexts.get(group_id, [])
        for context in reversed(contexts):
            if context.context_id in self._contexts_by_id:
                return context
        return None

    def _active_context_for_inferior(
        self, group_id: Optional[str]
    ) -> Optional[AttachmentContext]:
        if group_id is None:
            return None
        contexts = self._group_contexts.get(group_id, [])
        for context in reversed(contexts):
            if context.context_id in self._contexts_by_id and context.attached:
                return context
        return self._latest_context_for_inferior(group_id)

    def _latest_context_for_pid(self, pid: int) -> Optional[AttachmentContext]:
        for context in reversed(self._contexts):
            if context.pid == pid:
                return context
        return None

    def _latest_active_context(
        self, exclude: Optional[int] = None
    ) -> Optional[AttachmentContext]:
        for context in reversed(self._contexts):
            if context.attached and context.context_id != exclude:
                return context
        return None

    def _current_attached_context(self) -> Optional[AttachmentContext]:
        return self.current_context

    def _find_pending_action(
        self, kinds: Tuple[str, ...], group_id: Optional[str]
    ) -> Optional[_PendingAction]:
        for action in self._pending_actions:
            if action.kind not in kinds:
                continue
            if action.group_id is None or action.group_id == group_id:
                return action
        return None

    def _has_pending_kind(self, *kinds: str) -> bool:
        return any(action.kind in kinds for action in self._pending_actions)

    def _previous_detached_context(
        self, group_id: str, current_context_id: int
    ) -> Optional[AttachmentContext]:
        contexts = self._group_contexts.get(group_id, [])
        for context in reversed(contexts):
            if context.context_id >= current_context_id:
                continue
            if (
                not context.attached
                and not context.process_exited
                and context.ended_reason in ("detach", "thread-group-exited", "detached")
            ):
                return context
        return None

    def _context_for_detach_action(
        self, action: _PendingAction
    ) -> Optional[AttachmentContext]:
        if action.context_id is not None:
            context = self._contexts_by_id.get(action.context_id)
            if context is not None:
                return context
        if action.target_inferior is not None:
            return self._active_context_for_inferior(action.target_inferior)
        if action.target_pid is not None:
            context = self._latest_context_for_pid(action.target_pid)
            if context is not None:
                return context
        if action.group_id is not None:
            return self._latest_context_for_inferior(action.group_id)
        return self.current_context

    def _select_inferior(self, target: Optional[str]) -> None:
        if target is None:
            process = self.current_context
            if process is not None:
                self._selected_context_id = process.context_id
                self._selected_inferior_id = process.inferior_id
            return
        self._selected_inferior_id = target
        context = self._active_context_for_inferior(target)
        self._selected_context_id = (
            context.context_id if context is not None else None
        )

    def _remove_inferior(self, target: Optional[str]) -> None:
        if target is None:
            return
        for context in self._group_contexts.get(target, []):
            if context.attached:
                self._finish_context(context, status="removed", reason="remove-inferior")
        slot = self._group_slots.get(target)
        if slot is not None:
            slot.current_context_id = None

    @staticmethod
    def _error_message(payload: Dict[str, Any]) -> str:
        message = payload.get("msg")
        if message is None:
            return str(payload)
        return str(message)

    # ------------------------------------------------------------------
    # Retention
    # ------------------------------------------------------------------
    def _prune_windows(self) -> None:
        if self.max_windows is None:
            return
        limit = max(0, int(self.max_windows))
        while limit >= 0 and len(self._contexts) > limit:
            if limit == 0:
                while self._contexts:
                    self._remove_context(self._contexts[0])
                break
            self._remove_context(self._contexts[0])

    def _remove_context(self, context: AttachmentContext) -> None:
        if context.context_id not in self._contexts_by_id:
            return
        removed_event_ids = set(context.event_ids)
        self._contexts.remove(context)
        self._contexts_by_id.pop(context.context_id, None)
        group_contexts = self._group_contexts.get(context.inferior_id or "")
        if group_contexts is not None and context in group_contexts:
            group_contexts.remove(context)
        slot = self._group_slots.get(context.inferior_id or "")
        if slot is not None and slot.current_context_id == context.context_id:
            slot.current_context_id = None

        for thread_context in list(context.thread_generations.values()):
            for item in thread_context:
                self._thread_index[str(item.thread_id)] = [
                    thread
                    for thread in self._thread_index.get(str(item.thread_id), [])
                    if thread is not item
                ]
                self._next_thread_generation.pop(
                    (context.context_id, str(item.thread_id)), None
                )

        kept_events: List[TraceEvent] = []
        for event in self._events:
            if event.context_id == context.context_id or event.event_id in removed_event_ids:
                self._response_index.pop(id(event.response), None)
            else:
                kept_events.append(event)
        self._events = kept_events
        for group_id, events in list(self._group_added_events.items()):
            remaining = [
                event
                for event in events
                if event.event_id not in removed_event_ids
                and event.context_id != context.context_id
            ]
            if remaining:
                self._group_added_events[group_id] = remaining
            else:
                self._group_added_events.pop(group_id, None)
        if self._selected_context_id == context.context_id:
            replacement = self._latest_active_context()
            self._selected_context_id = (
                replacement.context_id if replacement is not None else None
            )
            self._selected_inferior_id = (
                replacement.inferior_id if replacement is not None else None
            )
        group_id = context.inferior_id
        if (
            group_id is not None
            and not self._group_contexts.get(group_id)
            and group_id not in self._group_added_events
            and self._selected_inferior_id != group_id
        ):
            self._group_contexts.pop(group_id, None)
            self._group_slots.pop(group_id, None)

    def _prune_events(self) -> None:
        if self.max_events is None:
            return
        limit = max(0, int(self.max_events))
        excess = len(self._events) - limit
        if excess <= 0:
            return
        dropped = self._events[:excess]
        self._events = self._events[excess:]
        for event in dropped:
            self._response_index.pop(id(event.response), None)
        keep_ids = {event.event_id for event in self._events}
        for context in self._contexts:
            context.event_ids = [
                event_id for event_id in context.event_ids if event_id in keep_ids
            ]


# Descriptive aliases for callers which prefer one of these spellings.
EventContext = TraceEvent
EventRecord = TraceEvent
TraceRecord = TraceEvent
RunContext = AttachmentContext
InferiorContext = AttachmentContext
MiContext = MiTraceRecorder
MiContextTracker = MiTraceRecorder
AttachmentTracker = MiTraceRecorder
MiTrace = MiTraceRecorder
TraceRecorder = MiTraceRecorder
