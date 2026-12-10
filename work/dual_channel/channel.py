"""Executable dual-channel model.

The Python model mirrors the Lean definitions in :mod:`dual_channel.lean_spec`.
Endpoint reads are memoised: querying the same endpoint repeatedly never
re-processes the input batch.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Generic, Optional, TypeVar

T = TypeVar("T")


class Direction(str, Enum):
    FORWARD = "forward"
    REVERSE = "reverse"


class ProofStatus(str, Enum):
    """Status of a kernel-checked claim.

    ``PENDING`` is the initial state and must never overwrite a previously
    reached ``PROVED`` result.
    """

    PENDING = "pending"
    PROVED = "proved"
    FAILED = "failed"


@dataclass(frozen=True)
class ChannelRead(Generic[T]):
    """One materialised channel readout plus the location of the marker."""

    direction: Direction
    events: tuple[T, ...]
    marker: T
    marker_index: int
    original_length: int

    def endpoint_value(self) -> T:
        return self.events[self.marker_index]


@dataclass
class DualChannel(Generic[T]):
    """A batch of events with one freshly appended end marker.

    ``events`` holds the original samples in order and ``marker`` the value
    used for the new endpoint element.  The two readouts are computed once and
    cached so repeated endpoint queries do not touch the input again.
    """

    events: tuple[T, ...]
    marker: T
    _cache: dict[Direction, ChannelRead[T]] = field(default_factory=dict, init=False)
    _touch_count: int = field(default=0, init=False)

    @classmethod
    def from_list(cls, events: list[T], marker: T) -> "DualChannel[T]":
        return cls(tuple(events), marker)

    def _build_forward(self) -> ChannelRead[T]:
        readout = self.events + (self.marker,)
        return ChannelRead(
            direction=Direction.FORWARD,
            events=readout,
            marker=self.marker,
            marker_index=len(readout) - 1,
            original_length=len(self.events),
        )

    def _build_reverse(self) -> ChannelRead[T]:
        # reverseRead = List.reverse (l ++ [m]): marker lands at the head.
        readout = (self.marker,) + tuple(reversed(self.events))
        return ChannelRead(
            direction=Direction.REVERSE,
            events=readout,
            marker=self.marker,
            marker_index=0,
            original_length=len(self.events),
        )

    def read(self, direction: Direction) -> ChannelRead[T]:
        cached = self._cache.get(direction)
        if cached is not None:
            return cached
        self._touch_count += 1
        if direction is Direction.FORWARD:
            cached = self._build_forward()
        else:
            cached = self._build_reverse()
        self._cache[direction] = cached
        return cached

    def endpoint(self, direction: Direction) -> T:
        """Repeated endpoint queries reuse the cached readout."""
        return self.read(direction).endpoint_value()

    @property
    def input_touches(self) -> int:
        """Number of times the raw input batch was actually (re)processed."""
        return self._touch_count

    def restored_events(self) -> tuple[T, ...]:
        """Reverse the reverse readout and drop nothing: full roundtrip."""
        reverse_read = self.read(Direction.REVERSE)
        return tuple(reversed(reverse_read.events))

    def original_without_marker(self) -> tuple[T, ...]:
        """The forward readout with its tail endpoint removed."""
        forward_read = self.read(Direction.FORWARD)
        return forward_read.events[:-1]
