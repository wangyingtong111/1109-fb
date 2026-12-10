"""Runnable position-aware reader and isolated progress sessions."""

from __future__ import annotations

from typing import Any, Generic, Sequence, TypeVar

from .model import ReadRequest, WindowReport, classify_stop_reason
from .verify import TraceVerification, verify_trace

T = TypeVar("T")


def read_window(
    source: Sequence[T],
    start: int | ReadRequest,
    width: int | None = None,
    *,
    request_id: str | None = None,
    kernel_confirmed: bool | None = None,
    continuity_ok: bool = True,
) -> WindowReport[T]:
    """Read one actual window using the Lean-aligned semantics.

    The returned report records both the requested half-open range and the
    actual range.  The caller should continue at ``report.actual_stop``.
    """
    if isinstance(start, ReadRequest):
        request = start
    else:
        if width is None:
            raise TypeError("width is required when start is an integer")
        request = ReadRequest(start=start, width=width, request_id=request_id)
    request.validate()

    source_length = len(source)
    actual_items = tuple(source[request.start : request.start + request.width])
    actual_count = len(actual_items)
    actual_stop = request.start + actual_count
    reason = classify_stop_reason(
        source_length,
        request.start,
        request.width,
        actual_count,
    )

    return WindowReport(
        list_length=source_length,
        requested_start=request.start,
        requested_width=request.width,
        actual_start=request.start,
        actual_stop=actual_stop,
        actual_count=actual_count,
        reason=reason,
        items=actual_items,
        request_id=request.request_id,
        continuity_ok=continuity_ok,
        kernel_confirmed=kernel_confirmed,
    )


class WindowReader(Generic[T]):
    """A stateful reader whose cursor is the last published actual stop."""

    def __init__(
        self,
        source: Sequence[T],
        *,
        initial_cursor: int = 0,
        name: str = "default",
        kernel_confirmed: bool | None = None,
    ) -> None:
        if isinstance(initial_cursor, bool) or not isinstance(initial_cursor, int):
            raise ValueError("initial_cursor must be an integer")
        if initial_cursor < 0:
            raise ValueError("initial_cursor must be non-negative")
        self._source = tuple(source)
        self._cursor = initial_cursor
        self._name = name
        self._kernel_confirmed = kernel_confirmed
        self._history: list[WindowReport[T]] = []

    @property
    def name(self) -> str:
        return self._name

    @property
    def source(self) -> tuple[T, ...]:
        return self._source

    @property
    def cursor(self) -> int:
        return self._cursor

    @property
    def history(self) -> tuple[WindowReport[T], ...]:
        return tuple(self._history)

    @property
    def confirmed_items(self) -> tuple[T, ...]:
        """Read back the confirmed prefix ``[0, cursor)``."""
        return self._source[: self._cursor]

    def read(self, width: int, *, request_id: str | None = None) -> WindowReport[T]:
        """Validate and perform one continuation read.

        An invalid request raises before ``cursor`` or history changes.
        """
        request = ReadRequest(
            start=self._cursor,
            width=width,
            request_id=request_id,
        )
        request.validate()
        report = read_window(
            self._source,
            request,
            kernel_confirmed=self._kernel_confirmed,
        )
        self._history.append(report)
        self._cursor = report.actual_stop
        return report

    def query_boundary(
        self,
        start: int,
        width: int,
        *,
        request_id: str | None = None,
    ) -> WindowReport[T]:
        """Query an arbitrary boundary without moving this reader's cursor."""
        return read_window(
            self._source,
            start,
            width,
            request_id=request_id,
            kernel_confirmed=self._kernel_confirmed,
        )

    def read_many(self, widths: Sequence[int]) -> tuple[WindowReport[T], ...]:
        return tuple(self.read(width) for width in widths)

    def verify_history(self) -> TraceVerification:
        return verify_trace(self._source, self._history)

    def progress(self) -> dict[str, Any]:
        last = self._history[-1] if self._history else None
        return {
            "name": self._name,
            "list_length": len(self._source),
            "cursor": self._cursor,
            "confirmed_count": min(self._cursor, len(self._source)),
            "window_count": len(self._history),
            "last_window": last.evidence() if last is not None else None,
            "verification": self.verify_history().to_evidence(),
        }


class ProgressSession(Generic[T]):
    """Multiple independent confirmed-progress handles over one list."""

    def __init__(self, source: Sequence[T]) -> None:
        self._source = tuple(source)
        self._readers: dict[str, WindowReader[T]] = {}

    def reader(
        self,
        name: str,
        *,
        initial_cursor: int = 0,
        kernel_confirmed: bool | None = None,
    ) -> WindowReader[T]:
        if name in self._readers:
            return self._readers[name]
        reader = WindowReader(
            self._source,
            initial_cursor=initial_cursor,
            name=name,
            kernel_confirmed=kernel_confirmed,
        )
        self._readers[name] = reader
        return reader

    def read(
        self,
        name: str,
        width: int,
        *,
        request_id: str | None = None,
    ) -> WindowReport[T]:
        return self.reader(name).read(width, request_id=request_id)

    def progress(self, name: str) -> dict[str, Any]:
        return self.reader(name).progress()

    def all_progress(self) -> dict[str, dict[str, Any]]:
        return {name: reader.progress() for name, reader in self._readers.items()}


def replay_widths(
    source: Sequence[T],
    widths: Sequence[int],
    *,
    initial_cursor: int = 0,
    kernel_confirmed: bool | None = None,
) -> tuple[WindowReader[T], tuple[WindowReport[T], ...], TraceVerification]:
    """Run a complete continuation sequence and verify its trace."""
    reader = WindowReader(
        source,
        initial_cursor=initial_cursor,
        kernel_confirmed=kernel_confirmed,
    )
    reports = reader.read_many(widths)
    verification = reader.verify_history()
    return reader, reports, verification
