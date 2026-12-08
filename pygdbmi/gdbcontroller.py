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
    DEFAULT_SHARED_IMAGE_WINDOW,
    DEFAULT_TIME_TO_CHECK_FOR_ADDITIONAL_OUTPUT_SEC,
)
from pygdbmi.IoManager import IoManager
from pygdbmi.shared_images import (
    ImageLookupResult,
    LoadListComparison,
    SharedImageRecord,
    SharedImageRegistry,
    StopRecord,
)


__all__ = ["GdbController"]


DEFAULT_GDB_LAUNCH_COMMAND = ["gdb", "--nx", "--quiet", "--interpreter=mi3"]
logger = logging.getLogger(__name__)


class GdbController:
    def __init__(
        self,
        command: Optional[List[str]] = None,
        time_to_check_for_additional_output_sec: float = DEFAULT_TIME_TO_CHECK_FOR_ADDITIONAL_OUTPUT_SEC,
        *,
        track_shared_images: bool = True,
        shared_image_window: Optional[int] = DEFAULT_SHARED_IMAGE_WINDOW,
        shared_image_max_stops: Optional[int] = None,
    ) -> None:
        """
        Run gdb as a subprocess. Send commands and receive structured output.
        Create new object, along with a gdb subprocess

        Args:
            command: Command to run in shell to spawn new gdb subprocess
            time_to_check_for_additional_output_sec: When parsing responses, wait this amout of time before exiting (exits before timeout is reached to save time). If <= 0, full timeout time is used.
            track_shared_images: Consume ``=library-loaded``, 
                ``=library-unloaded`` and stop notifications into
                ``shared_image_registry`` as responses are read.
            shared_image_window: Maximum number of shared-image load records
                kept by the registry. ``None`` keeps all history. 
            shared_image_max_stops: Maximum number of stop records kept by the
                registry. Defaults to ``shared_image_window``.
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
        self.shared_image_registry: Optional[SharedImageRegistry] = None
        if track_shared_images:
            self.shared_image_registry = SharedImageRegistry(
                window_size=shared_image_window,
                max_stops=shared_image_max_stops,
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
        if self.shared_image_registry is not None:
            self.shared_image_registry.clear()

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
        self._observe_shared_images(responses)
        return responses

    def write(
        self,
        mi_cmd_to_write: Union[str, List[str]],
        timeout_sec: float = DEFAULT_GDB_TIMEOUT_SEC,
        raise_error_on_timeout: bool = True,
        read_response: bool = True,
    ) -> List[Dict]:
        """Write command to gdb. See IoManager.write() for details"""
        responses = self.io_manager.write(
            mi_cmd_to_write, timeout_sec, raise_error_on_timeout, read_response
        )
        self._observe_shared_images(responses)
        return responses

    @property
    def shared_images(self) -> Optional[SharedImageRegistry]:
        """The shared-image registry, or ``None`` if tracking is disabled."""
        return self.shared_image_registry

    @property
    def image_registry(self) -> Optional[SharedImageRegistry]:
        """Alias for :attr:`shared_images`."""
        return self.shared_image_registry

    def _observe_shared_images(self, responses: List[Dict[str, Any]]) -> None:
        if self.shared_image_registry is None or not responses:
            return
        try:
            self.shared_image_registry.observe(responses)
        except Exception:  # pragma: no cover - malformed debugger payload
            logger.exception("Could not update the shared-image registry")

    def get_shared_images(self) -> List[SharedImageRecord]:
        """Return all retained shared-image load records."""
        if self.shared_image_registry is None:
            return []
        return self.shared_image_registry.records

    def get_shared_image_stops(self) -> List[StopRecord]:
        """Return all retained stops in semantic order."""
        if self.shared_image_registry is None:
            return []
        return self.shared_image_registry.stops

    def lookup_shared_image(
        self,
        address: Optional[Union[int, str]] = None,
        *,
        at: Optional[Union[int, str, StopRecord]] = None,
        file_name: Optional[str] = None,
    ) -> Optional[ImageLookupResult]:
        """Resolve an address at a stop ordinal/record."""
        if self.shared_image_registry is None:
            return None
        return self.shared_image_registry.lookup(
            address, at=at, file_name=file_name
        )

    def lookup_shared_image_by_filename(
        self,
        file_name: str,
        *,
        at: Optional[Union[int, str, StopRecord]] = None,
    ) -> List[SharedImageRecord]:
        """Look up retained image loads by file name."""
        if self.shared_image_registry is None:
            return []
        return self.shared_image_registry.lookup_by_filename(file_name, at=at)

    def record_shared_image_stop(
        self,
        address: Optional[Union[int, str]],
        *,
        thread_id: Optional[str] = None,
        thread_group: Optional[str] = None,
        reason: Optional[str] = None,
        frame: Optional[Dict[str, Any]] = None,
        raw: Optional[Dict[str, Any]] = None,
        ordinal: Optional[int] = None,
    ) -> Optional[StopRecord]:
        """Attach a register-derived PC to a stop observation."""
        if self.shared_image_registry is None:
            return None
        return self.shared_image_registry.record_stop(
            address,
            thread_id=thread_id,
            thread_group=thread_group,
            reason=reason,
            frame=frame,
            raw=raw,
            ordinal=ordinal,
        )

    def reconcile_shared_images(
        self,
        value: Any,
        *,
        adopt: bool = False,
        fill_missing_ranges: bool = True,
    ) -> Optional[LoadListComparison]:
        """Compare active records with GDB's shared-library load list."""
        if self.shared_image_registry is None:
            return None
        return self.shared_image_registry.reconcile_load_list(
            value, adopt=adopt, fill_missing_ranges=fill_missing_ranges
        )

    def exit(self) -> None:
        """Terminate gdb process"""
        if self.gdb_process:
            self.gdb_process.terminate()
            self.gdb_process.wait()
            self.gdb_process.communicate()
        self.gdb_process = None
        return None
