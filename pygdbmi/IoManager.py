"""This module defines the `IoManager` class
which manages I/O for file objects connected to an existing gdb process
or pty.
"""
import errno
import logging
import os
import re
import select
import time
from pprint import pformat
from typing import IO, Any, Dict, List, Optional, Tuple, Union

from pygdbmi import gdbmiparser
from pygdbmi.constants import (
    DEFAULT_GDB_TIMEOUT_SEC,
    DEFAULT_TIME_TO_CHECK_FOR_ADDITIONAL_OUTPUT_SEC,
    USING_WINDOWS,
    GdbTimeoutError,
)


if USING_WINDOWS:
    import msvcrt
    from ctypes import POINTER, WinError, byref, windll, wintypes  # type: ignore
    from ctypes.wintypes import BOOL, DWORD, HANDLE
else:
    import fcntl


__all__ = ["IoManager", "TerminationResult"]


logger = logging.getLogger(__name__)


_READ_CHUNK_SIZE = 65536
_POLL_INTERVAL_SEC = 0.01
_WINDOWS_BROKEN_PIPE_ERRORS = {109, 232, 233}
_MI_TOKEN_RE = re.compile(r"^\s*(\d+)")


def _is_closed(file_obj: IO) -> bool:
    try:
        return bool(file_obj.closed)
    except Exception:
        return False


class TerminationResult(dict):
    """A termination summary whose fields are also available as attributes."""

    def __getattr__(self, name: str) -> Any:
        try:
            return self[name]
        except KeyError:
            raise AttributeError(name) from None


class IoManager:
    def __init__(
        self,
        stdin: IO[bytes],
        stdout: IO[bytes],
        stderr: Optional[IO[bytes]],
        time_to_check_for_additional_output_sec: float = DEFAULT_TIME_TO_CHECK_FOR_ADDITIONAL_OUTPUT_SEC,
    ) -> None:
        """
        Manage I/O for file objects created before calling this class
        This can be useful if the gdb process is managed elsewhere, or if a
        pty is used.
        """

        self.stdin = stdin
        self.stdout = stdout
        self.stderr = stderr

        self.stdin_fileno = self.stdin.fileno()
        self.stdout_fileno = self.stdout.fileno()
        self.stderr_fileno = self.stderr.fileno() if self.stderr else -1

        self.read_list: List[int] = []
        if self.stdout:
            self.read_list.append(self.stdout_fileno)
        self.write_list = [self.stdin_fileno]

        self._incomplete_output: Dict[str, Any] = {"stdout": None, "stderr": None}
        self._stream_eof: Dict[str, bool] = {
            "stdout": False,
            "stderr": self.stderr is None,
        }
        self._stream_bytes: Dict[str, int] = {"stdout": 0, "stderr": 0}
        self._pending_requests: List[Dict[str, Any]] = []
        self._request_counter = 0
        self._response_sequence = 0
        self._last_response: Optional[Dict[str, Any]] = None
        self._last_result: Optional[Dict[str, Any]] = None
        self._last_query: Optional[Dict[str, Any]] = None
        self._last_stop: Optional[Dict[str, Any]] = None
        self._last_termination_event: Optional[Dict[str, Any]] = None
        self._process: Optional[Any] = None
        self._closed = False
        self.time_to_check_for_additional_output_sec = (
            time_to_check_for_additional_output_sec
        )
        self._allow_overwrite_timeout_times = (
            self.time_to_check_for_additional_output_sec > 0
        )
        _make_non_blocking(self.stdout)
        if self.stderr:
            _make_non_blocking(self.stderr)

    def get_gdb_response(
        self,
        timeout_sec: float = DEFAULT_GDB_TIMEOUT_SEC,
        raise_error_on_timeout: bool = True,
    ) -> List[Dict]:
        """Get response from GDB, and block while doing so. If GDB does not have any response ready to be read
        by timeout_sec, an exception is raised.

        Args:
            timeout_sec: Maximum time to wait for reponse. Must be >= 0. Will return after
            raise_error_on_timeout: Whether an exception should be raised if no response was found after timeout_sec

        Returns:
            List of parsed GDB responses, returned from gdbmiparser.parse_response, with the
            additional key 'stream' which is either 'stdout' or 'stderr'

        Raises:
            GdbTimeoutError: if response is not received within timeout_sec
            ValueError: if select returned unexpected file number
        """

        if timeout_sec < 0:
            logger.warning("timeout_sec was negative, replacing with 0")
            timeout_sec = 0

        if USING_WINDOWS:
            retval = self._get_responses_windows(timeout_sec)
        else:
            retval = self._get_responses_unix(timeout_sec)

        if not retval and raise_error_on_timeout:
            raise GdbTimeoutError(
                "Did not get response from gdb after %s seconds" % timeout_sec
            )

        else:
            return retval

    def _get_responses_windows(
        self, timeout_sec: float, drain: bool = False
    ) -> List[Dict]:
        """Get responses on windows. Assume no support for select and use a while loop.

        ``drain`` keeps both streams open independently.  It only finishes when
        both streams reached EOF or the caller's deadline expired.  This matters
        when GDB has already closed stdout but has not yet flushed its last
        stderr record.
        """
        deadline = time.monotonic() + timeout_sec
        responses: List[Dict] = []
        while True:
            responses_list: List[Dict] = []
            raw_output, _ = self._read_stream_windows("stdout")
            if raw_output:
                responses_list += self._get_responses_list(raw_output, "stdout")

            if self.stderr is not None:
                raw_output, _ = self._read_stream_windows("stderr")
                if raw_output:
                    responses_list += self._get_responses_list(raw_output, "stderr")

            responses += responses_list
            now = time.monotonic()

            if self._streams_are_closed():
                break
            if timeout_sec == 0:
                break

            if drain:
                if self._process_exited() and self._streams_are_closed():
                    break
                if now >= deadline:
                    break
            else:
                if responses_list and self._allow_overwrite_timeout_times:
                    deadline = min(
                        now + self.time_to_check_for_additional_output_sec, deadline
                    )
                if now >= deadline:
                    break

            if not responses_list:
                remaining = deadline - time.monotonic()
                if remaining > 0:
                    time.sleep(min(_POLL_INTERVAL_SEC, remaining))

        return responses

    def _observe_response(self, response: Dict[str, Any]) -> None:
        self._response_sequence += 1
        self._last_response = response

        if response.get("type") == "result":
            request = self._resolve_pending_request(response)
            self._last_result = response
            if response.get("message") not in ("exit", "running"):
                stop = request.get("stop") if request else None
                if stop is None:
                    stop = self._last_stop
                self._last_query = {
                    "command": request.get("command") if request else None,
                    "token": request.get("token") if request else None,
                    "response": response,
                    "stop": stop,
                    "thread_id": self._thread_id_from_stop(stop),
                }
            return

        if response.get("type") == "notify" and response.get("message") == "stopped":
            payload = response.get("payload")
            reason = payload.get("reason") if isinstance(payload, dict) else None
            if isinstance(reason, str) and reason.startswith("exited"):
                self._last_termination_event = {
                    "reason": reason,
                    "stream": response.get("stream"),
                    "sequence": self._response_sequence,
                    "response": response,
                }
                return
            stop: Dict[str, Any] = {}
            if isinstance(payload, dict):
                stop.update(payload)
            thread_id = self._thread_id_from_payload(payload)
            stop["thread_id"] = thread_id
            stop["thread-id"] = (
                payload.get("thread-id", thread_id) if isinstance(payload, dict) else thread_id
            )
            stop["stream"] = response.get("stream")
            stop["sequence"] = self._response_sequence
            stop["response"] = response
            self._last_stop = stop

    @staticmethod
    def _thread_id_from_payload(payload: Any) -> Optional[str]:
        if not isinstance(payload, dict):
            return None
        thread_id = payload.get("thread-id")
        if thread_id is not None:
            return str(thread_id)
        stopped_threads = payload.get("stopped-threads")
        if isinstance(stopped_threads, list) and stopped_threads:
            return str(stopped_threads[0])
        return None

    def _thread_id_from_stop(
        self, stop: Optional[Dict[str, Any]]
    ) -> Optional[str]:
        if not stop:
            return None
        thread_id = stop.get("thread_id")
        return str(thread_id) if thread_id is not None else None

    def _register_request(self, text: str, internal: bool = False) -> None:
        for line in text.splitlines():
            command = line.strip()
            if not command:
                continue
            match = _MI_TOKEN_RE.match(command)
            token = int(match.group(1)) if match else None
            self._request_counter += 1
            self._pending_requests.append(
                {
                    "request_id": self._request_counter,
                    "command": command,
                    "token": token,
                    "written_at": time.time(),
                    "internal": internal,
                    "stop": self._last_stop,
                }
            )

    def _resolve_pending_request(
        self, response: Dict[str, Any]
    ) -> Optional[Dict[str, Any]]:
        token = response.get("token")
        request: Optional[Dict[str, Any]] = None

        if token is not None:
            for candidate in self._pending_requests:
                if candidate.get("token") == token:
                    request = candidate
                    break
        elif response.get("message") == "exit":
            for candidate in self._pending_requests:
                command = str(candidate.get("command", "")).lower()
                if "gdb-exit" in command or command.startswith("quit"):
                    request = candidate
                    break
        else:
            for candidate in self._pending_requests:
                if not candidate.get("internal"):
                    request = candidate
                    break

        if request is not None:
            self._pending_requests.remove(request)
            request = dict(request)
            request["state"] = "answered"
            request["response"] = response
        return request

    def _pending_request_report(
        self, include_internal: bool = False
    ) -> List[Dict[str, Any]]:
        report: List[Dict[str, Any]] = []
        now = time.time()
        for request in self._pending_requests:
            if request.get("internal") and not include_internal:
                continue
            item = dict(request)
            item["state"] = "pending"
            item["status"] = "no_response"
            written_at = item.get("written_at")
            if isinstance(written_at, (int, float)):
                item["age_sec"] = max(0.0, now - written_at)
            report.append(item)
        return report

    def drain(self, timeout_sec: float = 0.0) -> TerminationResult:
        """Read both streams independently until EOF or ``timeout_sec``.

        Only records that have not been returned by a previous read are
        included.  Partial records remain buffered per stream and are exposed
        in the returned summary instead of being parsed as complete records.
        """
        if timeout_sec < 0:
            logger.warning("timeout_sec was negative, replacing with 0")
            timeout_sec = 0

        deadline = time.monotonic() + timeout_sec
        if USING_WINDOWS:
            responses = self._get_responses_windows(timeout_sec, drain=True)
        else:
            responses = self._get_responses_unix(timeout_sec, drain=True)

        complete = self._streams_are_closed()
        process_exited = self._process_exited()
        timed_out = not complete and (
            timeout_sec == 0 or time.monotonic() >= deadline
        )
        if timed_out:
            status = "timeout"
        elif complete or process_exited:
            status = "exited"
        else:
            status = "unknown"
        return self.termination_summary(
            responses,
            status=status,
            complete=complete,
            timed_out=timed_out,
            process_exited=process_exited,
        )

    def termination_summary(
        self,
        responses: List[Dict[str, Any]],
        status: str = "unknown",
        complete: Optional[bool] = None,
        timed_out: bool = False,
        process_exited: Optional[bool] = None,
    ) -> TerminationResult:
        """Build a structured report for the records drained by this call."""
        if complete is None:
            complete = self._streams_are_closed()
        if process_exited is None:
            process_exited = self._process_exited()

        stdout_responses = [
            response
            for response in responses
            if response.get("stream") == "stdout"
        ]
        stderr_responses = [
            response
            for response in responses
            if response.get("stream") == "stderr"
        ]
        incomplete = {
            stream: self._incomplete_output.get(stream)
            for stream in ("stdout", "stderr")
        }
        incomplete_fragments = {
            stream: fragment
            for stream, fragment in incomplete.items()
            if fragment
        }
        streams: Dict[str, Dict[str, Any]] = {}
        for stream in ("stdout", "stderr"):
            file_obj = self.stdout if stream == "stdout" else self.stderr
            streams[stream] = {
                "eof": self._stream_eof[stream],
                "closed": file_obj is None or _is_closed(file_obj),
                "bytes": self._stream_bytes[stream],
                "incomplete": incomplete[stream],
                "responses": (
                    stdout_responses if stream == "stdout" else stderr_responses
                ),
            }

        pending_requests = self._pending_request_report()
        all_pending_requests = self._pending_request_report(include_internal=True)
        pending_tokens = [request.get("token") for request in pending_requests]
        pending_commands = [request.get("command") for request in pending_requests]
        last_stop = self._last_stop
        last_stop_thread = self._thread_id_from_stop(last_stop)
        final_query = self._final_query_report()

        diagnostics = [
            response
            for response in responses
            if response.get("stream") == "stderr"
            or response.get("type") == "log"
        ]

        result = TerminationResult(
            {
                "status": status,
                "reason": (
                    "process_exited"
                    if status == "exited"
                    else "exit_timeout"
                    if status == "timeout"
                    else status
                ),
                "complete": bool(complete),
                "timed_out": bool(timed_out),
                "process_exited": bool(process_exited),
                "returncode": self._returncode(),
                "exit_code": self._returncode(),
                "responses": responses,
                "records": responses,
                "final_responses": responses,
                "stdout": stdout_responses,
                "stderr": stderr_responses,
                "stdout_records": stdout_responses,
                "stderr_records": stderr_responses,
                "diagnostics": diagnostics,
                "output_end_diagnostics": diagnostics,
                "incomplete": incomplete,
                "incomplete_output": incomplete,
                "incomplete_fragments": incomplete_fragments,
                "incomplete_text": {
                    stream: fragment.decode(errors="replace") if fragment else None
                    for stream, fragment in incomplete.items()
                },
                "streams": streams,
                "pending_requests": pending_requests,
                "pending": pending_requests,
                "unanswered_requests": pending_requests,
                "pending_request_count": len(pending_requests),
                "pending_tokens": pending_tokens,
                "pending_commands": pending_commands,
                "all_pending_requests": all_pending_requests,
                "last_stop": last_stop,
                "last_stop_point": last_stop,
                "last_stop_thread": last_stop_thread,
                "last_termination_event": self._last_termination_event,
                "thread_id": last_stop_thread,
                "last_thread_id": last_stop_thread,
                "last_result": self._last_result,
                "last_response": self._last_response,
                "final_query": final_query,
                "last_query": final_query,
                "response_sequence": self._response_sequence,
            }
        )
        result["summary"] = {
            "status": result["status"],
            "complete": result["complete"],
            "timed_out": result["timed_out"],
            "last_stop": result["last_stop"],
            "final_query": result["final_query"],
            "pending_requests": result["pending_requests"],
            "incomplete": result["incomplete"],
        }
        return result

    def _final_query_report(self) -> Optional[Dict[str, Any]]:
        if self._last_query is None:
            return None
        response = self._last_query.get("response")
        result: Dict[str, Any] = {}
        if isinstance(response, dict):
            result.update(response)
        result.update(
            {
                "command": self._last_query.get("command"),
                "request_token": self._last_query.get("token"),
                "stop": self._last_query.get("stop"),
                "thread_id": self._last_query.get("thread_id"),
                "response": response,
            }
        )
        return result

    def _returncode(self) -> Optional[int]:
        if self._process is None:
            return None
        try:
            return self._process.poll()
        except Exception:
            return None

    def close(self) -> None:
        """Close the pipe handles.  The owning process must already be reaped."""
        if self._closed:
            return
        for file_obj in (self.stdout, self.stderr, self.stdin):
            if file_obj is None:
                continue
            try:
                file_obj.close()
            except Exception:
                pass
        self._closed = True

    def _get_responses_unix(
        self, timeout_sec: float, drain: bool = False
    ) -> List[Dict]:
        """Get responses on unix-like system. Use select to wait for output."""
        deadline = time.monotonic() + timeout_sec
        responses: List[Dict] = []
        while True:
            active_fds = self._active_read_fds()
            if not active_fds:
                break

            select_timeout = deadline - time.monotonic()
            if select_timeout < 0:
                select_timeout = 0
            events, _, _ = select.select(active_fds, [], [], select_timeout)
            responses_list: List[Dict] = []
            for fileno in events:
                if fileno == self.stdout_fileno:
                    stream = "stdout"
                elif fileno == self.stderr_fileno:
                    stream = "stderr"
                else:
                    raise ValueError(
                        "Developer error. Got unexpected file number %d" % fileno
                    )

                raw_output, _ = self._read_stream_unix(stream)
                if raw_output:
                    responses_list += self._get_responses_list(raw_output, stream)

            responses += responses_list
            now = time.monotonic()

            if self._streams_are_closed():
                break
            if timeout_sec == 0:  # just exit immediately
                break

            if drain:
                if self._process_exited() and self._streams_are_closed():
                    break
                if now >= deadline:
                    break
            else:
                if responses_list and self._allow_overwrite_timeout_times:
                    # update timeout time to potentially be closer to now to avoid
                    # lengthy wait times when nothing is being output by gdb
                    deadline = min(
                        now + self.time_to_check_for_additional_output_sec, deadline
                    )
                if now >= deadline:
                    break

        return responses

    def set_process(self, process: Any) -> None:
        """Associate this manager with the process that owns the streams."""
        self._process = process

    def _process_exited(self) -> bool:
        if self._process is None:
            return False
        try:
            return self._process.poll() is not None
        except Exception:
            return False

    def _streams_are_closed(self) -> bool:
        return all(self._stream_eof.values())

    def _active_read_fds(self) -> List[int]:
        active: List[int] = []
        if not self._stream_eof["stdout"]:
            active.append(self.stdout_fileno)
        if self.stderr is not None and not self._stream_eof["stderr"]:
            active.append(self.stderr_fileno)
        return active

    def _mark_stream_eof(self, stream: str) -> None:
        self._stream_eof[stream] = True

    def _read_stream_windows(
        self, stream: str
    ) -> Tuple[Optional[bytes], bool]:
        if self._stream_eof[stream]:
            return None, True
        file_obj = self.stdout if stream == "stdout" else self.stderr
        if file_obj is None:
            self._mark_stream_eof(stream)
            return None, True

        try:
            raw_output = os.read(file_obj.fileno(), _READ_CHUNK_SIZE)
        except (BlockingIOError, InterruptedError):
            return None, False
        except OSError as exc:
            if exc.errno in (errno.EAGAIN, errno.EWOULDBLOCK):
                return None, False
            if (
                getattr(exc, "winerror", None) in _WINDOWS_BROKEN_PIPE_ERRORS
                or self._process_exited()
            ):
                self._mark_stream_eof(stream)
                return None, True
            logger.debug("error reading %s: %s", stream, exc)
            return None, False
        except ValueError:
            self._mark_stream_eof(stream)
            return None, True

        if not raw_output:
            self._mark_stream_eof(stream)
            return None, True

        self._stream_bytes[stream] += len(raw_output)
        return raw_output.replace(b"\r", b"\n"), False

    def _read_stream_unix(self, stream: str) -> Tuple[Optional[bytes], bool]:
        if self._stream_eof[stream]:
            return None, True
        file_obj = self.stdout if stream == "stdout" else self.stderr
        if file_obj is None:
            self._mark_stream_eof(stream)
            return None, True

        try:
            raw_output = os.read(file_obj.fileno(), _READ_CHUNK_SIZE)
        except (BlockingIOError, InterruptedError):
            return None, False
        except OSError as exc:
            if exc.errno in (errno.EAGAIN, errno.EWOULDBLOCK):
                return None, False
            logger.debug("error reading %s: %s", stream, exc)
            self._mark_stream_eof(stream)
            return None, True
        except ValueError:
            self._mark_stream_eof(stream)
            return None, True

        if not raw_output:
            self._mark_stream_eof(stream)
            return None, True

        self._stream_bytes[stream] += len(raw_output)
        return raw_output, False

    def _get_responses_list(
        self, raw_output: bytes, stream: str
    ) -> List[Dict[Any, Any]]:
        """Get parsed response list from string output
        Args:
            raw_output (unicode): gdb output to parse
            stream (str): either stdout or stderr
        """
        responses: List[Dict[Any, Any]] = []

        (_new_output, self._incomplete_output[stream],) = _buffer_incomplete_responses(
            raw_output, self._incomplete_output.get(stream)
        )

        if not _new_output:
            return responses

        response_list = list(
            filter(lambda x: x, _new_output.decode(errors="replace").split("\n"))
        )  # remove blank lines

        # parse each response from gdb into a dict, and store in a list
        for response in response_list:
            if gdbmiparser.response_is_finished(response):
                pass
            else:
                parsed_response = gdbmiparser.parse_response(response)
                parsed_response["stream"] = stream

                logger.debug("%s", pformat(parsed_response))

                responses.append(parsed_response)
                self._observe_response(parsed_response)

        return responses

    def write(
        self,
        mi_cmd_to_write: Union[str, List[str]],
        timeout_sec: float = DEFAULT_GDB_TIMEOUT_SEC,
        raise_error_on_timeout: bool = True,
        read_response: bool = True,
    ) -> List[Dict]:
        """Write to gdb process. Block while parsing responses from gdb for a maximum of timeout_sec.

        Args:
            mi_cmd_to_write: String to write to gdb. If list, it is joined by newlines.
            timeout_sec: Maximum number of seconds to wait for response before exiting. Must be >= 0.
            raise_error_on_timeout: If read_response is True, raise error if no response is received
            read_response: Block and read response. If there is a separate thread running, this can be false, and the reading thread read the output.
        Returns:
            List of parsed gdb responses if read_response is True, otherwise []
        Raises:
            TypeError: if mi_cmd_to_write is not valid
        """
        # self.verify_valid_gdb_subprocess()
        if timeout_sec < 0:
            logger.warning("timeout_sec was negative, replacing with 0")
            timeout_sec = 0

        # Ensure proper type of the mi command
        if isinstance(mi_cmd_to_write, str):
            mi_cmd_to_write_str = mi_cmd_to_write
        elif isinstance(mi_cmd_to_write, list):
            mi_cmd_to_write_str = "\n".join(mi_cmd_to_write)
        else:
            raise TypeError(
                "The gdb mi command must a be str or list. Got "
                + str(type(mi_cmd_to_write))
            )

        logger.debug("writing: %s", mi_cmd_to_write)

        if not mi_cmd_to_write_str.endswith("\n"):
            mi_cmd_to_write_nl = mi_cmd_to_write_str + "\n"
        else:
            mi_cmd_to_write_nl = mi_cmd_to_write_str

        self.write_raw(
            mi_cmd_to_write_nl,
            timeout_sec=timeout_sec,
            internal=False,
        )

        if read_response is True:
            return self.get_gdb_response(
                timeout_sec=timeout_sec, raise_error_on_timeout=raise_error_on_timeout
            )

        else:
            return []

    def write_raw(
        self, mi_cmd_to_write_nl: str, timeout_sec: float = 0, internal: bool = False
    ) -> bool:
        """Write a command without reading its response.

        ``internal`` requests are omitted from the caller-facing pending
        request report but are still matched to their MI result.
        """
        if not mi_cmd_to_write_nl.endswith("\n"):
            mi_cmd_to_write_nl += "\n"
        if USING_WINDOWS:
            # select not implemented in windows for pipes
            # assume it's always ready
            outputready = [self.stdin_fileno]
        else:
            _, outputready, _ = select.select([], self.write_list, [], timeout_sec)
        wrote = False
        for fileno in outputready:
            if fileno == self.stdin_fileno:
                # ready to write
                self.stdin.write(mi_cmd_to_write_nl.encode())  # type: ignore
                # must flush, otherwise gdb won't realize there is data
                # to evaluate, and we won't get a response
                self.stdin.flush()  # type: ignore
                wrote = True
            else:
                logger.error("got unexpected fileno %d" % fileno)

        if wrote:
            self._register_request(mi_cmd_to_write_nl, internal=internal)
        return wrote


def _buffer_incomplete_responses(
    raw_output: Optional[bytes], buf: Optional[bytes]
) -> Tuple[Optional[bytes], Optional[bytes]]:
    """It is possible for some of gdb's output to be read before it completely finished its response.
    In that case, a partial mi response was read, which cannot be parsed into structured data.
    We want to ALWAYS parse complete mi records. To do this, we store a buffer of gdb's
    output if the output did not end in a newline.

    Args:
        raw_output: Contents of the gdb mi output
        buf (str): Buffered gdb response from the past. This is incomplete and needs to be prepended to
        gdb's next output.

    Returns:
        (raw_output, buf)
    """

    if raw_output:
        if buf:
            # concatenate buffer and new output
            raw_output = b"".join([buf, raw_output])
            buf = None

        if b"\n" not in raw_output:
            # newline was not found, so assume output is incomplete and store in buffer
            buf = raw_output
            raw_output = None

        elif not raw_output.endswith(b"\n"):
            # raw output doesn't end in a newline, so store everything after the last newline (if anything)
            # in the buffer, and parse everything before it
            remainder_offset = raw_output.rindex(b"\n") + 1
            buf = raw_output[remainder_offset:]
            raw_output = raw_output[:remainder_offset]

    return (raw_output, buf)


def _make_non_blocking(file_obj: IO) -> None:
    """make file object non-blocking
    Windows doesn't have the fcntl module, but someone on
    stack overflow supplied this code as an answer, and it works
    http://stackoverflow.com/a/34504971/2893090"""

    if USING_WINDOWS:
        LPDWORD = POINTER(DWORD)
        PIPE_NOWAIT = wintypes.DWORD(0x00000001)

        SetNamedPipeHandleState = windll.kernel32.SetNamedPipeHandleState
        SetNamedPipeHandleState.argtypes = [HANDLE, LPDWORD, LPDWORD, LPDWORD]
        SetNamedPipeHandleState.restype = BOOL

        h = msvcrt.get_osfhandle(file_obj.fileno())  # type: ignore

        res = windll.kernel32.SetNamedPipeHandleState(h, byref(PIPE_NOWAIT), None, None)
        if res == 0:
            raise ValueError(WinError())

    else:
        # Set the file status flag (F_SETFL) on the pipes to be non-blocking
        # so we can attempt to read from a pipe with no new data without locking
        # the program up
        fcntl.fcntl(file_obj, fcntl.F_SETFL, os.O_NONBLOCK)
