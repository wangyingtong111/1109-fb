from pantograph.server import Server

__all__ = [
    "Server",
    "AmbiguousArchiveError",
    "ArchiveRecord",
    "ArchiveStore",
    "GoalRecoveryService",
    "RecoveryStatus",
    "Restoration",
    "ReplClient",
    "RestoreSelection",
    "SharedFileCache",
]

_RECOVERY_EXPORTS = {
    "AmbiguousArchiveError",
    "ArchiveRecord",
    "ArchiveStore",
    "GoalRecoveryService",
    "RecoveryStatus",
    "Restoration",
    "ReplClient",
    "RestoreSelection",
    "SharedFileCache",
}


def __getattr__(name: str):
    if name in _RECOVERY_EXPORTS:
        from pantograph import recovery

        return getattr(recovery, name)
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
