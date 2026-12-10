"""Data model for requested and actual list windows."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Generic, TypeVar

T = TypeVar("T")


class StopReason(str, Enum):
    """Reason codes mirrored by ``WindowReplay.StopReason`` in Lean."""

    ZERO_WIDTH = "zero_width"
    WINDOW_FILLED = "window_filled"
    EXACT_TAIL = "exact_tail"
    SHORT_TAIL = "short_tail"
    AT_TAIL = "at_tail"
    BEYOND_TAIL = "beyond_tail"


class InvalidReadRequest(ValueError):
    """Raised for an invalid application before reader progress changes."""


@dataclass(frozen=True)
class ReadRequest:
    """A read application in source coordinates.

    Ranges are half-open: ``[start, start + width)``.
    """

    start: int
    width: int
    request_id: str | None = None

    def __post_init__(self) -> None:
        self.validate()

    def validate(self) -> None:
        if isinstance(self.start, bool) or not isinstance(self.start, int):
            raise InvalidReadRequest("start must be an integer")
        if isinstance(self.width, bool) or not isinstance(self.width, int):
            raise InvalidReadRequest("width must be an integer")
        if self.start < 0:
            raise InvalidReadRequest("start must be non-negative")
        if self.width < 0:
            raise InvalidReadRequest("width must be non-negative")

    @property
    def requested_stop(self) -> int:
        return self.start + self.width

    @property
    def requested_range(self) -> tuple[int, int]:
        return self.start, self.requested_stop


@dataclass(frozen=True)
class WindowReport(Generic[T]):
    """Auditable result of one window read.

    ``items`` is retained for in-process verification and the small named
    demonstration.  Bulk evidence serialization intentionally omits it.
    """

    list_length: int
    requested_start: int
    requested_width: int
    actual_start: int
    actual_stop: int
    actual_count: int
    reason: StopReason
    items: tuple[T, ...] = field(default=())
    request_id: str | None = None
    continuity_ok: bool = True
    kernel_confirmed: bool | None = None

    @property
    def requested_stop(self) -> int:
        return self.requested_start + self.requested_width

    @property
    def requested_range(self) -> tuple[int, int]:
        return self.requested_start, self.requested_stop

    @property
    def actual_range(self) -> tuple[int, int]:
        return self.actual_start, self.actual_stop

    def evidence(self) -> dict[str, Any]:
        """Return persistent window metadata and verification flags only."""
        return {
            "request_id": self.request_id,
            "list_length": self.list_length,
            "requested_start": self.requested_start,
            "requested_width": self.requested_width,
            "requested_stop": self.requested_stop,
            "requested_range": list(self.requested_range),
            "actual_start": self.actual_start,
            "actual_stop": self.actual_stop,
            "actual_range": list(self.actual_range),
            "actual_count": self.actual_count,
            "reason": self.reason.value,
            "continuity_ok": self.continuity_ok,
            "kernel_confirmed": self.kernel_confirmed,
        }

    def to_dict(self, *, include_items: bool = True) -> dict[str, Any]:
        result = self.evidence()
        if include_items:
            result["items"] = list(self.items)
        return result


def classify_stop_reason(
    list_length: int,
    start: int,
    width: int,
    actual_count: int,
) -> StopReason:
    """Classify a window using the same precedence as the Lean definition."""
    if width == 0:
        return StopReason.ZERO_WIDTH
    if start > list_length:
        return StopReason.BEYOND_TAIL
    if start == list_length:
        return StopReason.AT_TAIL
    if start + actual_count == list_length:
        if actual_count == width:
            return StopReason.EXACT_TAIL
        return StopReason.SHORT_TAIL
    return StopReason.WINDOW_FILLED
