"""Clamped range reads and range-aware caching.

The helpers in this module use half-open ranges ``[start, end)`` over an
in-memory buffer.  A read is clamped to the buffer bounds instead of raising
when the requested end lies past the buffer or the requested direction is
reversed.  The result keeps both the requested and the actually returned
range so callers can distinguish truncation, empty reads and complete reads.
"""

from __future__ import annotations

import sys
from dataclasses import dataclass, field
from typing import Any, Generic, Iterator, Sequence, TypeVar

from typing_extensions import Self

T = TypeVar("T")


@dataclass(frozen=True)
class Span:
    """A half-open span ``[start, end)``."""

    start: int
    end: int

    def __iter__(self) -> Iterator[int]:
        yield self.start
        yield self.end

    def __eq__(self, other: object) -> bool:
        if isinstance(other, Span):
            return self.start == other.start and self.end == other.end
        if isinstance(other, (tuple, list)) and len(other) == 2:
            return self.start == other[0] and self.end == other[1]
        return NotImplemented

    def __hash__(self) -> int:
        return hash((self.start, self.end))

    @property
    def length(self) -> int:
        """Return the non-negative number of positions covered by the span."""
        return max(0, self.end - self.start)

    @property
    def empty(self) -> bool:
        return self.end <= self.start

    @property
    def is_empty(self) -> bool:
        return self.empty

    @property
    def reversed(self) -> bool:
        return self.end < self.start

    def contains(self, position: int) -> bool:
        return self.start <= position < self.end

    def intersects(self, other: "Span") -> bool:
        return max(self.start, other.start) < min(self.end, other.end)

    def intersection(self, other: "Span") -> "Span":
        start = max(self.start, other.start)
        end = min(self.end, other.end)
        if end <= start:
            return Span(start, start)
        return Span(start, end)

    def merge(self, other: "Span") -> "Span":
        return Span(min(self.start, other.start), max(self.end, other.end))

    def clamp(self, length: int) -> "Span":
        return clamp_range(length, self.start, self.end).actual_span


@dataclass(frozen=True)
class ClampedRange:
    """The requested and clamped version of a half-open range."""

    requested_start: int
    requested_end: int
    actual_start: int
    actual_end: int
    buffer_length: int

    @property
    def requested_span(self) -> Span:
        return Span(self.requested_start, self.requested_end)

    @property
    def requested_range(self) -> Span:
        return self.requested_span

    @property
    def expected_span(self) -> Span:
        return self.requested_span

    @property
    def actual_span(self) -> Span:
        return Span(self.actual_start, self.actual_end)

    @property
    def actual_range(self) -> Span:
        return self.actual_span

    @property
    def returned_span(self) -> Span:
        return self.actual_span

    @property
    def requested_length(self) -> int:
        return max(0, self.requested_end - self.requested_start)

    @property
    def actual_length(self) -> int:
        return self.actual_end - self.actual_start

    @property
    def dropped(self) -> int:
        return self.requested_length - self.actual_length

    @property
    def missing(self) -> int:
        return self.dropped

    @property
    def lost(self) -> int:
        return self.dropped

    @property
    def dropped_samples(self) -> int:
        return self.dropped

    @property
    def truncated(self) -> bool:
        return self.requested_end > self.buffer_length

    @property
    def reversed(self) -> bool:
        return self.requested_end < self.requested_start

    @property
    def empty(self) -> bool:
        return self.actual_end == self.actual_start

    @property
    def is_empty(self) -> bool:
        return self.empty

    @property
    def complete(self) -> bool:
        return (
            self.requested_start >= 0
            and self.requested_start <= self.requested_end
            and self.requested_end <= self.buffer_length
        )

    @property
    def fully_read(self) -> bool:
        return self.complete

    @property
    def full(self) -> bool:
        return self.complete

    @property
    def valid(self) -> bool:
        return not self.reversed and self.requested_start >= 0

    @property
    def invalid(self) -> bool:
        return not self.valid

    def __iter__(self) -> Iterator[int]:
        yield self.actual_start
        yield self.actual_end


def clamp_range(length: int, start: int, end: int) -> ClampedRange:
    """Clamp a half-open range to ``[0, length]``.

    Reversed ranges are returned as an empty range at the clamped start
    position.  Ends past the buffer are truncated to the buffer end.
    """

    if length < 0:
        raise ValueError("length must be non-negative")
    actual_start = min(max(int(start), 0), length)
    actual_end = min(max(int(end), 0), length)
    if end <= start:
        actual_end = actual_start
    elif actual_end < actual_start:
        actual_end = actual_start
    return ClampedRange(
        requested_start=int(start),
        requested_end=int(end),
        actual_start=actual_start,
        actual_end=actual_end,
        buffer_length=length,
    )


clamp_bounds = clamp_range
normalize_range = clamp_range


@dataclass
class ReadResult(Generic[T]):
    """The values and bounds returned by a clamped read."""

    values: Sequence[T]
    bounds: ClampedRange
    owner: Any = None
    generation: int = 0

    @property
    def data(self) -> Sequence[T]:
        return self.values

    @property
    def samples(self) -> Sequence[T]:
        return self.values

    @property
    def requested_start(self) -> int:
        return self.bounds.requested_start

    @property
    def requested_end(self) -> int:
        return self.bounds.requested_end

    @property
    def actual_start(self) -> int:
        return self.bounds.actual_start

    @property
    def actual_end(self) -> int:
        return self.bounds.actual_end

    @property
    def requested_length(self) -> int:
        return self.bounds.requested_length

    @property
    def actual_length(self) -> int:
        return self.bounds.actual_length

    @property
    def length(self) -> int:
        return self.actual_length

    @property
    def requested_range(self) -> Span:
        return self.bounds.requested_span

    @property
    def actual_range(self) -> Span:
        return self.bounds.actual_span

    @property
    def expected_range(self) -> Span:
        return self.requested_range

    @property
    def requested_span(self) -> Span:
        return self.requested_range

    @property
    def returned_range(self) -> Span:
        return self.actual_range

    @property
    def actual_span(self) -> Span:
        return self.actual_range

    @property
    def returned_span(self) -> Span:
        return self.actual_range

    @property
    def complete(self) -> bool:
        return self.bounds.complete

    @property
    def is_complete(self) -> bool:
        return self.complete

    @property
    def fully_read(self) -> bool:
        return self.complete

    @property
    def full(self) -> bool:
        return self.complete

    @property
    def truncated(self) -> bool:
        return self.bounds.truncated

    @property
    def reversed(self) -> bool:
        return self.bounds.reversed

    @property
    def empty(self) -> bool:
        return self.bounds.empty

    @property
    def is_empty(self) -> bool:
        return self.empty

    @property
    def dropped(self) -> int:
        return self.bounds.dropped

    @property
    def missing(self) -> int:
        return self.bounds.missing

    @property
    def lost(self) -> int:
        return self.bounds.lost

    @property
    def dropped_samples(self) -> int:
        return self.bounds.dropped

    @property
    def valid(self) -> bool:
        return self.bounds.valid

    @property
    def invalid(self) -> bool:
        return self.bounds.invalid

    @property
    def buffer_length(self) -> int:
        return self.bounds.buffer_length

    @property
    def buffer_version(self) -> int:
        return self.generation

    def __len__(self) -> int:
        return self.actual_length

    def __iter__(self) -> Iterator[T]:
        return iter(self.values)

    def __getitem__(self, index: int | slice) -> T | Sequence[T]:
        return self.values[index]

    def __contains__(self, value: object) -> bool:
        return value in self.values

    def __bool__(self) -> bool:
        return self.actual_length > 0

    def __eq__(self, other: object) -> bool:
        if isinstance(other, ReadResult):
            return (
                self.values == other.values
                and self.bounds == other.bounds
                and self.owner == other.owner
                and self.generation == other.generation
            )
        return self.values == other


class SampleBuffer(Generic[T]):
    """A sequence wrapper whose reads are clamped to its length."""

    def __init__(self, values: Sequence[T], *, owner: Any = None, generation: int = 0):
        self._values = values
        self.owner = owner
        self.generation = generation

    @property
    def values(self) -> Sequence[T]:
        return self._values

    @property
    def length(self) -> int:
        return len(self._values)

    def __len__(self) -> int:
        return len(self._values)

    def __getitem__(self, index: int | slice) -> T | Sequence[T]:
        if isinstance(index, slice):
            return self.read(index.start or 0, index.stop)
        return self._values[index]

    def read(
        self,
        start: int,
        end: int | None = None,
        *,
        length: int | None = None,
    ) -> ReadResult[T]:
        """Read a clamped local region of the buffer.

        Args:
            start: The requested first position.
            end: The requested exclusive endpoint.  Defaults to the buffer end.
            length: An alternative requested length, relative to ``start``.

        Raises:
            ValueError: If both ``end`` and ``length`` are provided.
        """
        if length is not None:
            if end is not None:
                raise ValueError("provide either end or length, not both")
            end = start + int(length)
        if end is None:
            end = self.length
        bounds = clamp_range(self.length, start, end)
        values = self._values[bounds.actual_start : bounds.actual_end]
        return ReadResult(values=values, bounds=bounds, owner=self.owner, generation=self.generation)

    def read_length(self, start: int, length: int) -> ReadResult[T]:
        return self.read(start, length=length)

    read_samples = read_length
    samples = read_length

    def read_span(self, start: int, end: int) -> ReadResult[T]:
        return self.read(start, end)

    def read_range(self, start: int, end: int | None = None) -> ReadResult[T]:
        return self.read(start, end)

    def slice(self, start: int, end: int | None = None) -> ReadResult[T]:
        return self.read(start, end)

    read_window = read
    read_range = read
    read_span = read
    get = read


@dataclass
class PendingWindow:
    """A range request whose result has not been attached yet."""

    requested_start: int
    requested_end: int
    generation: int
    owner: Any = None
    requested_length: int | None = None
    closed: bool = False
    applicable: bool = True
    stale: bool = False
    result: ReadResult | None = None
    error: str | None = None

    @property
    def requested_range(self) -> Span:
        return Span(self.requested_start, self.requested_end)

    @property
    def expected_range(self) -> Span:
        return self.requested_range

    @property
    def actual_range(self) -> Span | None:
        return None if self.result is None else self.result.actual_range

    @property
    def returned_range(self) -> Span | None:
        return self.actual_range

    @property
    def complete(self) -> bool:
        return self.closed and self.result is not None and self.result.complete

    @property
    def pending(self) -> bool:
        return not self.closed and self.applicable

    @property
    def open(self) -> bool:
        return self.pending

    def close(self, result: ReadResult) -> Self:
        self.result = result
        self.closed = True
        self.error = None
        return self

    attach = close


class StaleRequestError(ValueError):
    """Raised when a pending request belongs to an older buffer generation."""


class RangeCache:
    """Cache range reads across buffer generations.

    Completed reads retain their original owner and generation when the
    underlying buffer is replaced.  Pending requests from the old generation
    become stale and cannot be closed against the new buffer.
    """

    def __init__(
        self,
        buffer: Sequence[Any] | None = None,
        *,
        owner: Any = None,
        max_entries: int | None = None,
    ):
        self._generation = 0
        self._owner = owner
        self._buffer: Sequence[Any] | None = None
        self._results: list[ReadResult] = []
        self._entries: dict[tuple[int, int, int], ReadResult] = {}
        self._pending: list[PendingWindow] = []
        self._stale_pending: list[PendingWindow] = []
        self._max_entries = max_entries
        if buffer is not None:
            self.replace(buffer, owner=owner)

    @property
    def generation(self) -> int:
        return self._generation

    @property
    def buffer(self) -> Sequence[Any] | None:
        return self._buffer

    @property
    def owner(self) -> Any:
        return self._owner

    @property
    def length(self) -> int:
        return 0 if self._buffer is None else len(self._buffer)

    @property
    def results(self) -> list[ReadResult]:
        return list(self._results)

    @property
    def closed(self) -> list[ReadResult]:
        return [result for result in self._results if result.complete]

    @property
    def completed(self) -> list[ReadResult]:
        return self.closed

    @property
    def pending(self) -> list[PendingWindow]:
        return list(self._pending)

    @property
    def candidates(self) -> list[PendingWindow]:
        return self.pending

    @property
    def open(self) -> list[PendingWindow]:
        return self.pending

    @property
    def open_requests(self) -> list[PendingWindow]:
        return self.pending

    @property
    def open_candidates(self) -> list[PendingWindow]:
        return self.pending

    @property
    def closed_results(self) -> list[ReadResult]:
        return self.closed

    @property
    def closed_windows(self) -> list[ReadResult]:
        return self.closed

    @property
    def stale_pending(self) -> list[PendingWindow]:
        return list(self._stale_pending)

    @property
    def estimated_bytes(self) -> int:
        total = sys.getsizeof(self._results) + sys.getsizeof(self._entries)
        for result in self._results:
            total += sys.getsizeof(result) + sys.getsizeof(result.values)
            if isinstance(result.values, (str, bytes, bytearray)):
                total += sys.getsizeof(result.values)
        for candidate in [*self._pending, *self._stale_pending]:
            total += sys.getsizeof(candidate)
        return total

    memory_usage = estimated_bytes

    def replace(self, buffer: Sequence[Any], *, owner: Any = None) -> tuple[int, Any]:
        """Install a new buffer generation and invalidate pending requests."""
        previous_generation = self._generation
        previous_owner = self._owner
        if self._buffer is not None:
            self._generation += 1
            for candidate in self._pending:
                candidate.applicable = False
                candidate.stale = True
                candidate.error = "request belongs to a replaced buffer"
            self._stale_pending.extend(self._pending)
            self._pending = []
        self._buffer = buffer
        self._owner = owner
        return previous_generation, previous_owner

    def _evict_if_needed(self) -> None:
        if self._max_entries is None:
            return
        while len(self._entries) > self._max_entries:
            _, oldest = next(iter(self._entries.items()))
            self._entries.pop(next(iter(self._entries)))
            self._results.remove(oldest)

    def read(
        self,
        start: int,
        end: int | None = None,
        *,
        length: int | None = None,
    ) -> ReadResult:
        """Read and memoize a range for the current buffer generation."""
        if self._buffer is None:
            raise ValueError("no buffer has been installed")
        effective_end = start + int(length) if length is not None else end
        key_end = self.length if effective_end is None else int(effective_end)
        key = (self._generation, int(start), key_end)
        if key in self._entries:
            return self._entries[key]
        bounds = clamp_range(self.length, start, key_end)
        values = self._buffer[bounds.actual_start : bounds.actual_end]
        result = ReadResult(values=values, bounds=bounds, owner=self._owner, generation=self._generation)
        self._entries[key] = result
        self._results.append(result)
        self._evict_if_needed()
        return result

    def read_length(self, start: int, length: int) -> ReadResult:
        return self.read(start, length=length)

    def read_span(self, start: int, end: int) -> ReadResult:
        return self.read(start, end)

    get = read

    def request(
        self,
        start: int,
        end: int | None = None,
        *,
        length: int | None = None,
        owner: Any = None,
    ) -> PendingWindow:
        """Register a candidate range whose result has not been attached."""
        if self._buffer is None:
            raise ValueError("no buffer has been installed")
        if length is not None:
            if end is not None:
                raise ValueError("provide either end or length, not both")
            end = start + int(length)
        if end is None:
            end = self.length
        candidate = PendingWindow(
            requested_start=int(start),
            requested_end=int(end),
            generation=self._generation,
            owner=self._owner if owner is None else owner,
            requested_length=max(0, int(end) - int(start)),
        )
        self._pending.append(candidate)
        return candidate

    open = request
    request_window = request
    new_request = request
    begin = request

    def close(self, candidate: PendingWindow, result: ReadResult | None = None) -> PendingWindow:
        """Attach a result to a candidate and close it."""
        if not candidate.applicable or candidate.stale:
            raise StaleRequestError("request belongs to a replaced buffer")
        if candidate.generation != self._generation:
            candidate.applicable = False
            candidate.stale = True
            candidate.error = "request belongs to a replaced buffer"
            self._pending.remove(candidate)
            self._stale_pending.append(candidate)
            raise StaleRequestError("request belongs to a replaced buffer")
        if result is None:
            result = self.read(candidate.requested_start, candidate.requested_end)
        candidate.close(result)
        if candidate in self._pending:
            self._pending.remove(candidate)
        return candidate

    resolve = close
    commit = close
    finish = close

    def discard(self, candidate: PendingWindow) -> None:
        if candidate in self._pending:
            self._pending.remove(candidate)
        candidate.applicable = False

    def owned_by(self, owner: Any) -> list[ReadResult]:
        return [result for result in self._results if result.owner == owner]

    def __len__(self) -> int:
        return len(self._results)

    def __iter__(self) -> Iterator[ReadResult]:
        return iter(self._results)

    def __getitem__(self, index: int) -> ReadResult:
        return self._results[index]


Window = Span
WindowCache = RangeCache
SampleCache = RangeCache
SamplingBuffer = SampleBuffer
BufferWindow = PendingWindow
RangeRead = ReadResult
SliceResult = ReadResult
TextBuffer = SampleBuffer


def read(
    buffer: Sequence[T],
    start: int,
    end: int | None = None,
    *,
    length: int | None = None,
    owner: Any = None,
    generation: int = 0,
) -> ReadResult[T]:
    """Read a clamped local region of ``buffer``."""
    return SampleBuffer(buffer, owner=owner, generation=generation).read(start, end, length=length)


read_range = read
slice_range = read
read_values = read
read_span = read
read_window = read


def read_length(buffer: Sequence[T], start: int, length: int) -> ReadResult[T]:
    """Read ``length`` positions starting at ``start`` using clamped semantics."""
    return SampleBuffer(buffer).read_length(start, length)


read_samples = read_length
read_requested_length = read_length


def full_read(buffer: Sequence[T], start: int, end: int) -> bool:
    """Return whether ``[start, end)`` can be read completely."""
    return clamp_range(len(buffer), start, end).complete


def adjacent_reads(
    buffer: Sequence[T],
    start: int,
    middle: int,
    end: int,
) -> tuple[ReadResult[T], ReadResult[T], ReadResult[T]]:
    """Return the left, right and complete reads around a boundary."""
    return read(buffer, start, middle), read(buffer, middle, end), read(buffer, start, end)


def spans_compose(left: Span, right: Span, complete: Span) -> bool:
    """Check positional adjacency and composition of two spans."""
    return left.end == right.start and left.start == complete.start and right.end == complete.end
