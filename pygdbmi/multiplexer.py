"""Token-routed MI requests with a preserved global event stream.

The classic :class:`pygdbmi.IoManager` API reads one batch of MI records and
returns every record to the caller.  That is convenient for a single consumer,
but it makes a shared GDB session ambiguous when a synchronous result is
interleaved with asynchronous ``*running``, ``*stopped``, thread-exit,
console, or target-output records.

This module adds a small routing layer above parsed MI records:

* every request is written with a unique MI token;
* a terminal result record completes exactly the request with that token;
* all other records are kept in one FIFO event stream in observed order;
* a monotonic sequence and an inferred run-round identifier are attached to
  every record.

The transport-independent :class:`MIRouter` is useful for tests and custom MI
sources.  :class:`MIDispatcher` adds a background reader for a
:class:`pygdbmi.GdbController` or :class:`pygdbmi.IoManager`.
"""

from __future__ import annotations

import itertools
import logging
import queue
import threading
import time
from collections import deque
from dataclasses import dataclass, field
from typing import (
    Any,
    Callable,
    Deque,
    Dict,
    Iterable,
    List,
    Optional,
    Sequence,
    Set,
    Union,
)

from pygdbmi.constants import DEFAULT_GDB_TIMEOUT_SEC, GdbTimeoutError


logger = logging.getLogger(__name__)


__all__ = [
    "MIEvent",
    "MIRequest",
    "RunRound",
    "MIRouter",
    "MIDispatcher",
    "MIDispatchError",
    "MIRequestCapacityError",
    "MIEventCapacityError",
    "MIRequestTimeoutError",
    "MIEventTimeoutError",
    "MIDispatcherClosedError",
    "MIResponseRouter",
    "MIRequestRouter",
    "MIMultiplexer",
    "GdbMIDispatcher",
    "ThreadedMIDispatcher",
    "MIResponseDispatcher",
    "MIEventDispatcher",
    "GdbMIEventRouter",
]


class MIDispatchError(RuntimeError):
    """Base class for MI multiplexing failures."""


class MIRequestCapacityError(MIDispatchError):
    """Raised when the number of unfinished requests reaches its limit."""

    def __init__(
        self, limit: int, pending: int, command: Optional[str] = None
    ) -> None:
        self.limit = limit
        self.pending = pending
        self.command = command
        message = (
            "MI request capacity exceeded: "
            f"{pending} unfinished request(s) at limit {limit}"
        )
        if command is not None:
            message += f" while submitting {command!r}"
        super().__init__(message)


class MIEventCapacityError(MIDispatchError, queue.Full):
    """Raised when a bounded pending-event queue cannot accept another event."""

    def __init__(
        self, limit: int, pending: int, event: Optional["MIEvent"] = None
    ) -> None:
        self.limit = limit
        self.pending = pending
        self.event = event
        super().__init__(
            "MI event capacity exceeded: "
            f"{pending} pending event(s) at limit {limit}"
        )


class MIRequestTimeoutError(GdbTimeoutError):
    """Raised when a routed request does not complete before its timeout."""

    def __init__(self, request: "MIRequest") -> None:
        self.request = request
        super().__init__(
            f"MI request {request.id} (token={request.token}) did not receive "
            "a terminal result within its timeout"
        )


class MIEventTimeoutError(GdbTimeoutError):
    """Raised when no global MI event arrives before the event wait timeout."""


class MIDispatcherClosedError(MIDispatchError):
    """Raised when the dispatcher or router has already been closed."""


class MIEvent(dict):
    """A parsed MI record with routing and observed-order metadata.

    The dictionary contains exactly the parsed record (plus ``stream`` when
    supplied by :class:`pygdbmi.IoManager`).  Routing metadata is stored as
    attributes so the event still compares equal to an ordinary parsed record.
    """

    def __init__(
        self,
        record: Dict[str, Any],
        *,
        sequence: int,
        round_id: Optional[int] = None,
        kind: Optional[str] = None,
        token: Optional[int] = None,
        late: bool = False,
        unrouted: bool = False,
        duplicate: bool = False,
        request_id: Optional[str] = None,
    ) -> None:
        super().__init__(record)
        self.sequence = sequence
        self.round_id = round_id
        self.kind = kind or record.get("type")
        self.token = token if token is not None else record.get("token")
        self.late = late
        self.unrouted = unrouted
        self.duplicate = duplicate
        self.request_id = request_id
        self.observed_at = time.monotonic()

    @property
    def message(self) -> Optional[str]:
        return self.get("message")

    @property
    def payload(self) -> Any:
        return self.get("payload")

    @property
    def stream(self) -> Optional[str]:
        return self.get("stream")

    @property
    def record_type(self) -> Optional[str]:
        return self.get("type")

    @property
    def type(self) -> Optional[str]:
        return self.get("type")

    def as_dict(self) -> Dict[str, Any]:
        """Return a plain parsed MI record without routing attributes."""
        return dict(self)

    def __repr__(self) -> str:
        return (
            "MIEvent(sequence={0}, round_id={1}, kind={2!r}, message={3!r}, "
            "token={4!r}, late={5})".format(
                self.sequence,
                self.round_id,
                self.kind,
                self.get("message"),
                self.token,
                self.late,
            )
        )


class MIRequest:
    """One tokenized MI command and its terminal result."""

    def __init__(
        self,
        router: "MIRouter",
        token: int,
        command: str,
        request_id: Optional[str] = None,
        metadata: Optional[Dict[str, Any]] = None,
    ) -> None:
        self.router = router
        self.token = token
        self.command = command
        self.id = request_id or f"mi-request-{token}"
        self.metadata: Dict[str, Any] = dict(metadata or {})
        self.sent_command = f"{token}{command}"
        self.created_at = time.monotonic()
        self.status = "pending"
        self.timed_out = False
        self.late = False
        self.response: Optional[MIEvent] = None
        self.error: Optional[BaseException] = None
        self._terminal = threading.Event()
        self._lock = threading.Lock()

    @property
    def done(self) -> bool:
        return self._terminal.is_set()

    def wait(
        self,
        timeout: Optional[float] = None,
        raise_on_timeout: bool = True,
    ) -> Optional[MIEvent]:
        """Wait for the terminal result of this request.

        A caller timeout only changes the caller's wait state.  The token stays
        registered, so a result arriving later is marked ``late`` and is still
        delivered to this request rather than to a newer command.
        """
        if self._terminal.wait(timeout):
            if self.error is not None:
                raise self.error
            return self.response

        with self._lock:
            if self._terminal.is_set():
                if self.error is not None:
                    raise self.error
                return self.response
            if self.status == "pending":
                self.status = "timed_out"
                self.timed_out = True

        if raise_on_timeout:
            raise MIRequestTimeoutError(self)
        return None

    def result(
        self,
        timeout: Optional[float] = None,
        raise_on_timeout: bool = True,
    ) -> Optional[MIEvent]:
        """Alias for :meth:`wait`."""
        return self.wait(timeout, raise_on_timeout=raise_on_timeout)

    def get(
        self,
        timeout: Optional[float] = None,
        raise_on_timeout: bool = True,
    ) -> Optional[MIEvent]:
        """Alias for :meth:`wait`."""
        return self.wait(timeout, raise_on_timeout=raise_on_timeout)

    def cancel(self) -> None:
        """Stop waiting for this request and release its request capacity."""
        self.router.cancel_request(self.token)

    def _complete(
        self,
        response: Optional[MIEvent] = None,
        *,
        error: Optional[BaseException] = None,
        late: bool = False,
    ) -> None:
        with self._lock:
            if self._terminal.is_set():
                return
            self.response = response
            self.error = error
            self.late = late or bool(getattr(response, "late", False))
            if error is not None:
                self.status = "failed"
            elif self.late:
                self.status = "late"
            else:
                self.status = "completed"
            self._terminal.set()

    def __repr__(self) -> str:
        return (
            f"MIRequest(id={self.id!r}, token={self.token}, "
            f"command={self.command!r}, status={self.status!r})"
        )


@dataclass
class RunRound:
    """A run/continue episode, grouped from observed running and stop records."""

    round_id: int
    sequence: int
    running_events: List[MIEvent] = field(default_factory=list)
    command_tokens: List[int] = field(default_factory=list)
    thread_ids: List[str] = field(default_factory=list)
    stopped_event: Optional[MIEvent] = None
    closed: bool = False
    metadata: Dict[str, Any] = field(default_factory=dict)

    @property
    def thread_id(self) -> Optional[str]:
        return self.thread_ids[0] if self.thread_ids else None

    def as_dict(self) -> Dict[str, Any]:
        payload = (
            self.stopped_event.get("payload")
            if self.stopped_event is not None
            else None
        )
        reason = payload.get("reason") if isinstance(payload, dict) else None
        return {
            "round_id": self.round_id,
            "opened_sequence": self.sequence,
            "closed": self.closed,
            "thread_ids": list(self.thread_ids),
            "command_tokens": list(self.command_tokens),
            "running_sequences": [
                event.sequence for event in self.running_events
            ],
            "stopped_sequence": (
                self.stopped_event.sequence
                if self.stopped_event is not None
                else None
            ),
            "stop_reason": reason,
        }


class MIRouter:
    """Route parsed MI records without owning a GDB subprocess or reader."""

    def __init__(
        self,
        *,
        max_pending_requests: Optional[int] = None,
        max_pending_events: Optional[int] = None,
        max_journal_records: Optional[int] = None,
        max_tracked_requests: Optional[int] = None,
        token_start: int = 1,
        max_requests: Optional[int] = None,
        max_outstanding_requests: Optional[int] = None,
        max_events: Optional[int] = None,
        max_event_queue_size: Optional[int] = None,
    ) -> None:
        max_pending_requests = _first_not_none(
            max_pending_requests,
            max_requests,
            max_outstanding_requests,
            128,
        )
        max_pending_events = _first_not_none(
            max_pending_events,
            max_events,
            max_event_queue_size,
            1024,
        )
        if max_pending_requests <= 0:
            raise ValueError("max_pending_requests must be positive")
        if max_pending_events <= 0:
            raise ValueError("max_pending_events must be positive")
        if max_tracked_requests is not None and max_tracked_requests <= 0:
            raise ValueError("max_tracked_requests must be positive")
        if token_start < 1:
            raise ValueError("token_start must be at least 1")

        self.max_pending_requests = max_pending_requests
        self.max_pending_events = max_pending_events
        self.max_journal_records = max_journal_records
        self.max_tracked_requests = max_tracked_requests

        self._requests: Dict[int, MIRequest] = {}
        self._active_tokens: Set[int] = set()
        self._completed_order: Deque[int] = deque()
        self._event_queue: "queue.Queue[MIEvent]" = queue.Queue(
            maxsize=max_pending_events
        )
        self._journal: Deque[MIEvent] = deque(maxlen=max_journal_records)
        self._late_responses: Deque[MIEvent] = deque()
        self._late_condition = threading.Condition()

        self._lock = threading.RLock()
        self._route_lock = threading.RLock()
        self._write_lock = threading.RLock()
        self._closed = False
        self._sequence = 0
        self._token_counter = itertools.count(token_start)
        self._round_counter = 0
        self._rounds: Dict[int, RunRound] = {}
        self._current_round_id: Optional[int] = None
        self._last_round_id: Optional[int] = None
        self._last_stopped_thread_id: Optional[str] = None

    @property
    def event_queue(self) -> "queue.Queue[MIEvent]":
        return self._event_queue

    @property
    def pending_request_count(self) -> int:
        with self._lock:
            return len(self._active_tokens)

    @property
    def pending_event_count(self) -> int:
        return self._event_queue.qsize()

    @property
    def pending_requests(self) -> int:
        """Alias for :attr:`pending_request_count`."""
        return self.pending_request_count

    @property
    def pending_events(self) -> int:
        """Alias for :attr:`pending_event_count`."""
        return self.pending_event_count

    @property
    def request_count(self) -> int:
        with self._lock:
            return len(self._requests)

    @property
    def closed(self) -> bool:
        return self._closed

    def capacity_snapshot(self) -> Dict[str, int]:
        """Return current usage of both bounded queues.

        Completed answers stay attached to their :class:`MIRequest` handles;
        they no longer occupy the unfinished-request budget.
        """
        with self._lock:
            active_requests = len(self._active_tokens)
            total_requests = len(self._requests)
        return {
            "max_pending_requests": self.max_pending_requests,
            "pending_requests": active_requests,
            "tracked_requests": total_requests,
            "max_pending_events": self.max_pending_events,
            "pending_events": self._event_queue.qsize(),
        }

    def get_request(self, token: int) -> Optional[MIRequest]:
        with self._lock:
            return self._requests.get(int(token))

    def get_response(
        self,
        token: int,
        timeout: Optional[float] = None,
        raise_on_timeout: bool = True,
    ) -> Optional[MIEvent]:
        request = self.get_request(token)
        if request is None:
            raise KeyError(f"unknown MI request token {token}")
        return request.wait(timeout, raise_on_timeout=raise_on_timeout)

    def submit(
        self,
        command: str,
        *,
        token: Optional[int] = None,
        request_id: Optional[str] = None,
        metadata: Optional[Dict[str, Any]] = None,
    ) -> MIRequest:
        """Register and send one tokenized MI command.

        The returned handle is owned by the calling consumer and is safe to
        wait on while other consumers submit or route requests.
        """
        if not isinstance(command, str) or not command.strip():
            raise TypeError("MI command must be a non-empty string")
        command = command.strip()
        if command.startswith("\n") or "\n" in command:
            raise ValueError("one MI request must contain exactly one command")

        with self._lock:
            if self._closed:
                raise MIDispatcherClosedError("MI router is closed")
            if token is None:
                while True:
                    token = next(self._token_counter)
                    if token not in self._requests:
                        break
            token = int(token)
            if token <= 0:
                raise ValueError("MI token must be a positive integer")
            if token in self._requests:
                raise ValueError(f"MI token {token} is already in use")
            if len(self._active_tokens) >= self.max_pending_requests:
                raise MIRequestCapacityError(
                    self.max_pending_requests,
                    len(self._active_tokens),
                    command,
                )

            request = MIRequest(self, token, command, request_id, metadata)
            self._requests[token] = request
            self._active_tokens.add(token)
            self._evict_completed_requests_locked()

        try:
            with self._write_lock:
                self._write_command(request)
        except BaseException:
            with self._lock:
                self._active_tokens.discard(token)
                self._requests.pop(token, None)
            raise

        return request

    send = submit
    send_command = submit
    request_async = submit

    def execute(
        self,
        command: str,
        timeout: float = DEFAULT_GDB_TIMEOUT_SEC,
        raise_on_timeout: bool = True,
        **submit_kwargs: Any,
    ) -> Optional[MIEvent]:
        """Submit one command and wait for its terminal result.

        This is the single-request calling style.  It still goes through token
        routing, so asynchronous records remain in the global event stream.
        """
        request = self.submit(command, **submit_kwargs)
        return request.wait(timeout, raise_on_timeout=raise_on_timeout)

    call = execute
    query = execute
    run_command = execute
    request = execute  # type: ignore[assignment]

    def submit_batch(
        self,
        commands: Sequence[str],
        *,
        request_ids: Optional[Sequence[str]] = None,
        metadata: Optional[Dict[str, Any]] = None,
    ) -> List[MIRequest]:
        """Submit several commands as one contiguous write group."""
        commands = list(commands)
        if not commands:
            raise ValueError("at least one MI command is required")
        if request_ids is not None and len(request_ids) != len(commands):
            raise ValueError("request_ids must have the same length as commands")

        requests: List[MIRequest] = []
        with self._write_lock:
            for index, command in enumerate(commands):
                request_id = request_ids[index] if request_ids is not None else None
                requests.append(
                    self.submit(
                        command,
                        request_id=request_id,
                        metadata=metadata,
                    )
                )
        return requests

    @staticmethod
    def wait_requests(
        requests: Sequence[MIRequest],
        timeout: Optional[float] = None,
        raise_on_timeout: bool = True,
    ) -> List[Optional[MIEvent]]:
        """Wait for every request using one shared deadline."""
        deadline = None if timeout is None else time.monotonic() + timeout
        results: List[Optional[MIEvent]] = []
        for request in requests:
            remaining = None
            if deadline is not None:
                remaining = max(0.0, deadline - time.monotonic())
            results.append(
                request.wait(remaining, raise_on_timeout=raise_on_timeout)
            )
        return results

    def _write_command(self, request: MIRequest) -> None:
        """Write one command.  The pure router has no transport."""
        return None

    def route_batch(
        self,
        records: Sequence[Dict[str, Any]],
        *,
        block_events: bool = False,
        event_timeout: Optional[float] = None,
    ) -> List[MIEvent]:
        """Route a batch of parsed MI records in their supplied order."""
        return [
            self.route_record(
                record,
                block_events=block_events,
                event_timeout=event_timeout,
            )
            for record in records
        ]

    dispatch = route_batch
    handle_batch = route_batch
    process_records = route_batch

    def route_record(
        self,
        record: Dict[str, Any],
        *,
        block_events: bool = False,
        event_timeout: Optional[float] = None,
    ) -> MIEvent:
        """Route one parsed MI record.

        Result records with a known token complete the matching request.  Every
        other record is annotated and appended to the global FIFO event stream.
        """
        if not isinstance(record, dict):
            raise TypeError("MI record must be a dictionary")

        with self._route_lock:
            with self._lock:
                self._sequence += 1
                sequence = self._sequence
                token = _coerce_token(record.get("token"))
                request = (
                    self._requests.get(token) if token is not None else None
                )
                is_result = record.get("type") == "result"

                if is_result and request is not None and not request.done:
                    late = request.status == "timed_out"
                    event = MIEvent(
                        record,
                        sequence=sequence,
                        kind="result",
                        token=token,
                        late=late,
                        request_id=request.id,
                    )
                    self._annotate_round(event)
                    self._journal.append(event)
                    self._active_tokens.discard(token)
                    request._complete(event, late=late)
                    if self.max_tracked_requests is not None:
                        self._completed_order.append(token)
                        self._evict_completed_requests_locked()
                    if late:
                        with self._late_condition:
                            self._late_responses.append(event)
                            self._late_condition.notify_all()
                    return event

                event = MIEvent(
                    record,
                    sequence=sequence,
                    kind=record.get("type"),
                    token=token,
                    unrouted=is_result and request is None,
                    duplicate=(
                        is_result and request is not None and request.done
                    ),
                    request_id=request.id if request is not None else None,
                )
                self._annotate_round(event)
                self._journal.append(event)

            self._publish_event(
                event,
                block=block_events,
                timeout=event_timeout,
            )
            return event

    dispatch_record = route_record

    def _publish_event(
        self,
        event: MIEvent,
        *,
        block: bool,
        timeout: Optional[float],
    ) -> None:
        try:
            self._event_queue.put_nowait(event)
            return
        except queue.Full:
            if not block:
                raise MIEventCapacityError(
                    self.max_pending_events,
                    self._event_queue.qsize(),
                    event,
                )

        try:
            self._event_queue.put(event, timeout=timeout)
        except queue.Full as exc:
            raise MIEventCapacityError(
                self.max_pending_events,
                self._event_queue.qsize(),
                event,
            ) from exc

    def get_event(
        self,
        timeout: Optional[float] = None,
        raise_on_timeout: bool = True,
    ) -> Optional[MIEvent]:
        """Get the oldest global event, blocking by default."""
        try:
            return self._event_queue.get(timeout=timeout)
        except queue.Empty:
            if raise_on_timeout:
                raise MIEventTimeoutError(
                    f"No MI event available after {timeout} seconds"
                ) from None
            return None

    def poll_event(self) -> Optional[MIEvent]:
        """Return the oldest event without blocking, or ``None``."""
        try:
            return self._event_queue.get_nowait()
        except queue.Empty:
            return None

    def drain_events(self, max_count: Optional[int] = None) -> List[MIEvent]:
        """Remove and return all currently pending events in FIFO order."""
        events: List[MIEvent] = []
        while max_count is None or len(events) < max_count:
            event = self.poll_event()
            if event is None:
                break
            events.append(event)
        return events

    def iter_events(
        self,
        timeout: Optional[float] = None,
        raise_on_timeout: bool = False,
    ) -> Iterable[MIEvent]:
        """Yield global events until no event is currently available."""
        while True:
            event = self.get_event(
                timeout=timeout,
                raise_on_timeout=raise_on_timeout,
            )
            if event is None:
                return
            yield event

    def next_event(
        self,
        timeout: Optional[float] = None,
        raise_on_timeout: bool = True,
    ) -> Optional[MIEvent]:
        return self.get_event(timeout, raise_on_timeout)

    def get_late_response(
        self,
        timeout: Optional[float] = None,
        raise_on_timeout: bool = True,
    ) -> Optional[MIEvent]:
        """Return a terminal record that arrived after its request timed out."""
        deadline = None if timeout is None else time.monotonic() + timeout
        with self._late_condition:
            while not self._late_responses:
                remaining = None
                if deadline is not None:
                    remaining = deadline - time.monotonic()
                    if remaining <= 0:
                        break
                self._late_condition.wait(remaining)
            if self._late_responses:
                return self._late_responses.popleft()
        if raise_on_timeout:
            raise MIEventTimeoutError("No late MI response is available")
        return None

    def drain_late_responses(self) -> List[MIEvent]:
        with self._late_condition:
            responses = list(self._late_responses)
            self._late_responses.clear()
            return responses

    @property
    def journal(self) -> List[MIEvent]:
        """Return all records observed by this router in ingestion order."""
        with self._lock:
            return list(self._journal)

    def get_round(self, round_id: int) -> Optional[RunRound]:
        with self._lock:
            return self._rounds.get(int(round_id))

    @property
    def rounds(self) -> Dict[int, RunRound]:
        with self._lock:
            return dict(self._rounds)

    def _new_round(self, sequence: int) -> int:
        self._round_counter += 1
        round_id = self._round_counter
        self._rounds[round_id] = RunRound(
            round_id=round_id, sequence=sequence
        )
        return round_id

    def _annotate_round(self, event: MIEvent) -> None:
        message = event.get("message")
        record_type = event.get("type")
        payload = event.get("payload")
        payload_dict = payload if isinstance(payload, dict) else {}

        if message == "running" and record_type in ("result", "notify"):
            round_id = self._current_round_id
            if (
                round_id is None
                or self._rounds.get(round_id) is None
                or self._rounds[round_id].closed
            ):
                round_id = self._new_round(event.sequence)
                self._current_round_id = round_id
            event.round_id = round_id
            run_round = self._rounds[round_id]
            if record_type == "result":
                if (
                    event.token is not None
                    and event.token not in run_round.command_tokens
                ):
                    run_round.command_tokens.append(event.token)
            else:
                run_round.running_events.append(event)
                thread_id = payload_dict.get("thread-id")
                if thread_id is not None:
                    thread_text = str(thread_id)
                    if thread_text not in run_round.thread_ids:
                        run_round.thread_ids.append(thread_text)
            return

        if message == "stopped" and record_type == "notify":
            round_id = self._current_round_id
            if round_id is None:
                round_id = self._new_round(event.sequence)
                self._current_round_id = round_id
            event.round_id = round_id
            run_round = self._rounds[round_id]
            run_round.stopped_event = event
            run_round.closed = True
            thread_id = payload_dict.get("thread-id")
            if thread_id is not None and str(thread_id) not in run_round.thread_ids:
                run_round.thread_ids.append(str(thread_id))
            if thread_id is not None:
                self._last_stopped_thread_id = str(thread_id)
            reason = payload_dict.get("reason")
            if reason is not None:
                run_round.metadata["stop_reason"] = str(reason)
            self._last_round_id = round_id
            self._current_round_id = None
            return

        if self._current_round_id is not None:
            event.round_id = self._current_round_id
            return
        if record_type == "notify" and message in {
            "thread-created",
            "thread-exited",
            "thread-group-created",
            "thread-group-exited",
            "library-loaded",
            "library-unloaded",
            "breakpoint-created",
            "breakpoint-modified",
            "breakpoint-deleted",
        }:
            event.round_id = self._last_round_id

    def cancel_request(self, token: int) -> Optional[MIRequest]:
        """Abandon one unfinished request and free its capacity slot."""
        with self._lock:
            request = self._requests.get(int(token))
            if request is None or request.done:
                return request
            self._active_tokens.discard(request.token)
        request._complete(
            error=MIDispatchError(f"MI request token {token} was cancelled")
        )
        with self._lock:
            if (
                self.max_tracked_requests is not None
                and request.token in self._requests
            ):
                self._completed_order.append(request.token)
                self._evict_completed_requests_locked()
        return request

    discard_request = cancel_request

    def _evict_completed_requests_locked(self) -> None:
        if self.max_tracked_requests is None:
            return
        while (
            len(self._requests) > self.max_tracked_requests
            and self._completed_order
        ):
            old_token = self._completed_order.popleft()
            old_request = self._requests.get(old_token)
            if old_request is not None and old_request.done:
                self._requests.pop(old_token, None)

    def close(self) -> None:
        """Fail requests still waiting and mark the router closed."""
        with self._lock:
            self._closed = True
            pending_requests = [
                self._requests[token] for token in list(self._active_tokens)
            ]
            self._active_tokens.clear()

        error = MIDispatcherClosedError("MI router was closed")
        for request in pending_requests:
            request._complete(error=error)


class MIDispatcher(MIRouter):
    """Background-reader adapter for :class:`pygdbmi.GdbController`.

    The reader thread is the only reader of the MI pipes, which prevents two
    synchronous callers from splitting the same batch of records.  The router
    remains usable with a custom ``reader``/``writer`` pair or with direct
    :meth:`route_record` calls.
    """

    def __init__(
        self,
        controller: Any = None,
        *,
        io_manager: Any = None,
        reader: Optional[Callable[[float], Sequence[Dict[str, Any]]]] = None,
        writer: Optional[Callable[[str], None]] = None,
        max_pending_requests: Optional[int] = None,
        max_pending_events: Optional[int] = None,
        max_journal_records: Optional[int] = None,
        max_tracked_requests: Optional[int] = None,
        poll_interval: float = 0.02,
        start_reader: bool = True,
        thread_name: str = "pygdbmi-mi-reader",
        daemon: bool = True,
        max_requests: Optional[int] = None,
        max_outstanding_requests: Optional[int] = None,
        max_events: Optional[int] = None,
        max_event_queue_size: Optional[int] = None,
    ) -> None:
        super().__init__(
            max_pending_requests=max_pending_requests,
            max_pending_events=max_pending_events,
            max_journal_records=max_journal_records,
            max_tracked_requests=max_tracked_requests,
            max_requests=max_requests,
            max_outstanding_requests=max_outstanding_requests,
            max_events=max_events,
            max_event_queue_size=max_event_queue_size,
        )

        self.controller = controller
        self.io_manager = io_manager or getattr(controller, "io_manager", None)
        self._custom_reader = reader
        self._custom_writer = writer
        self.poll_interval = max(0.0, float(poll_interval))
        self.thread_name = thread_name
        self.daemon = daemon
        self.reader_error: Optional[BaseException] = None

        self._stop_event = threading.Event()
        self._reader_thread: Optional[threading.Thread] = None
        self._register_names: Optional[List[str]] = None
        if controller is not None and hasattr(controller, "_mi_dispatcher"):
            controller._mi_dispatcher = self

        if start_reader:
            self.start()

    @property
    def is_running(self) -> bool:
        return (
            self._reader_thread is not None
            and self._reader_thread.is_alive()
            and not self._stop_event.is_set()
        )

    def start(self) -> None:
        if self.is_running:
            return
        if self._custom_reader is None and self.io_manager is None:
            raise MIDispatchError(
                "MIDispatcher needs a controller/io_manager or a custom reader"
            )
        self._stop_event.clear()
        self.reader_error = None
        self._reader_thread = threading.Thread(
            target=self._reader_loop,
            name=self.thread_name,
            daemon=self.daemon,
        )
        self._reader_thread.start()

    def stop_reader(self, timeout: float = 1.0) -> None:
        self._stop_event.set()
        thread = self._reader_thread
        if thread is not None and thread is not threading.current_thread():
            thread.join(timeout=timeout)

    def close(
        self,
        timeout: float = 1.0,
        close_controller: bool = False,
    ) -> None:
        self.stop_reader(timeout=timeout)
        super().close()
        if (
            close_controller
            and self.controller is not None
            and hasattr(self.controller, "exit")
        ):
            self.controller.exit()

    def __enter__(self) -> "MIDispatcher":
        self.start()
        return self

    def __exit__(self, exc_type: Any, exc: Any, traceback: Any) -> None:
        self.close()

    def _write_command(self, request: MIRequest) -> None:
        line = request.sent_command
        if self._custom_writer is not None:
            self._custom_writer(line)
            return

        if self.io_manager is not None and hasattr(self.io_manager, "stdin"):
            stdin = self.io_manager.stdin
            payload = line.encode("utf-8")
            if not payload.endswith(b"\n"):
                payload += b"\n"
            stdin.write(payload)
            stdin.flush()
            return

        process = getattr(self.controller, "gdb_process", None)
        if process is not None and process.stdin is not None:
            payload = line.encode("utf-8") + b"\n"
            process.stdin.write(payload)
            process.stdin.flush()
            return

        raise MIDispatchError("MIDispatcher has no writable MI channel")

    def _read_records(self) -> Sequence[Dict[str, Any]]:
        if self._custom_reader is not None:
            records = self._custom_reader(self.poll_interval)
            if isinstance(records, dict):
                return [records]
            return list(records or [])

        if self.io_manager is not None:
            return self.io_manager.get_gdb_response(
                timeout_sec=self.poll_interval,
                raise_error_on_timeout=False,
            )

        raise MIDispatchError("MIDispatcher has no readable MI channel")

    def _reader_loop(self) -> None:
        while not self._stop_event.is_set():
            try:
                records = self._read_records()
            except Exception as exc:  # noqa: BLE001 - reader must record failures
                if self._stop_event.is_set():
                    return
                self.reader_error = exc
                logger.exception("MI dispatcher reader failed")
                with self._lock:
                    failed_requests = [
                        self._requests[token]
                        for token in list(self._active_tokens)
                    ]
                    self._active_tokens.clear()
                failure = MIDispatchError(f"MI reader failed: {exc}")
                for request in failed_requests:
                    request._complete(error=failure)
                self._stop_event.set()
                return

            if records:
                for record in records:
                    try:
                        self.route_record(record, block_events=True)
                    except Exception:  # noqa: BLE001 - keep draining the pipe
                        logger.exception("Failed to route MI record: %r", record)
            else:
                self._stop_event.wait(min(self.poll_interval, 0.01))

    def register_name_map(
        self,
        timeout: float = DEFAULT_GDB_TIMEOUT_SEC,
        *,
        force: bool = False,
    ) -> List[str]:
        """Return GDB's register-name list for the stopped architecture."""
        if self._register_names is not None and not force:
            return list(self._register_names)

        event = self.execute("-data-list-register-names", timeout=timeout)
        if event is None:
            raise MIRequestTimeoutError(
                MIRequest(self, -1, "-data-list-register-names")
            )
        payload = event.get("payload")
        names = payload.get("register-names") if isinstance(payload, dict) else None
        if not isinstance(names, list):
            raise MIDispatchError("GDB did not return a register-name list")
        self._register_names = [str(name) for name in names]
        return list(self._register_names)

    def resolve_register_indices(
        self, registers: Sequence[Union[int, str]]
    ) -> List[int]:
        """Resolve register names or numbers to GDB register indices."""
        names: Optional[List[str]] = None
        indices: List[int] = []
        aliases = {
            "pc": ("rip", "eip", "pc"),
            "sp": ("rsp", "esp", "sp"),
            "fp": ("rbp", "ebp", "fp"),
            "ra": ("lr", "ra"),
        }
        for register in registers:
            if isinstance(register, int):
                indices.append(register)
            elif isinstance(register, str) and register.isdigit():
                indices.append(int(register))
            else:
                if names is None:
                    names = self.register_name_map()
                requested = str(register).lstrip("$")
                candidates = (requested, *aliases.get(requested.lower(), ()))
                index = next(
                    (
                        names.index(candidate)
                        for candidate in candidates
                        if candidate in names
                    ),
                    None,
                )
                if index is None:
                    raise MIDispatchError(
                        f"Unknown GDB register {register!r}; available names "
                        f"include {[name for name in names if name][:24]}"
                    )
                indices.append(index)
        return indices

    def read_registers(
        self,
        thread_id: Optional[Union[int, str]] = None,
        registers: Optional[Sequence[Union[int, str]]] = None,
        *,
        timeout: float = DEFAULT_GDB_TIMEOUT_SEC,
        pin_thread: bool = True,
    ) -> MIEvent:
        """Read registers for an explicitly selected GDB thread.

        ``-data-list-register-values`` reads GDB's current thread.  Without an
        explicit selection the answer depends on whichever thread GDB happened
        to make current.  The select and query commands are written as one
        contiguous group so other dispatcher users cannot insert a different
        selection between them.
        """
        if registers is None:
            registers = [
                "rax",
                "rbx",
                "rcx",
                "rdx",
                "rsi",
                "rdi",
                "rbp",
                "rsp",
                "rip",
            ]

        indices = self.resolve_register_indices(registers)
        query = "-data-list-register-values x " + " ".join(
            str(index) for index in indices
        )

        if (
            thread_id is None
            and pin_thread
            and self._last_stopped_thread_id is not None
        ):
            thread_id = self._last_stopped_thread_id

        if thread_id is not None and pin_thread:
            requests = self.submit_batch(
                [f"-thread-select {thread_id}", query],
                request_ids=[
                    f"thread-select-{thread_id}",
                    f"registers-{thread_id}",
                ],
            )
            results = self.wait_requests(requests, timeout=timeout)
            select_event = results[0]
            query_event = results[-1]
            if select_event is not None and select_event.message == "error":
                raise MIDispatchError(
                    f"could not select GDB thread {thread_id}: "
                    f"{select_event.get('payload')!r}"
                )
        else:
            query_event = self.execute(query, timeout=timeout)

        if query_event is None:
            raise MIRequestTimeoutError(MIRequest(self, -1, query))
        return query_event

    def read_register_values(
        self,
        thread_id: Optional[Union[int, str]] = None,
        registers: Optional[Sequence[Union[int, str]]] = None,
        *,
        timeout: float = DEFAULT_GDB_TIMEOUT_SEC,
        pin_thread: bool = True,
    ) -> Dict[str, str]:
        """Return ``{register_name_or_number: value}`` for a pinned thread."""
        requested = list(
            registers
            or [
                "rax",
                "rbx",
                "rcx",
                "rdx",
                "rsi",
                "rdi",
                "rbp",
                "rsp",
                "rip",
            ]
        )
        event = self.read_registers(
            thread_id=thread_id,
            registers=requested,
            timeout=timeout,
            pin_thread=pin_thread,
        )
        payload = event.get("payload")
        values = payload.get("register-values") if isinstance(payload, dict) else None
        if not isinstance(values, list):
            raise MIDispatchError("GDB did not return register values")

        result: Dict[str, str] = {}
        for name, item in zip(requested, values):
            if isinstance(item, dict):
                result[str(name)] = str(item.get("value"))
        return result

    def read_thread_registers(
        self,
        stopped_event: MIEvent,
        registers: Optional[Sequence[Union[int, str]]] = None,
        *,
        timeout: float = DEFAULT_GDB_TIMEOUT_SEC,
    ) -> Dict[str, str]:
        """Read registers for the GDB thread named by a ``*stopped`` event."""
        payload = stopped_event.get("payload")
        thread_id = payload.get("thread-id") if isinstance(payload, dict) else None
        if thread_id is None:
            raise MIDispatchError("stopped event has no thread-id")
        return self.read_register_values(
            thread_id=thread_id,
            registers=registers,
            timeout=timeout,
        )


def _coerce_token(token: Any) -> Optional[int]:
    if token is None:
        return None
    if isinstance(token, bool):
        return int(token)
    if isinstance(token, int):
        return token
    if isinstance(token, str) and token.isdigit():
        return int(token)
    return None


def _first_not_none(*values: Optional[int]) -> int:
    for value in values[:-1]:
        if value is not None:
            return value
    last = values[-1]
    assert last is not None
    return last


MIResponseRouter = MIRouter
MIRequestRouter = MIRouter
MIMultiplexer = MIDispatcher
GdbMIDispatcher = MIDispatcher
ThreadedMIDispatcher = MIDispatcher
MIResponseDispatcher = MIDispatcher
MIEventDispatcher = MIDispatcher
GdbMIEventRouter = MIRouter
