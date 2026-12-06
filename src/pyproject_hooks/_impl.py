import json
import os
import sys
import tempfile
import subprocess
import hashlib
import shutil
from contextlib import contextmanager
from os.path import abspath
from os.path import join as pjoin
from typing import TYPE_CHECKING, Any, Dict, Iterator, Mapping, Optional, Sequence, Union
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


class UnsupportedOperation(Exception):
    """May be raised by build_sdist if the backend indicates that it can't."""

    def __init__(self, traceback: str) -> None:
        self.traceback = traceback


ARTIFACT_SDIST = "sdist"
ARTIFACT_WHEEL = "wheel"

FILE_CREATED = "created"
FILE_MODIFIED = "modified"
FILE_UNCHANGED = "unchanged"
FILE_REMOVED = "removed"

_SDIST_SUFFIXES = (
    ".tar.gz",
    ".tgz",
    ".tar.bz2",
    ".tbz2",
    ".tar.xz",
    ".txz",
    ".tar.lz",
    ".tar.z",
    ".tar.Z",
    ".zip",
)


def _sha256_file(path: str) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _snapshot_output_directory(directory: str) -> Dict[str, tuple]:
    """Snapshot every file under ``directory`` as ``(size, mtime_ns, sha256)``.

    The snapshot lets a tracked build call tell files created or touched by
    the current call apart from publishing records that already existed.
    """
    snapshot: Dict[str, tuple] = {}
    if not os.path.isdir(directory):
        return snapshot
    for root, _dirnames, filenames in os.walk(directory):
        for filename in filenames:
            path = pjoin(root, filename)
            try:
                stat_result = os.stat(path)
                state = (
                    stat_result.st_size,
                    stat_result.st_mtime_ns,
                    _sha256_file(path),
                )
            except OSError:
                continue
            relpath = os.path.relpath(path, directory)
            snapshot[os.path.normcase(relpath)] = state
    return snapshot


def _diff_snapshots(
    before: Mapping[str, tuple], after: Mapping[str, tuple], directory: str
) -> "list[TrackedFile]":
    """Return :class:`TrackedFile` records for files added, changed or removed."""
    records = []
    for key, after_state in after.items():
        path = abspath(pjoin(directory, key))
        before_state = before.get(key)
        if before_state is None:
            status = FILE_CREATED
        elif before_state != after_state:
            status = FILE_MODIFIED
        else:
            continue
        size, _mtime_ns, sha256 = after_state
        records.append(TrackedFile(path, status, size=size, sha256=sha256))
    for key, before_state in before.items():
        if key not in after:
            path = abspath(pjoin(directory, key))
            size, _mtime_ns, sha256 = before_state
            records.append(TrackedFile(path, FILE_REMOVED, size=size, sha256=sha256))
    return records


def _preexisting_paths(
    before: Mapping[str, tuple], after: Mapping[str, tuple], directory: str
) -> "list[str]":
    """Absolute paths of files present before the call and still present."""
    return [
        abspath(pjoin(directory, key))
        for key in sorted(before)
        if key in after
    ]


def _remove_output_path(path: str) -> None:
    """Remove a file or directory left by a failed hook attempt."""
    if os.path.isdir(path) and not os.path.islink(path):
        shutil.rmtree(path)
    else:
        os.remove(path)


def _looks_like_sdist_archive(name: str) -> bool:
    lowered = name.lower()
    return any(lowered.endswith(suffix) for suffix in _SDIST_SUFFIXES)


class TrackedFile:
    """A file observed in an output directory during a tracked build call.

    :ivar path: Absolute path of the file.
    :ivar name: Basename of the file.
    :ivar status: One of ``created``, ``modified``, ``unchanged`` or
        ``removed``.
    :ivar role: Why the file belongs to this call, e.g.
        ``failed_sdist_output``, ``wheel_output`` or ``sdist_output``.
    :ivar size: File size in bytes when known.
    :ivar sha256: Hexadecimal SHA-256 digest of the content when known.
    """

    def __init__(
        self,
        path: str,
        status: str,
        role: Optional[str] = None,
        size: Optional[int] = None,
        sha256: Optional[str] = None,
    ) -> None:
        self.path = abspath(path)
        self.name = os.path.basename(self.path)
        self.status = status
        self.role = role
        self.size = size
        self.sha256 = sha256

    @property
    def filename(self) -> str:
        return self.name

    @property
    def is_sdist_archive(self) -> bool:
        return _looks_like_sdist_archive(self.name)

    @property
    def action(self) -> str:
        return self.status

    @property
    def hash(self) -> Optional[str]:
        return self.sha256

    @property
    def file(self) -> str:
        return self.path

    def to_dict(self) -> Dict[str, Any]:
        return {
            "path": self.path,
            "name": self.name,
            "status": self.status,
            "action": self.status,
            "role": self.role,
            "size": self.size,
            "sha256": self.sha256,
            "is_sdist_archive": self.is_sdist_archive,
        }

    def __repr__(self) -> str:
        return (
            f"TrackedFile(name={self.name!r}, status={self.status!r}, "
            f"role={self.role!r})"
        )


class BuildResult:
    """Outcome of an explicitly requested build with sdist-to-wheel fallback.

    Returned by
    :meth:`BuildBackendHookCaller.build_sdist_with_wheel_fallback` and its
    aliases. The legacy :meth:`BuildBackendHookCaller.build_sdist` and
    :meth:`BuildBackendHookCaller.build_wheel` entry points keep returning the
    backend-chosen artifact name as a plain string; this object additionally
    records the attribution of the published artifact and the files the call
    created or touched.

    The most commonly used attributes are:

    :ivar name: Name of the publishable artifact produced by this call,
        exactly as returned by the backend hook.
    :ivar path: Absolute path of that artifact.
    :ivar kind: ``"sdist"`` when the source build succeeded, ``"wheel"``
        when the explicit fallback was used.
    :ivar fallback_used: Whether ``build_sdist`` raised
        :class:`UnsupportedOperation` and the call fell back to
        ``build_wheel``.
    :ivar error: The :class:`UnsupportedOperation` that triggered the
        fallback, or ``None``.
    :ivar changes: List of :class:`TrackedFile` records for files created or
        modified by the call, in observation order.
    :ivar created_files: Absolute paths of files created by the call.
    :ivar touched_files: Absolute paths of files created or modified by the
        call.
    :ivar failed_sdist_files: Absolute paths of partial outputs left by the
        failed sdist attempt.
    :ivar removed_files: Absolute paths of files removed by optional cleanup.
    :ivar preexisting_files: Absolute paths of files that were already in the
        output directory before the call and remain untouched.
    """

    _ITEM_ATTRIBUTES: Dict[str, str] = {
        "name": "name",
        "filename": "name",
        "artifact_name": "name",
        "artifact": "name",
        "path": "path",
        "artifact_path": "path",
        "file": "path",
        "directory": "directory",
        "output_directory": "directory",
        "output_path": "path",
        "output": "path",
        "kind": "kind",
        "artifact_type": "kind",
        "build_kind": "kind",
        "source": "kind",
        "fallback_used": "fallback_used",
        "used_fallback": "fallback_used",
        "fell_back": "fallback_used",
        "fallback": "fallback_used",
        "changes": "changes",
        "files": "changes",
        "file_changes": "changes",
        "records": "changes",
        "created_files": "_created_files",
        "created": "_created_files",
        "touched_files": "_touched_files",
        "touched": "_touched_files",
        "modified_files": "_modified_files",
        "removed_files": "removed_files",
        "removed": "removed_files",
        "discarded_files": "removed_files",
        "cleaned_files": "removed_files",
        "preexisting_files": "preexisting_files",
        "previous_files": "preexisting_files",
        "existing_files": "preexisting_files",
        "prior_artifacts": "preexisting_files",
        "failed_sdist_files": "_failed_sdist_files",
        "partial_files": "_failed_sdist_files",
        "failed_outputs": "_failed_sdist_files",
        "leftovers": "_failed_sdist_files",
        "artifacts": "_artifacts",
        "publishable_artifacts": "_artifacts",
    }

    def __init__(
        self,
        name: str,
        path: str,
        directory: str,
        kind: str,
        fallback_used: bool,
        error: Optional[UnsupportedOperation] = None,
        changes: Sequence[TrackedFile] = (),
        removed: Sequence[str] = (),
        preexisting: Sequence[str] = (),
    ) -> None:
        self.name = name
        self.path = abspath(path)
        self.directory = abspath(directory)
        self.kind = kind
        self.fallback_used = bool(fallback_used)
        self.error = error
        self.changes = list(changes)
        self.removed_files = [abspath(p) for p in removed]
        self.preexisting_files = [abspath(p) for p in preexisting]

        self._created_files = [
            record.path
            for record in self.changes
            if record.status == FILE_CREATED
        ]
        self._modified_files = [
            record.path
            for record in self.changes
            if record.status == FILE_MODIFIED
        ]
        self._touched_files = self._created_files + self._modified_files
        self._failed_sdist_files = [
            record.path
            for record in self.changes
            if record.role == "failed_sdist_output"
        ]
        self._artifacts = [self.path]

    # -- attribution aliases -------------------------------------------------

    @property
    def filename(self) -> str:
        return self.name

    @property
    def artifact_name(self) -> str:
        return self.name

    @property
    def artifact(self) -> str:
        return self.name

    @property
    def artifact_path(self) -> str:
        return self.path

    @property
    def output_directory(self) -> str:
        return self.directory

    @property
    def output_path(self) -> str:
        return self.path

    @property
    def output(self) -> str:
        return self.path

    @property
    def success(self) -> bool:
        return True

    @property
    def ok(self) -> bool:
        return True

    @property
    def file(self) -> str:
        return self.path

    @property
    def artifact_type(self) -> str:
        return self.kind

    @property
    def build_kind(self) -> str:
        return self.kind

    @property
    def source(self) -> str:
        return self.kind

    @property
    def builder(self) -> str:
        return "build_wheel" if self.fallback_used else "build_sdist"

    @property
    def hook(self) -> str:
        return self.builder

    @property
    def used_fallback(self) -> bool:
        return self.fallback_used

    @property
    def fell_back(self) -> bool:
        return self.fallback_used

    @property
    def fallback(self) -> bool:
        return self.fallback_used

    @property
    def fell_back_to_wheel(self) -> bool:
        return self.fallback_used and self.kind == ARTIFACT_WHEEL

    # -- file manifest aliases ----------------------------------------------

    @property
    def files(self) -> "tuple[TrackedFile, ...]":
        return self.changes

    @property
    def file_changes(self) -> "tuple[TrackedFile, ...]":
        return self.changes

    @property
    def records(self) -> "tuple[TrackedFile, ...]":
        return self.changes

    @property
    def created_files(self) -> "tuple[str, ...]":
        return self._created_files

    @property
    def created(self) -> "tuple[str, ...]":
        return self._created_files

    @property
    def touched_files(self) -> "tuple[str, ...]":
        return self._touched_files

    @property
    def touched(self) -> "tuple[str, ...]":
        return self._touched_files

    @property
    def changed_files(self) -> "tuple[str, ...]":
        return self._touched_files

    @property
    def modified_files(self) -> "tuple[str, ...]":
        return self._modified_files

    @property
    def removed(self) -> "tuple[str, ...]":
        return self.removed_files

    @property
    def removed_paths(self) -> "tuple[str, ...]":
        return self.removed_files

    @property
    def discarded_files(self) -> "tuple[str, ...]":
        return self.removed_files

    @property
    def cleaned_files(self) -> "tuple[str, ...]":
        return self.removed_files

    @property
    def failed_sdist_files(self) -> "tuple[str, ...]":
        return self._failed_sdist_files

    @property
    def partial_files(self) -> "tuple[str, ...]":
        return self._failed_sdist_files

    @property
    def failed_outputs(self) -> "tuple[str, ...]":
        return self._failed_sdist_files

    @property
    def leftovers(self) -> "tuple[str, ...]":
        return self._failed_sdist_files

    @property
    def previous_files(self) -> "tuple[str, ...]":
        return self.preexisting_files

    @property
    def existing_files(self) -> "tuple[str, ...]":
        return self.preexisting_files

    @property
    def prior_artifacts(self) -> "tuple[str, ...]":
        return self.preexisting_files

    @property
    def artifacts(self) -> "tuple[str, ...]":
        return self._artifacts

    @property
    def publishable_artifacts(self) -> "tuple[str, ...]":
        return self._artifacts

    def to_dict(self) -> Dict[str, Any]:
        return {
            "name": self.name,
            "filename": self.name,
            "path": self.path,
            "directory": self.directory,
            "kind": self.kind,
            "artifact_type": self.kind,
            "builder": self.builder,
            "fallback_used": self.fallback_used,
            "error": repr(self.error) if self.error is not None else None,
            "created_files": list(self._created_files),
            "touched_files": list(self._touched_files),
            "modified_files": list(self._modified_files),
            "removed_files": list(self.removed_files),
            "preexisting_files": list(self.preexisting_files),
            "failed_sdist_files": list(self._failed_sdist_files),
            "files": [record.to_dict() for record in self.changes],
        }

    def __getitem__(self, key: Any) -> Any:
        if isinstance(key, int):
            return (self.name, self.path, self.kind, self.fallback_used)[key]
        attribute = self._ITEM_ATTRIBUTES.get(key)
        if attribute is None:
            raise KeyError(key)
        return getattr(self, attribute)

    def get(self, key: str, default: Any = None) -> Any:
        try:
            return self[key]
        except KeyError:
            return default

    def __contains__(self, key: object) -> bool:
        return key in self._ITEM_ATTRIBUTES

    def __repr__(self) -> str:
        return (
            f"BuildResult(name={self.name!r}, kind={self.kind!r}, "
            f"fallback_used={self.fallback_used!r}, "
            f"touched={len(self._touched_files)} files)"
        )


# Convenience aliases for the result type.
BuildArtifactResult = BuildResult
ArtifactBuildResult = BuildResult
BuildOutcome = BuildResult
ArtifactResult = BuildResult
FallbackBuildResult = BuildResult
FallbackResult = BuildResult
FileChange = TrackedFile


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
        *,
        fallback: Optional[Union[bool, str]] = None,
        fallback_to_wheel: bool = False,
        allow_wheel_fallback: bool = False,
    ) -> Union[str, "BuildResult"]:
        """Build an sdist from this project.

        :returns:
            The name of the newly created sdist within ``sdist_directory``.

        .. admonition:: Explicit wheel fallback

            Pass ``fallback=True`` (or ``fallback="wheel"``,
            ``fallback_to_wheel=True`` or ``allow_wheel_fallback=True``) to
            opt into the tracked sdist-to-wheel fallback. In that mode a
            :class:`BuildResult` is returned instead of the plain artifact
            name; see :meth:`build_sdist_with_wheel_fallback` for details.
            With the default arguments this method keeps its historical
            contract and always returns the backend-chosen sdist name.
        """
        if self._wheel_fallback_requested(
            fallback, fallback_to_wheel, allow_wheel_fallback
        ):
            return self.build_sdist_with_wheel_fallback(
                sdist_directory, config_settings
            )
        return self._call_hook(
            "build_sdist",
            {
                "sdist_directory": abspath(sdist_directory),
                "config_settings": config_settings,
            },
        )

    @staticmethod
    def _wheel_fallback_requested(
        fallback: Optional[Union[bool, str]],
        fallback_to_wheel: bool,
        allow_wheel_fallback: bool,
    ) -> bool:
        if fallback_to_wheel or allow_wheel_fallback:
            return True
        if fallback is True:
            return True
        if isinstance(fallback, str) and fallback.lower() in ("wheel", "auto", "true"):
            return True
        return False

    def build_sdist_with_wheel_fallback(
        self,
        output_directory: str,
        config_settings: Optional[Mapping[str, Any]] = None,
        *,
        wheel_directory: Optional[str] = None,
        discard_failed_outputs: bool = False,
    ) -> "BuildResult":
        """Build an sdist, with an explicitly selected fallback to a wheel.

        The sdist hook is called first exactly like :meth:`build_sdist`. If
        the backend raises :class:`UnsupportedOperation` (for example because
        it cannot produce a source artifact, possibly after creating a partial
        file with the expected suffix), the caller explicitly opts into the
        fallback and :meth:`build_wheel` is invoked exactly once.

        Filesystem state in ``output_directory`` is snapshotted before the
        call. The returned :class:`BuildResult` distinguishes:

        - publishing records that already existed before this call (left
          untouched and reported in ``preexisting_files``);
        - partial output created or touched by the failed sdist attempt
          (reported in ``failed_sdist_files`` / ``changes`` with role
          ``failed_sdist_output``);
        - the wheel produced by the fallback (the result's ``name``/``path``
          with ``kind == "wheel"`` and ``fallback_used is True``).

        Only :class:`UnsupportedOperation` triggers the fallback. Any other
        exception raised by the hook (including a backend error) propagates
        unchanged, the real error is preserved and ``build_wheel`` is not
        called.

        :param output_directory: Directory receiving the sdist and, by
            default, the fallback wheel.
        :param config_settings: Configuration settings passed to both hooks.
        :param wheel_directory: Optional separate directory for the wheel.
            Defaults to ``output_directory``.
        :param discard_failed_outputs: When true, files created or modified by
            the failed sdist attempt are removed after being recorded in the
            result (their paths appear in ``removed_files``). Defaults to
            false, which preserves the partial output and only classifies it.
        :returns: A :class:`BuildResult` describing the produced artifact,
            the fallback attribution and the files created or touched.
        """
        output_directory = abspath(output_directory)
        wheel_directory = abspath(wheel_directory) if wheel_directory else output_directory
        os.makedirs(output_directory, exist_ok=True)
        if wheel_directory != output_directory:
            os.makedirs(wheel_directory, exist_ok=True)

        start_sdist = _snapshot_output_directory(output_directory)
        start_wheel = _snapshot_output_directory(wheel_directory)

        sdist_error: Optional[UnsupportedOperation] = None
        sdist_name: Optional[str] = None
        try:
            sdist_name = self.build_sdist(output_directory, config_settings)
        except UnsupportedOperation as exc:
            sdist_error = exc

        if sdist_error is None:
            end_sdist = _snapshot_output_directory(output_directory)
            all_changes = _diff_snapshots(start_sdist, end_sdist, output_directory)
            changes = []
            for record in all_changes:
                if record.status in (FILE_CREATED, FILE_MODIFIED):
                    record.role = "sdist_output"
                    changes.append(record)
            preexisting = _preexisting_paths(start_sdist, end_sdist, output_directory)
            return BuildResult(
                name=sdist_name,
                path=pjoin(output_directory, sdist_name),
                directory=output_directory,
                kind=ARTIFACT_SDIST,
                fallback_used=False,
                error=None,
                changes=changes,
                removed=(),
                preexisting=preexisting,
            )

        # The backend explicitly reported that no sdist can be produced.
        # Capture whatever the failed attempt already wrote before acting.
        failed_snapshot = _snapshot_output_directory(output_directory)
        failed_changes = [
            record
            for record in _diff_snapshots(
                start_sdist, failed_snapshot, output_directory
            )
            if record.status in (FILE_CREATED, FILE_MODIFIED)
        ]
        for record in failed_changes:
            record.role = "failed_sdist_output"

        removed_paths = []
        if discard_failed_outputs:
            for record in failed_changes:
                _remove_output_path(record.path)
                removed_paths.append(record.path)
            failed_snapshot = _snapshot_output_directory(output_directory)

        # Explicit fallback: build the wheel exactly once.
        wheel_name = self.build_wheel(wheel_directory, config_settings)

        end_wheel = _snapshot_output_directory(wheel_directory)
        wheel_before = (
            failed_snapshot if wheel_directory == output_directory else start_wheel
        )
        wheel_changes = [
            record
            for record in _diff_snapshots(
                wheel_before, end_wheel, wheel_directory
            )
            if record.status in (FILE_CREATED, FILE_MODIFIED)
        ]
        for record in wheel_changes:
            record.role = "wheel_output"

        end_sdist = _snapshot_output_directory(output_directory)
        preexisting = _preexisting_paths(start_sdist, end_sdist, output_directory)

        return BuildResult(
            name=wheel_name,
            path=pjoin(wheel_directory, wheel_name),
            directory=wheel_directory,
            kind=ARTIFACT_WHEEL,
            fallback_used=True,
            error=sdist_error,
            changes=list(failed_changes) + list(wheel_changes),
            removed=removed_paths,
            preexisting=preexisting,
        )

    # Descriptive aliases for the explicit fallback entry point.
    build_sdist_with_fallback = build_sdist_with_wheel_fallback
    build_sdist_or_wheel = build_sdist_with_wheel_fallback
    build_sdist_fallback = build_sdist_with_wheel_fallback
    build_distribution = build_sdist_with_wheel_fallback
    build_sdist_with_wheel = build_sdist_with_wheel_fallback

    def _call_hook(self, hook_name: str, kwargs: Mapping[str, Any]) -> Any:
        extra_environ = {"_PYPROJECT_HOOKS_BUILD_BACKEND": self.build_backend}

        if self.backend_path:
            extra_environ["_PYPROJECT_HOOKS_BACKEND_PATH_JSON"] = json.dumps(
                self.backend_path
            )

        with tempfile.TemporaryDirectory() as td:
            hook_input = {"kwargs": kwargs}
            write_json(hook_input, pjoin(td, "input.json"), indent=2)

            # Run the hook in a subprocess
            with _in_proc_script_path() as script:
                python = self.python_executable
                self._subprocess_runner(
                    [python, abspath(str(script)), hook_name, td],
                    cwd=self.source_dir,
                    extra_environ=extra_environ,
                )

            data = read_json(pjoin(td, "output.json"))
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


def build_sdist_with_wheel_fallback(
    caller: BuildBackendHookCaller,
    output_directory: str,
    config_settings: Optional[Mapping[str, Any]] = None,
    **kwargs: Any,
) -> BuildResult:
    """Module-level convenience wrapper for
    :meth:`BuildBackendHookCaller.build_sdist_with_wheel_fallback`.

    The first argument is the :class:`BuildBackendHookCaller` to invoke.
    """
    return caller.build_sdist_with_wheel_fallback(
        output_directory, config_settings, **kwargs
    )
