import json
import os
import sys
import tempfile
import subprocess
from contextlib import contextmanager
from os.path import abspath
from os.path import join as pjoin
from typing import TYPE_CHECKING, Any, Iterator, Mapping, Optional, Sequence
import warnings

from ._in_process import _in_proc_script_path

if TYPE_CHECKING:
    from typing import Protocol

    class SubprocessRunner(Protocol):
        """A protocol for the subprocess runner."""

        def __call__(
            self,
            cmd: Sequence[str],
            cwd: Optional[str] = None,
            extra_environ: Optional[Mapping[str, str]] = None,
        ) -> None:
            ...


def write_json(obj: Mapping[str, Any], path: str, **kwargs) -> None:
    with open(path, "w", encoding="utf-8") as f:
        json.dump(obj, f, **kwargs)


def read_json(path: str) -> Mapping[str, Any]:
    with open(path, encoding="utf-8") as f:
        return json.load(f)


class BuildBackendWarning(UserWarning):
    """Will be emitted for every UserWarning emitted by the hook process."""


class BackendUnavailable(Exception):
    """Will be raised if the backend cannot be imported in the hook process."""

    def __init__(
        self,
        traceback: str,
        message: Optional[str] = None,
        backend_name: Optional[str] = None,
        backend_path: Optional[Sequence[str]] = None,
    ) -> None:
        # Preserving arg order for the sake of API backward compatibility.
        self.backend_name = backend_name
        self.backend_path = backend_path
        self.traceback = traceback or ""
        super().__init__(
            f"{message or 'Error while importing backend'}"
            + (f"\n\nTraceback:\n{self.traceback}" if self.traceback else "")
        )


class HookMissing(Exception):
    """Will be raised on missing hooks (if a fallback can't be used)."""

    def __init__(self, hook_name: str) -> None:
        super().__init__(hook_name)
        self.hook_name = hook_name


class HookCallError(Exception):
    """Base class for failures while running a hook in a subprocess.

    The two concrete subclasses describe the two, fundamentally different ways
    a hook call can go wrong once it has been handed to a subprocess runner:

    * :class:`SubprocessRunnerError` -- the runner itself failed before there
      is any reason to believe the hook ran. The call is safe to retry.
    * :class:`HookResultUnavailable` -- the hook process ran, but the JSON
      result could not be read back. The hook may already have produced its
      output, so the caller must inspect the relevant directories rather than
      blindly retrying.

    Every instance carries the ``hook_name`` and, when applicable, the
    directory paths the hook was supposed to write to together with the files
    that appeared there during the call.
    """

    #: Whether simply calling the hook again is expected to be safe.
    retryable: bool = False

    def __init__(
        self,
        hook_name: str,
        message: str,
        target_dirs: Optional[Sequence[str]] = None,
        new_artifacts: Optional[Sequence[str]] = None,
    ) -> None:
        self.hook_name = hook_name
        self.target_dirs = list(target_dirs or [])
        self.new_artifacts = list(new_artifacts or [])
        super().__init__(message)


class SubprocessRunnerError(HookCallError):
    """Raised when the subprocess runner fails before the hook can have run.

    Nothing was written to any of the hook's output directories, so there is
    no ambiguity about partial results: calling the hook again is safe.

    The original exception raised by the runner is preserved as
    :attr:`__cause__` (and also available on :attr:`runner_error`), so the
    backend/runner error is never lost and callers never have to parse terminal
    output to understand what happened.
    """

    retryable = True

    def __init__(
        self,
        hook_name: str,
        runner_error: BaseException,
        target_dirs: Optional[Sequence[str]] = None,
    ) -> None:
        self.runner_error = runner_error
        super().__init__(
            hook_name,
            f"Subprocess runner failed before the {hook_name!r} hook could "
            "run; the call can be retried",
            target_dirs=target_dirs,
        )


class HookResultUnavailable(HookCallError):
    """Raised when the hook ran but its JSON result could not be read back.

    The subprocess runner reported success (or a hook failure with output),
    but ``output.json`` is missing or unreadable. The hook may have completed
    and written its real artifacts before the result was lost, so retrying is
    not safe in general.

    :attr:`new_artifacts` lists the files that appeared in the hook's output
    directories during the call. When it is non-empty, the hook very likely
    succeeded and these paths should be checked instead of rebuilding. When it
    is empty alongside a runner failure, the situation is genuinely unknown.
    The original read error, if any, is kept on :attr:`result_error` and as
    :attr:`__cause__`.
    """

    retryable = False

    def __init__(
        self,
        hook_name: str,
        target_dirs: Sequence[str],
        new_artifacts: Sequence[str],
        result_error: Optional[BaseException] = None,
    ) -> None:
        self.result_error = result_error
        if new_artifacts:
            message = (
                f"The {hook_name!r} hook ran and produced output, but its JSON "
                "result could not be read back; inspect new_artifacts rather "
                "than retrying"
            )
        else:
            message = (
                f"The {hook_name!r} hook may have run, but its JSON result "
                "could not be read back and no new artifacts were found; "
                "inspect the target directories before retrying"
            )
        super().__init__(hook_name, message, target_dirs, new_artifacts)


class UnsupportedOperation(Exception):
    """May be raised by build_sdist if the backend indicates that it can't."""

    def __init__(self, traceback: str) -> None:
        self.traceback = traceback


def default_subprocess_runner(
    cmd: Sequence[str],
    cwd: Optional[str] = None,
    extra_environ: Optional[Mapping[str, str]] = None,
) -> None:
    """The default method of calling the wrapper subprocess.

    This uses :func:`subprocess.run` under the hood.
    """
    env = os.environ.copy()
    if extra_environ:
        env.update(extra_environ)

    subprocess.run(cmd, cwd=cwd, env=env, check=True)


def quiet_subprocess_runner(
    cmd: Sequence[str],
    cwd: Optional[str] = None,
    extra_environ: Optional[Mapping[str, str]] = None,
) -> None:
    """Call the subprocess while suppressing output.

    This uses :func:`subprocess.run` with `stdout=PIPE, stderr=STDOUT` under the hood.
    """
    env = os.environ.copy()
    if extra_environ:
        env.update(extra_environ)

    # Capturing output in case it fails (available on the exception object)
    subprocess.run(
        cmd,
        cwd=cwd,
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        check=True,
    )


def norm_and_check(source_tree: str, requested: str) -> str:
    """Normalise and check a backend path.

    Ensure that the requested backend path is specified as a relative path,
    and resolves to a location under the given source tree.

    Return an absolute version of the requested path.
    """
    if os.path.isabs(requested):
        raise ValueError("paths must be relative")

    abs_source = os.path.abspath(source_tree)
    abs_requested = os.path.normpath(os.path.join(abs_source, requested))
    norm_source = os.path.normcase(abs_source)
    norm_requested = os.path.normcase(abs_requested)
    if os.path.commonpath([norm_source, norm_requested]) != norm_source:
        raise ValueError("paths must be inside source tree")

    return abs_requested


# Hook keyword arguments that name directories the backend writes artifacts to.
_HOOK_OUTPUT_DIR_KWARGS = (
    "wheel_directory",
    "sdist_directory",
    "metadata_directory",
)


def _hook_target_dirs(kwargs: Mapping[str, Any]) -> Sequence[str]:
    """Return the existing output directories a hook may write into."""
    dirs = []
    for name in _HOOK_OUTPUT_DIR_KWARGS:
        path = kwargs.get(name)
        if path and os.path.isdir(path):
            dirs.append(path)
    return dirs


def _snapshot_dirs(dirs: Sequence[str]) -> Mapping[str, set]:
    """Record the files currently present in each output directory."""
    snapshot = {}
    for directory in dirs:
        snapshot[directory] = set()
        for root, _dirnames, filenames in os.walk(directory):
            for filename in filenames:
                snapshot[directory].add(
                    os.path.relpath(pjoin(root, filename), directory)
                )
    return snapshot


def _new_artifacts(
    dirs: Sequence[str], snapshot: Mapping[str, set]
) -> Sequence[str]:
    """Return absolute paths of files created in the output directories."""
    created = []
    for directory in dirs:
        current = _snapshot_dirs([directory]).get(directory, set())
        for relpath in sorted(current - snapshot.get(directory, set())):
            created.append(pjoin(directory, relpath))
    return created


class BuildBackendHookCaller:
    """A wrapper to call the build backend hooks for a source directory."""

    def __init__(
        self,
        source_dir: str,
        build_backend: str,
        backend_path: Optional[Sequence[str]] = None,
        runner: Optional["SubprocessRunner"] = None,
        python_executable: Optional[str] = None,
    ) -> None:
        """
        :param source_dir: The source directory to invoke the build backend for
        :param build_backend: The build backend spec
        :param backend_path: Additional path entries for the build backend spec
        :param runner: The :ref:`subprocess runner <Subprocess Runners>` to use
        :param python_executable:
            The Python executable used to invoke the build backend
        """
        if runner is None:
            runner = default_subprocess_runner

        self.source_dir = abspath(source_dir)
        self.build_backend = build_backend
        if backend_path:
            backend_path = [norm_and_check(self.source_dir, p) for p in backend_path]
        self.backend_path = backend_path
        self._subprocess_runner = runner
        if not python_executable:
            python_executable = sys.executable
        self.python_executable = python_executable

    @contextmanager
    def subprocess_runner(self, runner: "SubprocessRunner") -> Iterator[None]:
        """A context manager for temporarily overriding the default
        :ref:`subprocess runner <Subprocess Runners>`.

        :param runner: The new subprocess runner to use within the context.

        .. warning::

            This context manager temporarily mutates the hook caller instance and
            is not thread-safe. Callers that need to run hooks concurrently
            should create separate :class:`BuildBackendHookCaller` instances, or
            provide the subprocess runner when constructing the caller.

        .. code-block:: python

            hook_caller = BuildBackendHookCaller(...)
            with hook_caller.subprocess_runner(quiet_subprocess_runner):
                ...
        """
        prev = self._subprocess_runner
        self._subprocess_runner = runner
        try:
            yield
        finally:
            self._subprocess_runner = prev

    def _supported_features(self) -> Sequence[str]:
        """Return the list of optional features supported by the backend."""
        return self._call_hook("_supported_features", {})

    def get_requires_for_build_wheel(
        self,
        config_settings: Optional[Mapping[str, Any]] = None,
    ) -> Sequence[str]:
        """Get additional dependencies required for building a wheel.

        :param config_settings: The configuration settings for the build backend
        :returns: A list of :pep:`dependency specifiers <508>`.

        .. admonition:: Fallback

            If the build backend does not defined a hook with this name, an
            empty list will be returned.
        """
        return self._call_hook(
            "get_requires_for_build_wheel", {"config_settings": config_settings}
        )

    def prepare_metadata_for_build_wheel(
        self,
        metadata_directory: str,
        config_settings: Optional[Mapping[str, Any]] = None,
        _allow_fallback: bool = True,
    ) -> str:
        """Prepare a ``*.dist-info`` folder with metadata for this project.

        :param metadata_directory: The directory to write the metadata to
        :param config_settings: The configuration settings for the build backend
        :param _allow_fallback:
            Whether to allow the fallback to building a wheel and extracting
            the metadata from it. Should be passed as a keyword argument only.

        :returns: Name of the newly created subfolder within
                  ``metadata_directory``, containing the metadata.

        .. admonition:: Fallback

            If the build backend does not define a hook with this name and
            ``_allow_fallback`` is truthy, the backend will be asked to build a
            wheel via the ``build_wheel`` hook and the dist-info extracted from
            that will be returned.
        """
        return self._call_hook(
            "prepare_metadata_for_build_wheel",
            {
                "metadata_directory": abspath(metadata_directory),
                "config_settings": config_settings,
                "_allow_fallback": _allow_fallback,
            },
        )

    def build_wheel(
        self,
        wheel_directory: str,
        config_settings: Optional[Mapping[str, Any]] = None,
        metadata_directory: Optional[str] = None,
    ) -> str:
        """Build a wheel from this project.

        :param wheel_directory: The directory to write the wheel to
        :param config_settings: The configuration settings for the build backend
        :param metadata_directory: The directory to reuse existing metadata from
        :returns:
            The name of the newly created wheel within ``wheel_directory``.

        .. admonition:: Interaction with fallback

            If the ``build_wheel`` hook was called in the fallback for
            :meth:`prepare_metadata_for_build_wheel`, the build backend would
            not be invoked. Instead, the previously built wheel will be copied
            to ``wheel_directory`` and the name of that file will be returned.
        """
        if metadata_directory is not None:
            metadata_directory = abspath(metadata_directory)
        return self._call_hook(
            "build_wheel",
            {
                "wheel_directory": abspath(wheel_directory),
                "config_settings": config_settings,
                "metadata_directory": metadata_directory,
            },
        )

    def get_requires_for_build_editable(
        self,
        config_settings: Optional[Mapping[str, Any]] = None,
    ) -> Sequence[str]:
        """Get additional dependencies required for building an editable wheel.

        :param config_settings: The configuration settings for the build backend
        :returns: A list of :pep:`dependency specifiers <508>`.

        .. admonition:: Fallback

            If the build backend does not defined a hook with this name, an
            empty list will be returned.
        """
        return self._call_hook(
            "get_requires_for_build_editable", {"config_settings": config_settings}
        )

    def prepare_metadata_for_build_editable(
        self,
        metadata_directory: str,
        config_settings: Optional[Mapping[str, Any]] = None,
        _allow_fallback: bool = True,
    ) -> str:
        """Prepare a ``*.dist-info`` folder with metadata for this project.

        :param metadata_directory: The directory to write the metadata to
        :param config_settings: The configuration settings for the build backend
        :param _allow_fallback:
            Whether to allow the fallback to building a wheel and extracting
            the metadata from it. Should be passed as a keyword argument only.
        :returns: Name of the newly created subfolder within
                  ``metadata_directory``, containing the metadata.

        .. admonition:: Fallback

            If the build backend does not define a hook with this name and
            ``_allow_fallback`` is truthy, the backend will be asked to build a
            wheel via the ``build_editable`` hook and the dist-info
            extracted from that will be returned.
        """
        return self._call_hook(
            "prepare_metadata_for_build_editable",
            {
                "metadata_directory": abspath(metadata_directory),
                "config_settings": config_settings,
                "_allow_fallback": _allow_fallback,
            },
        )

    def build_editable(
        self,
        wheel_directory: str,
        config_settings: Optional[Mapping[str, Any]] = None,
        metadata_directory: Optional[str] = None,
    ) -> str:
        """Build an editable wheel from this project.

        :param wheel_directory: The directory to write the wheel to
        :param config_settings: The configuration settings for the build backend
        :param metadata_directory: The directory to reuse existing metadata from
        :returns:
            The name of the newly created wheel within ``wheel_directory``.

        .. admonition:: Interaction with fallback

            If the ``build_editable`` hook was called in the fallback for
            :meth:`prepare_metadata_for_build_editable`, the build backend
            would not be invoked. Instead, the previously built wheel will be
            copied to ``wheel_directory`` and the name of that file will be
            returned.
        """
        if metadata_directory is not None:
            metadata_directory = abspath(metadata_directory)
        return self._call_hook(
            "build_editable",
            {
                "wheel_directory": abspath(wheel_directory),
                "config_settings": config_settings,
                "metadata_directory": metadata_directory,
            },
        )

    def get_requires_for_build_sdist(
        self,
        config_settings: Optional[Mapping[str, Any]] = None,
    ) -> Sequence[str]:
        """Get additional dependencies required for building an sdist.

        :returns: A list of :pep:`dependency specifiers <508>`.
        """
        return self._call_hook(
            "get_requires_for_build_sdist", {"config_settings": config_settings}
        )

    def build_sdist(
        self,
        sdist_directory: str,
        config_settings: Optional[Mapping[str, Any]] = None,
    ) -> str:
        """Build an sdist from this project.

        :returns:
            The name of the newly created sdist within ``sdist_directory``.
        """
        return self._call_hook(
            "build_sdist",
            {
                "sdist_directory": abspath(sdist_directory),
                "config_settings": config_settings,
            },
        )

    def _call_hook(self, hook_name: str, kwargs: Mapping[str, Any]) -> Any:
        extra_environ = {"_PYPROJECT_HOOKS_BUILD_BACKEND": self.build_backend}

        if self.backend_path:
            extra_environ["_PYPROJECT_HOOKS_BACKEND_PATH_JSON"] = json.dumps(
                self.backend_path
            )

        target_dirs = _hook_target_dirs(kwargs)
        before = _snapshot_dirs(target_dirs)

        with tempfile.TemporaryDirectory() as td:
            hook_input = {"kwargs": kwargs}
            write_json(hook_input, pjoin(td, "input.json"), indent=2)

            output_path = pjoin(td, "output.json")
            runner_error = None
            try:
                # Run the hook in a subprocess
                with _in_proc_script_path() as script:
                    python = self.python_executable
                    self._subprocess_runner(
                        [python, abspath(str(script)), hook_name, td],
                        cwd=self.source_dir,
                        extra_environ=extra_environ,
                    )
            except BaseException as exc:
                runner_error = exc

            artifacts = _new_artifacts(target_dirs, before)

            # A runner that fails before the hook ever ran cannot have produced
            # anything in the output directories. That is the only unambiguously
            # retryable case; pre-existing files are ignored via the snapshot.
            if runner_error is not None and not artifacts and not os.path.exists(
                output_path
            ):
                raise SubprocessRunnerError(
                    hook_name, runner_error, target_dirs=target_dirs
                ) from runner_error

            try:
                data = read_json(output_path)
            except (OSError, ValueError) as exc:
                # The hook got far enough to leave output behind (or the runner
                # failed after launching it), but the JSON result is gone. The
                # real artifacts, if any, must be checked rather than rebuilt.
                raise HookResultUnavailable(
                    hook_name,
                    target_dirs=target_dirs,
                    new_artifacts=artifacts,
                    result_error=exc,
                ) from (runner_error or exc)

            if runner_error is not None:
                # The runner complained but a complete result was still written;
                # trust the structured result and surface what happened on it.
                raise runner_error

            if data.get("unsupported"):
                raise UnsupportedOperation(data.get("traceback", ""))
            if data.get("no_backend"):
                raise BackendUnavailable(
                    data.get("traceback", ""),
                    message=data.get("backend_error", ""),
                    backend_name=self.build_backend,
                    backend_path=self.backend_path,
                )
            if data.get("hook_missing"):
                raise HookMissing(data.get("missing_hook_name") or hook_name)

            for w in data.get("warnings", []):
                warnings.warn_explicit(
                    message=w["message"],
                    category=BuildBackendWarning,
                    filename=w["filename"],
                    lineno=w["lineno"],
                )
            return data["return_val"]
