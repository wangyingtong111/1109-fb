"""Compatibility import for the MI trace/context tracker."""

from pygdbmi.mi_context import *  # noqa: F401,F403
from pygdbmi.mi_context import (  # noqa: F401
    AttachmentContext,
    AttachmentTracker,
    EventRecord,
    EventContext,
    InferiorContext,
    MiContext,
    MiContextTracker,
    MiTrace,
    MiTraceRecorder,
    RunContext,
    StopLocation,
    ThreadContext,
    TraceEvent,
    TraceRecord,
    TraceRecorder,
    TraceReport,
)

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
