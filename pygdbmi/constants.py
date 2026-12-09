import os


__all__ = [
    "DEFAULT_GDB_TIMEOUT_SEC",
    "DEFAULT_TIME_TO_CHECK_FOR_ADDITIONAL_OUTPUT_SEC",
    "DEFAULT_SESSION_MAX_PENDING_REQUESTS",
    "DEFAULT_SESSION_MAX_EVENTS",
    "GdbTimeoutError",
    "GdbSessionCapacityError",
    "USING_WINDOWS",
]


DEFAULT_GDB_TIMEOUT_SEC = 1
DEFAULT_TIME_TO_CHECK_FOR_ADDITIONAL_OUTPUT_SEC = 0.2
DEFAULT_SESSION_MAX_PENDING_REQUESTS = 64
DEFAULT_SESSION_MAX_EVENTS = 1024
USING_WINDOWS = os.name == "nt"


class GdbTimeoutError(ValueError):
    """Raised when no response is recieved from gdb after the timeout has been triggered"""

    pass


class GdbSessionCapacityError(RuntimeError):
    """Raised when a bounded MI session cannot accept more work or events."""

    pass
