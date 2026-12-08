"""This module defines the `GdbController` class
which runs gdb as a subprocess and can write to it and read from it to get
structured output.
"""

import logging
import shutil
import subprocess
import time
from typing import Any, Dict, List, Optional, Union

from pygdbmi.constants import (
    DEFAULT_GDB_TIMEOUT_SEC,
    DEFAULT_TIME_TO_CHECK_FOR_ADDITIONAL_OUTPUT_SEC,
)
from pygdbmi.IoManager import IoManager, TerminationResult


__all__ = ["GdbController", "TerminationResult"]


DEFAULT_GDB_LAUNCH_COMMAND = ["gdb", "--nx", "--quiet", "--interpreter=mi3"]
logger = logging.getLogger(__name__)


class GdbController:
    def __init__(
        self,
        command: Optional[List[str]] = None,
        time_to_check_for_additional_output_sec: float = DEFAULT_TIME_TO_CHECK_FOR_ADDITIONAL_OUTPUT_SEC,
    ) -> None:
        """
        Run gdb as a subprocess. Send commands and receive structured output.
        Create new object, along with a gdb subprocess

        Args:
            command: Command to run in shell to spawn new gdb subprocess
            time_to_check_for_additional_output_sec: When parsing responses, wait this amout of time before exiting (exits before timeout is reached to save time). If <= 0, full timeout time is used.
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
        self.io_manager.set_process(self.gdb_process)
        return self.gdb_process.pid

    def get_gdb_response(
        self,
        timeout_sec: float = DEFAULT_GDB_TIMEOUT_SEC,
        raise_error_on_timeout: bool = True,
    ) -> List[Dict]:
        """Get gdb response. See IoManager.get_gdb_response() for details"""
        if self.gdb_process is None:
            raise OSError("GDB process is not running")
        return self.io_manager.get_gdb_response(timeout_sec, raise_error_on_timeout)

    def write(
        self,
        mi_cmd_to_write: Union[str, List[str]],
        timeout_sec: float = DEFAULT_GDB_TIMEOUT_SEC,
        raise_error_on_timeout: bool = True,
        read_response: bool = True,
    ) -> List[Dict]:
        """Write command to gdb. See IoManager.write() for details"""
        if self.gdb_process is None:
            raise OSError("GDB process is not running")
        return self.io_manager.write(
            mi_cmd_to_write, timeout_sec, raise_error_on_timeout, read_response
        )

    def exit(
        self,
        timeout_sec: float = DEFAULT_GDB_TIMEOUT_SEC,
        **kwargs: Any,
    ) -> TerminationResult:
        """Request GDB to exit and drain both output streams.

        Unlike the previous implementation, this waits for both stdout and
        stderr independently, so a diagnostic written to one stream after GDB
        has closed the other is not lost.  Complete MI records are only
        returned once; partial records are reported per stream.

        ``timeout_sec`` is the caller's upper bound for GDB to finish by
        itself.  If it expires the process is terminated as part of cleanup and
        the returned status remains ``timeout``.  ``wait_timeout_sec`` and
        ``timeout`` are accepted as aliases.
        """
        if "wait_timeout_sec" in kwargs:
            timeout_sec = kwargs.pop("wait_timeout_sec")
        if "timeout" in kwargs:
            timeout_sec = kwargs.pop("timeout")
        if kwargs:
            raise TypeError("Unexpected arguments: %s" % ", ".join(kwargs))
        if timeout_sec < 0:
            logger.warning("timeout_sec was negative, replacing with 0")
            timeout_sec = 0

        process = self.gdb_process
        if process is None:
            result = TerminationResult(
                {
                    "status": "not_running",
                    "reason": "no_process",
                    "complete": True,
                    "timed_out": False,
                    "process_exited": True,
                    "returncode": None,
                    "exit_code": None,
                    "responses": [],
                    "records": [],
                    "final_responses": [],
                    "stdout": [],
                    "stderr": [],
                    "diagnostics": [],
                    "incomplete": {"stdout": None, "stderr": None},
                    "incomplete_output": {"stdout": None, "stderr": None},
                    "incomplete_fragments": {},
                    "pending_requests": [],
                    "pending": [],
                    "unanswered_requests": [],
                    "pending_request_count": 0,
                    "pending_tokens": [],
                    "pending_commands": [],
                    "last_stop": None,
                    "last_stop_point": None,
                    "last_stop_thread": None,
                    "last_termination_event": None,
                    "thread_id": None,
                    "last_thread_id": None,
                    "last_result": None,
                    "last_response": None,
                    "final_query": None,
                    "last_query": None,
                }
            )
            result["summary"] = {
                "status": result["status"],
                "complete": result["complete"],
                "timed_out": result["timed_out"],
                "last_stop": None,
                "final_query": None,
                "pending_requests": [],
                "incomplete": result["incomplete"],
            }
            return result

        self.io_manager.set_process(process)
        start = time.monotonic()
        responses: List[Dict[str, Any]] = []
        timed_out = False
        terminated = False
        killed = False

        if process.poll() is None:
            try:
                self.io_manager.write_raw("-gdb-exit", timeout_sec=0, internal=True)
            except (OSError, ValueError):
                logger.debug("could not send -gdb-exit", exc_info=True)

        summary = self.io_manager.drain(timeout_sec)
        responses.extend(summary["responses"])
        timed_out = bool(summary["timed_out"])
        if (
            not timed_out
            and summary["complete"]
            and process.poll() is None
        ):
            remaining = timeout_sec - (time.monotonic() - start)
            if remaining > 0:
                try:
                    process.wait(timeout=remaining)
                except subprocess.TimeoutExpired:
                    timed_out = True

        if process.poll() is None:
            timed_out = True
            terminated = True
            process.terminate()
            self._wait_or_kill(process)

        trailing_timeout = max(
            float(self.time_to_check_for_additional_output_sec), 0.0
        )
        trailing = self.io_manager.drain(trailing_timeout)
        responses.extend(trailing["responses"])

        if process.poll() is None:
            killed = True
            try:
                process.kill()
            except OSError:
                pass
            try:
                process.wait(timeout=0.2)
            except subprocess.TimeoutExpired:
                pass

        try:
            process.wait(timeout=0.2)
        except subprocess.TimeoutExpired:
            killed = True
            try:
                process.kill()
            except OSError:
                pass
            process.wait()

        returncode = process.poll()
        self.io_manager.close()
        self.gdb_process = None

        if timed_out:
            status = "timeout"
        elif process.poll() is not None:
            status = "exited"
        else:
            status = "running"

        complete = self.io_manager._streams_are_closed()
        result = self.io_manager.termination_summary(
            responses,
            status=status,
            complete=complete,
            timed_out=timed_out,
            process_exited=process.poll() is not None,
        )
        result.update(
            {
                "status": status,
                "reason": (
                    "exit_timeout"
                    if timed_out
                    else "process_exited"
                    if status == "exited"
                    else status
                ),
                "timed_out": timed_out,
                "process_exited": process.poll() is not None,
                "returncode": returncode,
                "terminated": terminated,
                "killed": killed,
                "cleanup": {
                    "terminated": terminated,
                    "killed": killed,
                    "returncode": returncode,
                },
            }
        )
        result["summary"]["status"] = result["status"]
        result["summary"]["timed_out"] = result["timed_out"]
        return result

    @staticmethod
    def _wait_or_kill(process: subprocess.Popen) -> None:
        try:
            process.wait(timeout=0.2)
        except subprocess.TimeoutExpired:
            try:
                process.kill()
            except OSError:
                pass
            try:
                process.wait(timeout=0.2)
            except subprocess.TimeoutExpired:
                pass

    def terminate(
        self,
        timeout_sec: float = DEFAULT_GDB_TIMEOUT_SEC,
        **kwargs: Any,
    ) -> TerminationResult:
        """Alias for :meth:`exit`."""
        return self.exit(timeout_sec=timeout_sec, **kwargs)

    def drain(self, timeout_sec: float = 0.0) -> TerminationResult:
        """Drain output without requesting GDB to exit."""
        if self.gdb_process is None:
            return self.exit(timeout_sec=0)
        self.io_manager.set_process(self.gdb_process)
        return self.io_manager.drain(timeout_sec)
