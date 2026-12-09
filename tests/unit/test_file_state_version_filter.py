"""Version filtering for editor notifications."""

import threading
from pathlib import Path

from leanclient.file_manager import FileState, LSPFileManager


def _manager(project: Path) -> LSPFileManager:
    manager = object.__new__(LSPFileManager)
    manager.project_path = project
    manager._notification_handlers = {}
    manager.opened_files = {}
    manager._close_condition = threading.Condition(threading.Lock())
    manager._recently_closed = set()
    LSPFileManager._setup_global_handlers(manager)
    return manager


def test_stale_diagnostics_and_progress_are_ignored(tmp_path: Path):
    """A notification for the previous version cannot overwrite the current
    candidate's state."""
    manager = _manager(tmp_path)
    path = "Foo.lean"
    uri = (tmp_path / path).as_uri()
    state = FileState(uri=uri, content="v2", version=2)
    state.reset_after_change()
    manager.opened_files[path] = state

    publish = manager._notification_handlers["textDocument/publishDiagnostics"]
    publish(
        {
            "params": {
                "uri": uri,
                "version": 1,
                "diagnostics": [{"message": "stale"}],
            }
        }
    )
    assert state.diagnostics == []
    assert not state.complete

    publish(
        {
            "params": {
                "uri": uri,
                "version": 2,
                "diagnostics": [{"message": "current"}],
            }
        }
    )
    assert state.diagnostics == [{"message": "current"}]
    assert state.diagnostics_version == 2

    progress = manager._notification_handlers["$/lean/fileProgress"]
    progress(
        {
            "params": {
                "textDocument": {"uri": uri, "version": 1},
                "processing": [{"kind": 2}],
            }
        }
    )
    assert not state.fatal_error
    assert state.current_processing == []

    progress(
        {
            "params": {
                "textDocument": {"uri": uri, "version": 2},
                "processing": [],
            }
        }
    )
    assert not state.processing
