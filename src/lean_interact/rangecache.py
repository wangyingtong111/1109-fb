"""Compatibility re-exports for range caches."""

from lean_interact.ranges import (
    BufferWindow,
    PendingWindow,
    RangeCache,
    RangeRead,
    ReadResult,
    SampleCache,
    StaleRequestError,
    Window,
    WindowCache,
)

__all__ = [
    "BufferWindow",
    "PendingWindow",
    "RangeCache",
    "RangeRead",
    "ReadResult",
    "SampleCache",
    "StaleRequestError",
    "Window",
    "WindowCache",
]
