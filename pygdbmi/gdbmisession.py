"""Dictionary-facing MI session with routed requests and global events.

This is a small compatibility facade over :class:`pygdbmi.multiplexer.MIRouter`.
It starts a single reader thread around an ``IoManager``-like object and returns
plain parsed-record dictionaries augmented with zero-based ``sequence`` and
``round_id`` metadata.  The lower-level :class:`~pygdbmi.multiplexer.MIRouter`
and :class:`~pygdbmi.multiplexer.MIDispatcher` API remains available for code
that wants event objects and explicit background transport handling.
"""

from __future__ import annotations

import logging
import threading
from typing import Any, Dict, List, Optional, Union

from pygdbmi.constants import (
    DEFAULT_GDB_TIMEOUT_SEC,
    DEFAULT_SESSION_MAX_EVENTS,
    DEFAULT_SESSION_MAX_PENDING_REQUESTS,
    GdbSessionCapacityError,
    GdbTimeoutError,
)
from pygdbmi.multiplexer import (
    MIEvent,
    MIRequest,
    MIRouter,
    MIEventCapacityError,
    MIRequestCapacityError,
)


__all__ = ["RequestTimeout", "GdbMiSession"]

logger = logging.getLogger(__name__)


class RequestTimeout(GdbTimeoutError):
    """Raised when a :class:`GdbMiSession` request does not finish in time."""


class GdbMiSession:
    """Thread-safe MI session with token routing and one global event FIFO."""

    def __init__(
        self,
        io_manager: Any,
        *,
        poll_interval_sec: float = 0.02,
        max_pending_requests: int = DEFAULT_SESSION_MAX_PENDING_REQUESTS,
        max_events: int = DEFAULT_SESSION_MAX_EVENTS,
        start_reader: bool = True,
        thread_name: str = "pygdbmi-mi-session-reader",
    ) -> None:
        if max_pending_requests <= 0:
            raise ValueError("max_pending_requests must be positive")
        if max_events <= 0:
            raise ValueError("max_events must be positive")

        self.io_manager = io_manager
        self.poll_interval_sec = max(0.0, float(poll_interval_sec))
        self.router = MIRouter(
            max_pending_requests=max_pending_requests,
            max_pending_events=max_events,
        )
        self.max_events = max_events
        self.reader_error: Optional[BaseException] = None
        self.overflow_count = 0
        self.capacity_errors: List[MIEventCapacityError] = []

        self._stop_event = threading.Event()
        self._reader_thread: Optional[threading.Thread] = None
        self._thread_name = thread_name

        if start_reader:
            self.start()

    @property
    def is_running(self) -> bool:
        return (
            self._reader_thread is not None
            and self._reader_thread.is_alive()
            and not self._stop_event.is_set()
        )

    @property
    def pending_request_count(self) -> int:
        return self.router.pending_request_count

    @property
    def pending_event_count(self) -> int:
        return self.router.pending_event_count

    def start(self) -> None:
        """Start the single MI reader thread."""
        if self.is_running:
            return
        if not hasattr(self.io_manager, "get_gdb_response"):
            raise TypeError("io_manager must provide get_gdb_response()")

        self._stop_event.clear()
        self.reader_error = None
        self._reader_thread = threading.Thread(
            target=self._reader_loop,
            name=self._thread_name,
            daemon=True,
        )
        self._reader_thread.start()

    def close(self, timeout: float = 2.0) -> None:
        """Stop the reader and fail requests still waiting on this session."""
        self._stop_event.set()
        thread = self._reader_thread
        if thread is not None and thread is not threading.current_thread():
            thread.join(timeout=timeout)
        self.router.close()

    def __enter__(self) -> "GdbMiSession":
        self.start()
        return self

    def __exit__(self, exc_type: Any, exc: Any, traceback: Any) -> None:
        self.close()

    def send(self, command: str) -> MIRequest:
        """Register, tokenize, and write one MI command.

        The returned :class:`MIRequest` handle can be passed to
        :meth:`wait_response` or :meth:`poll_response`.
        """
        if not isinstance(command, str):
            raise ValueError("MI command must be a string; one command per send")
        if command.lstrip()[:1].isdigit():
            raise ValueError(
                "MI tokens are assigned by GdbMiSession; do not prefix a token"
            )
        if self.router.pending_event_count >= self.max_events:
            raise GdbSessionCapacityError(
                f"MI event capacity exceeded: {self.router.pending_event_count} "
                f"pending event(s) at limit {self.max_events}"
            )

        try:
            request = self.router.submit(command)
        except MIRequestCapacityError as exc:
            raise GdbSessionCapacityError(str(exc)) from exc

        self._write_line(request.sent_command)
        return request

    def wait_response(
        self,
        handle: MIRequest,
        timeout: Optional[float] = DEFAULT_GDB_TIMEOUT_SEC,
    ) -> Dict[str, Any]:
        """Wait for the terminal result belonging to ``handle``."""
        request = self._as_request(handle)
        event = request.wait(timeout, raise_on_timeout=False)
        if event is None:
            raise RequestTimeout(
                f"MI request {request.id} (token={request.token}) timed out"
            )
        return self.public_record(event)

    def poll_response(self, handle: MIRequest) -> Optional[Dict[str, Any]]:
        """Return the completed response without blocking, or ``None``."""
        request = self._as_request(handle)
        if isinstance(request.response, MIEvent):
            return self.public_record(request.response)
        return None

    def pending_tokens(self) -> List[int]:
        """Return tokens whose terminal result has not yet been delivered."""
        return [
            token
            for token, request in self.router._requests.items()  # type: ignore[attr-defined]
            if not request.done
        ]

    def events(self) -> List[Dict[str, Any]]:
        """Drain and return all currently queued global events in FIFO order."""
        return [self.public_record(event) for event in self.router.drain_events()]

    def drain_events(self) -> List[Dict[str, Any]]:
        """Alias for :meth:`events`."""
        return self.events()

    def wait_event(
        self,
        timeout: Optional[float] = None,
        raise_on_timeout: bool = False,
    ) -> Optional[Dict[str, Any]]:
        """Wait for one global event."""
        event = self.router.get_event(
            timeout=timeout,
            raise_on_timeout=raise_on_timeout,
        )
        return self.public_record(event) if event is not None else None

    def get_round(self, round_id: int) -> Any:
        """Return the run-round record for a zero-based public round id."""
        internal_id = int(round_id) + 1
        return self.router.get_round(internal_id)

    @staticmethod
    def public_record(event: MIEvent) -> Dict[str, Any]:
        """Copy a routed event into the dictionary shape used by this facade."""
        record = dict(event)
        record["sequence"] = event.sequence - 1
        record["round_id"] = (
            None if event.round_id is None else event.round_id - 1
        )
        record["is_late"] = bool(event.late)
        record["late"] = bool(event.late)
        if event.request_id is not None:
            record["request_id"] = event.request_id
        return record

    def _write_line(self, line: str) -> None:
        write = getattr(self.io_manager, "write", None)
        if not callable(write):
            raise TypeError("io_manager must provide a write() method")
        write(
            line,
            timeout_sec=self.poll_interval_sec or DEFAULT_GDB_TIMEOUT_SEC,
            raise_error_on_timeout=False,
            read_response=False,
        )

    def _reader_loop(self) -> None:
        while not self._stop_event.is_set():
            try:
                records = self.io_manager.get_gdb_response(
                    self.poll_interval_sec,
                    False,
                )
            except Exception as exc:  # noqa: BLE001 - reader must stay alive
                self.reader_error = exc
                self._stop_event.wait(min(0.1, max(0.001, self.poll_interval_sec)))
                continue

            if not records:
                self._stop_event.wait(max(0.001, self.poll_interval_sec))
                continue

            for record in records:
                if self._stop_event.is_set():
                    break
                try:
                    self.router.route_record(record, block_events=False)
                except MIEventCapacityError as exc:
                    self.overflow_count += 1
                    self.capacity_errors.append(exc)
                except Exception as exc:  # noqa: BLE001 - keep reading MI stream
                    self.reader_error = exc
                    logger.exception("Failed to route MI record: %r", record)

    @staticmethod
    def _as_request(handle: Union[MIRequest, Any]) -> MIRequest:
        if isinstance(handle, MIRequest):
            return handle
        request = getattr(handle, "request", None)
        if isinstance(request, MIRequest):
            return request
        raise TypeError("handle must be an MIRequest returned by send()")
