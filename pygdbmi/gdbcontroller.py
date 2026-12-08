"""This module defines the `GdbController` class
which runs gdb as a subprocess and can write to it and read from it to get
structured output.
"""

import logging
import shutil
import subprocess
from typing import Any, Dict, List, Optional, Union

from pygdbmi.constants import (
    DEFAULT_GDB_TIMEOUT_SEC,
    DEFAULT_TIME_TO_CHECK_FOR_ADDITIONAL_OUTPUT_SEC,
)
from pygdbmi.IoManager import IoManager
from pygdbmi.mi_context import (
    AttachmentContext,
    MiTraceRecorder,
    ThreadContext,
    TraceEvent,
    TraceReport,
)


__all__ = ["GdbController"]


DEFAULT_GDB_LAUNCH_COMMAND = ["gdb", "--nx", "--quiet", "--interpreter=mi3"]
logger = logging.getLogger(__name__)


class GdbController:
    def __init__(
        self,
        command: Optional[List[str]] = None,
        time_to_check_for_additional_output_sec: float = DEFAULT_TIME_TO_CHECK_FOR_ADDITIONAL_OUTPUT_SEC,
        trace: Optional[MiTraceRecorder] = None,
        max_windows: Optional[int] = None,
        max_events: Optional[int] = None,
    ) -> None:
        """
        Run gdb as a subprocess. Send commands and receive structured output.
        Create new object, along with a gdb subprocess

        Args:
            command: Command to run in shell to spawn new gdb subprocess
            time_to_check_for_additional_output_sec: When parsing responses, wait this amout of time before exiting (exits before timeout is reached to save time). If <= 0, full timeout time is used.
            trace: Optional MI trace recorder. By default a new recorder is created.
            max_windows: Keep at most this many attachment/run windows in the
                trace. Older windows, threads and associated events are released.
            max_events: Optional limit on retained trace events.
        Returns:
            New GdbController object
        """

        if command is None:
            command = DEFAULT_GDB_LAUNCH_COMMAND

        if not any([("--interpreter=mi" in c) for c in command]):
            logger.warning(
                "Adding `--interpreter=mi3` (or similar) is recommended to get structured output. "
                + "See https://sourceware.org/gdb/onlinedocs/gdb/Mode-Options.html#Mode-Options."
            )
        self.abs_gdb_path = None  # abs path to gdb executable
        self.command: List[str] = command
        self.time_to_check_for_additional_output_sec = (
            time_to_check_for_additional_output_sec
        )
        if trace is None:
            trace = MiTraceRecorder(max_windows=max_windows, max_events=max_events)
        if max_windows is not None:
            trace.max_windows = max_windows
        if max_events is not None:
            trace.max_events = max_events
        self.trace_recorder = trace
        self.trace = trace
        self.mi_trace = trace
        self.context_tracker = trace
        self.gdb_process: Optional[subprocess.Popen] = None
        self._allow_overwrite_timeout_times = (
            self.time_to_check_for_additional_output_sec > 0
        )
        gdb_path = command[0]
        if not gdb_path:
            raise ValueError("a valid path to gdb must be specified")

        else:
            abs_gdb_path = shutil.which(gdb_path)
            if abs_gdb_path is None:
                raise ValueError(
                    'gdb executable could not be resolved from "%s"' % gdb_path
                )

            else:
                self.abs_gdb_path = abs_gdb_path

        self.spawn_new_gdb_subprocess()

    def spawn_new_gdb_subprocess(self) -> int:
        """Spawn a new gdb subprocess with the arguments supplied to the object
        during initialization. If gdb subprocess already exists, terminate it before
        spanwing a new one.
        Return int: gdb process id
        """
        if self.gdb_process:
            logger.debug(
                "Killing current gdb subprocess (pid %d)" % self.gdb_process.pid
            )
            self.exit()

        logger.debug(f'Launching gdb: {" ".join(self.command)}')

        # Use pipes to the standard streams
        self.gdb_process = subprocess.Popen(
            self.command,
            shell=False,
            stdout=subprocess.PIPE,
            stdin=subprocess.PIPE,
            stderr=subprocess.PIPE,
            bufsize=0,
        )

        assert self.gdb_process.stdin is not None
        assert self.gdb_process.stdout is not None
        self.io_manager = IoManager(
            self.gdb_process.stdin,
            self.gdb_process.stdout,
            self.gdb_process.stderr,
            self.time_to_check_for_additional_output_sec,
        )
        self.trace_recorder.reset()
        return self.gdb_process.pid

    def get_gdb_response(
        self,
        timeout_sec: float = DEFAULT_GDB_TIMEOUT_SEC,
        raise_error_on_timeout: bool = True,
    ) -> List[Dict]:
        """Get gdb response. See IoManager.get_gdb_response() for details"""
        responses = self.io_manager.get_gdb_response(
            timeout_sec, raise_error_on_timeout
        )
        self.trace_recorder.observe_responses(responses)
        return responses

    def write(
        self,
        mi_cmd_to_write: Union[str, List[str]],
        timeout_sec: float = DEFAULT_GDB_TIMEOUT_SEC,
        raise_error_on_timeout: bool = True,
        read_response: bool = True,
    ) -> List[Dict]:
        """Write command to gdb. See IoManager.write() for details"""
        self.trace_recorder.observe_command(mi_cmd_to_write)
        responses = self.io_manager.write(
            mi_cmd_to_write, timeout_sec, raise_error_on_timeout, read_response
        )
        if read_response:
            self.trace_recorder.observe_responses(responses)
        return responses

    def exit(self) -> None:
        """Terminate gdb process"""
        self.trace_recorder.close_session()
        if self.gdb_process:
            self.gdb_process.terminate()
            self.gdb_process.wait()
            self.gdb_process.communicate()
        self.gdb_process = None
        return None

    # ------------------------------------------------------------------
    # MI trace / attachment context helpers
    # ------------------------------------------------------------------
    def get_trace_report(self) -> TraceReport:
        """Return a snapshot report of MI events and attachment contexts."""
        return self.trace_recorder.report()

    def trace_report(self) -> TraceReport:
        return self.trace_recorder.report()

    def get_trace(self) -> TraceReport:
        return self.trace_recorder.report()

    def get_event_context(self, record: Any) -> Optional[TraceEvent]:
        """Resolve a trace event id/record back to its attachment epoch."""
        return self.trace_recorder.get_event_context(record)

    def resolve_event(self, record: Any) -> Optional[TraceEvent]:
        return self.trace_recorder.resolve(record)

    def get_event_attribution(self, record: Any) -> Optional[TraceEvent]:
        return self.trace_recorder.resolve(record)

    def get_mi_context(self, record: Any) -> Optional[TraceEvent]:
        return self.trace_recorder.resolve(record)

    def get_context(
        self, context_id: Union[int, str, None]
    ) -> Optional[AttachmentContext]:
        return self.trace_recorder.get_context(context_id)

    def get_thread_context(
        self,
        thread_id: Union[str, int],
        context_id: Union[int, str, None] = None,
        inferior_id: Optional[str] = None,
    ) -> Optional[ThreadContext]:
        return self.trace_recorder.get_thread_context(
            thread_id,
            context_id=context_id,
            inferior_id=inferior_id,
        )

    def get_thread_owner(
        self,
        thread_id: Union[str, int],
        context_id: Union[int, str, None] = None,
        inferior_id: Optional[str] = None,
    ) -> Optional[AttachmentContext]:
        return self.trace_recorder.get_thread_owner(
            thread_id, context_id=context_id, inferior_id=inferior_id
        )

    def latest_context(self) -> Optional[AttachmentContext]:
        return self.trace_recorder.latest_context

    def prune_trace(self, keep_windows: Optional[int] = None) -> None:
        self.trace_recorder.prune(keep_windows=keep_windows)
