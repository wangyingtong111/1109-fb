"""This module defines the `IoManager` class
which manages I/O for file objects connected to an existing gdb process
or pty.
"""
import logging
import os
import select
import time
from pprint import pformat
from typing import IO, Any, Dict, List, Optional, Sequence, Tuple, Union

from pygdbmi.constants import (
    DEFAULT_GDB_TIMEOUT_SEC,
    DEFAULT_TIME_TO_CHECK_FOR_ADDITIONAL_OUTPUT_SEC,
    USING_WINDOWS,
    GdbTimeoutError,
)
from pygdbmi.rawcapture import (
    DEFAULT_MAX_PENDING_BYTES,
    DEFAULT_MAX_RAW_BYTES,
    DEFAULT_MAX_RAW_RECORDS,
    RawStreamCapture,
)


if USING_WINDOWS:
    import msvcrt
    from ctypes import POINTER, WinError, byref, windll, wintypes  # type: ignore
    from ctypes.wintypes import BOOL, DWORD, HANDLE
else:
    import fcntl


__all__ = ["IoManager"]


logger = logging.getLogger(__name__)


class IoManager:
    def __init__(
        self,
        stdin: IO[bytes],
        stdout: IO[bytes],
        stderr: Optional[IO[bytes]],
        time_to_check_for_additional_output_sec: float = DEFAULT_TIME_TO_CHECK_FOR_ADDITIONAL_OUTPUT_SEC,
        max_pending_bytes: Optional[int] = DEFAULT_MAX_PENDING_BYTES,
        max_raw_records: Optional[int] = DEFAULT_MAX_RAW_RECORDS,
        max_raw_bytes: Optional[int] = DEFAULT_MAX_RAW_BYTES,
        encoding: str = "utf-8",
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
        self.raw_capture = RawStreamCapture(
            streams=self._incomplete_output,
            max_pending_bytes=max_pending_bytes,
            max_raw_records=max_raw_records,
            max_raw_bytes=max_raw_bytes,
            encoding=encoding,
        )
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
        include_raw: bool = False,
    ) -> List[Dict]:
        """Get response from GDB, and block while doing so. If GDB does not have any response ready to be read
        by timeout_sec, an exception is raised.

        Args:
            timeout_sec: Maximum time to wait for reponse. Must be >= 0. Will return after
            raise_error_on_timeout: Whether an exception should be raised if no response was found after timeout_sec
            include_raw: Add wire bytes, payload bytes and the full capture record
                to each parsed response.

        Returns:
            List of parsed GDB responses, returned from gdbmiparser.parse_response, with the
            additional key 'stream' which is either 'stdout' or 'stderr'. When
            include_raw is true, 'raw', 'payload_bytes' and 'raw_record' are
            also present.

        Raises:
            GdbTimeoutError: if response is not received within timeout_sec
            ValueError: if select returned unexpected file number
        """

        if timeout_sec < 0:
            logger.warning("timeout_sec was negative, replacing with 0")
            timeout_sec = 0

        if USING_WINDOWS:
            retval = self._get_responses_windows(timeout_sec, include_raw)
        else:
            retval = self._get_responses_unix(timeout_sec, include_raw)

        if not retval and raise_error_on_timeout:
            raise GdbTimeoutError(
                "Did not get response from gdb after %s seconds" % timeout_sec
            )

        else:
            return retval

    def _get_responses_windows(
        self, timeout_sec: float, include_raw: bool = False
    ) -> List[Dict]:
        """Get responses on windows. Assume no support for select and use a while loop."""
        timeout_time_sec = time.time() + timeout_sec
        responses = []
        while True:
            responses_list = []
            try:
                self.stdout.flush()
                raw_output = self.stdout.readline()
                responses_list = self._get_responses_list(
                    raw_output, "stdout", include_raw
                )
            except (OSError, ValueError):
                pass

            if self.stderr is not None:
                try:
                    self.stderr.flush()
                    raw_output = self.stderr.readline()
                    responses_list += self._get_responses_list(
                        raw_output, "stderr", include_raw
                    )
                except (OSError, ValueError):
                    pass

            responses += responses_list
            if timeout_sec == 0:
                break
            elif responses_list and self._allow_overwrite_timeout_times:
                timeout_time_sec = min(
                    time.time() + self.time_to_check_for_additional_output_sec,
                    timeout_time_sec,
                )
            elif time.time() > timeout_time_sec:
                break

        return responses

    def _get_responses_unix(
        self, timeout_sec: float, include_raw: bool = False
    ) -> List[Dict]:
        """Get responses on unix-like system. Use select to wait for output."""
        timeout_time_sec = time.time() + timeout_sec
        responses = []
        while True:
            select_timeout = timeout_time_sec - time.time()
            if select_timeout <= 0:
                select_timeout = 0
            events, _, _ = select.select(self.read_list, [], [], select_timeout)
            responses_list = None  # to avoid infinite loop if using Python 2
            for fileno in events:
                # new data is ready to read
                if fileno == self.stdout_fileno:
                    self.stdout.flush()
                    raw_output = self.stdout.read()
                    stream = "stdout"

                elif fileno == self.stderr_fileno:
                    assert self.stderr is not None
                    self.stderr.flush()
                    raw_output = self.stderr.read()
                    stream = "stderr"

                else:
                    raise ValueError(
                        "Developer error. Got unexpected file number %d" % fileno
                    )
                responses_list = self._get_responses_list(
                    raw_output, stream, include_raw
                )
                responses += responses_list

            if timeout_sec == 0:  # just exit immediately
                break

            elif responses_list and self._allow_overwrite_timeout_times:
                # update timeout time to potentially be closer to now to avoid lengthy wait times when nothing is being output by gdb
                timeout_time_sec = min(
                    time.time() + self.time_to_check_for_additional_output_sec,
                    timeout_time_sec,
                )

            elif time.time() > timeout_time_sec:
                break

        return responses

    def _get_responses_list(
        self, raw_output: bytes, stream: str, include_raw: bool = False
    ) -> List[Dict[Any, Any]]:
        """Get parsed response list from raw stream bytes.

        Args:
            raw_output: bytes read from gdb's stdout or stderr
            stream (str): either stdout or stderr
            include_raw: attach the byte-preserving capture record to each
                parsed response under the ``raw`` key
        """
        responses: List[Dict[Any, Any]] = []

        capture_records = self.raw_capture.feed(raw_output, stream)
        self._incomplete_output[stream] = self.raw_capture.pending_bytes(stream)

        for capture_record in capture_records:
            parsed_response = capture_record.get("parsed")
            if not parsed_response:
                continue

            public_response = dict(parsed_response)
            public_response["stream"] = stream
            if include_raw:
                public_response["raw"] = capture_record["wire_bytes"]
                public_response["raw_record"] = _public_capture_record(
                    capture_record
                )
                public_response["payload_bytes"] = capture_record[
                    "payload_bytes"
                ]

            logger.debug("%s", pformat(public_response))
            responses.append(public_response)

        return responses

    def get_raw_records(
        self,
        after_sequence: int = 0,
        limit: Optional[int] = None,
        include_pending: bool = False,
        streams: Optional[Sequence[str]] = None,
    ) -> List[Dict[str, Any]]:
        """Return retained byte-preserving records without removing them."""

        return self.raw_capture.get_records(
            after_sequence=after_sequence,
            limit=limit,
            include_pending=include_pending,
            streams=streams,
        )

    def get_capture_status(self) -> Dict[str, Any]:
        """Return limits, retained evidence and per-stream interruption status."""

        return self.raw_capture.get_status()

    def end_stream(
        self, stream: str, reason: str = "eof", interrupted: bool = False
    ) -> List[Dict[str, Any]]:
        """End one stream and expose any permanently missing tail."""

        records = self.raw_capture.end_stream(
            stream, reason=reason, interrupted=interrupted
        )
        self._incomplete_output[stream] = self.raw_capture.pending_bytes(stream)
        return records

    def finalize(
        self, reason: str = "gdb-process-exited", interrupted: bool = True
    ) -> List[Dict[str, Any]]:
        """End all known streams and return any newly classified tails."""

        records: List[Dict[str, Any]] = []
        for stream in self._incomplete_output:
            records += self.end_stream(
                stream, reason=reason, interrupted=interrupted
            )
        return records

    def write(
        self,
        mi_cmd_to_write: Union[str, List[str]],
        timeout_sec: float = DEFAULT_GDB_TIMEOUT_SEC,
        raise_error_on_timeout: bool = True,
        read_response: bool = True,
        include_raw: bool = False,
    ) -> List[Dict]:
        """Write to gdb process. Block while parsing responses from gdb for a maximum of timeout_sec.

        Args:
            mi_cmd_to_write: String to write to gdb. If list, it is joined by newlines.
            timeout_sec: Maximum number of seconds to wait for response before exiting. Must be >= 0.
            raise_error_on_timeout: If read_response is True, raise error if no response is received
            read_response: Block and read response. If there is a separate thread running, this can be false, and the reading thread read the output.
            include_raw: Add byte-preserving capture information to parsed
                responses.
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

        if USING_WINDOWS:
            # select not implemented in windows for pipes
            # assume it's always ready
            outputready = [self.stdin_fileno]
        else:
            _, outputready, _ = select.select([], self.write_list, [], timeout_sec)
        for fileno in outputready:
            if fileno == self.stdin_fileno:
                # ready to write
                try:
                    self.stdin.write(mi_cmd_to_write_nl.encode())  # type: ignore
                    # must flush, otherwise gdb won't realize there is data
                    # to evaluate, and we won't get a response
                    self.stdin.flush()  # type: ignore
                except ValueError as exc:
                    raise OSError("gdb subprocess stdin is closed") from exc
            else:
                logger.error("got unexpected fileno %d" % fileno)

        if read_response is True:
            return self.get_gdb_response(
                timeout_sec=timeout_sec,
                raise_error_on_timeout=raise_error_on_timeout,
                include_raw=include_raw,
            )

        else:
            return []


def _public_capture_record(record: Dict[str, Any]) -> Dict[str, Any]:
    """Copy a capture record without duplicating the parsed tree."""

    public_record = dict(record)
    public_record.pop("parsed", None)
    return public_record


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
