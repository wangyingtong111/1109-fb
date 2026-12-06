import hashlib
import io
import logging
import os
import pathlib
import stat
import sys
import tempfile
from collections import OrderedDict
from contextlib import contextmanager
from typing import (
    IO,
    Any,
    Dict,
    Iterable,
    Iterator,
    List,
    Mapping,
    NamedTuple,
    Optional,
    Tuple,
    Union,
)

from .parser import Binding, parse_stream
from .variables import parse_variables

# A type alias for a string path to be used for the paths in this file.
# These paths may flow to `open()` and `os.replace()`.
StrPath = Union[str, "os.PathLike[str]"]

logger = logging.getLogger(__name__)


# Sentinel marking a key staged for removal in a `DotenvEditor`.
_UNSET = object()


class FileVersion(NamedTuple):
    """
    Identity of a .env file's contents at a point in time.

    The version changes whenever the bytes on disk change, so two snapshots
    with the same version describe the same data. A file that does not exist
    has `exists` set to False.
    """

    exists: bool
    size: int
    mtime_ns: int
    digest: str


class EditConflict(NamedTuple):
    """
    A single key whose on-disk value changed since the edit was started.

    `base_value` is the value the edit was prepared against, and
    `current_value` is the value found at commit time. Either may be `None`
    (a key without a value) or the `MISSING` sentinel (an absent key).
    """

    key: str
    operation: str
    base_value: Any
    current_value: Any


# Sentinel for a key that is absent from the .env file, distinct from a key
# present without a value (which maps to `None`).
MISSING = object()


class DotenvVersionConflict(Exception):
    """
    Raised when a version-checked edit would overwrite another writer.

    The file is left untouched and `conflicts` lists every key whose value
    changed between the snapshot the edit was based on and the current file.
    """

    def __init__(self, conflicts: List[EditConflict]) -> None:
        self.conflicts = conflicts
        details = ", ".join(
            f"{conflict.key} ({conflict.operation})" for conflict in conflicts
        )
        super().__init__(
            "The .env file was modified by another writer; conflicting "
            f"keys: {details}"
        )


def _load_dotenv_disabled() -> bool:
    """
    Determine if dotenv loading has been disabled.
    """
    if "PYTHON_DOTENV_DISABLED" not in os.environ:
        return False
    value = os.environ["PYTHON_DOTENV_DISABLED"].casefold()
    return value in {"1", "true", "t", "yes", "y"}


def with_warn_for_invalid_lines(mappings: Iterator[Binding]) -> Iterator[Binding]:
    for mapping in mappings:
        if mapping.error:
            logger.warning(
                "python-dotenv could not parse statement starting at line %s",
                mapping.original.line,
            )
        yield mapping


class DotEnv:
    def __init__(
        self,
        dotenv_path: Optional[StrPath],
        stream: Optional[IO[str]] = None,
        verbose: bool = False,
        encoding: Optional[str] = None,
        interpolate: bool = True,
        override: bool = True,
    ) -> None:
        self.dotenv_path: Optional[StrPath] = dotenv_path
        if isinstance(dotenv_path, str):
            self.dotenv_path = os.path.expanduser(dotenv_path)
        elif dotenv_path is not None:
            self.dotenv_path = pathlib.Path(dotenv_path).expanduser()
        self.stream: Optional[IO[str]] = stream
        self._dict: Optional[Dict[str, Optional[str]]] = None
        self.verbose: bool = verbose
        self.encoding: Optional[str] = encoding
        self.interpolate: bool = interpolate
        self.override: bool = override

    @contextmanager
    def _get_stream(self) -> Iterator[IO[str]]:
        if self.dotenv_path and _is_file_or_fifo(self.dotenv_path):
            with open(self.dotenv_path, encoding=self.encoding) as stream:
                yield stream
        elif self.stream is not None:
            yield self.stream
        else:
            if self.verbose:
                logger.info(
                    "python-dotenv could not find configuration file %s.",
                    self.dotenv_path or ".env",
                )
            yield io.StringIO("")

    def dict(self) -> Dict[str, Optional[str]]:
        """Return dotenv as dict"""
        if self._dict is not None:
            return self._dict

        raw_values = self.parse()

        if self.interpolate:
            self._dict = OrderedDict(
                resolve_variables(raw_values, override=self.override)
            )
        else:
            self._dict = OrderedDict(raw_values)

        return self._dict

    def parse(self) -> Iterator[Tuple[str, Optional[str]]]:
        with self._get_stream() as stream:
            for mapping in with_warn_for_invalid_lines(parse_stream(stream)):
                if mapping.key is not None:
                    yield mapping.key, mapping.value

    def set_as_environment_variables(self) -> bool:
        """
        Load the current dotenv as system environment variable.
        """
        if not self.dict():
            return False

        for k, v in self.dict().items():
            if k in os.environ and not self.override:
                continue
            if v is not None:
                os.environ[k] = v

        return True

    def get(self, key: str) -> Optional[str]:
        """ """
        data = self.dict()

        if key in data:
            return data[key]

        if self.verbose:
            logger.warning("Key %s not found in %s.", key, self.dotenv_path)

        return None


def get_key(
    dotenv_path: StrPath,
    key_to_get: str,
    encoding: Optional[str] = "utf-8",
) -> Optional[str]:
    """
    Get the value of a given key from the given .env.

    Returns `None` if the key isn't found or doesn't have a value.
    """
    return DotEnv(dotenv_path, verbose=True, encoding=encoding).get(key_to_get)


def _discard_temp_file(path: pathlib.Path) -> None:
    """
    Delete `rewrite`'s temporary file, ignoring any failure to do so.

    This runs while another exception is propagating, so it must not raise:
    that error is the one worth reporting. On Windows, a file whose mode has
    no owner-write bit carries the read-only attribute and can't be unlinked,
    so the mode is reset before a second attempt.
    """
    try:
        path.unlink(missing_ok=True)
    except OSError:
        try:
            path.chmod(stat.S_IWRITE | stat.S_IREAD)
            path.unlink(missing_ok=True)
        except OSError:
            logger.warning("python-dotenv could not remove the temporary file %s", path)


@contextmanager
def rewrite(
    path: StrPath,
    encoding: Optional[str],
    follow_symlinks: bool = False,
) -> Iterator[Tuple[IO[str], IO[str]]]:
    if follow_symlinks:
        path = os.path.realpath(path)

    try:
        source: IO[str] = open(path, encoding=encoding)
        try:
            path_stat = os.lstat(path)
            original_mode: Optional[int] = (
                stat.S_IMODE(path_stat.st_mode)
                if stat.S_ISREG(path_stat.st_mode)
                else None
            )
        except BaseException:
            source.close()
            raise
    except FileNotFoundError:
        source = io.StringIO("")
        original_mode = None

    try:
        temp_file = tempfile.NamedTemporaryFile(
            mode="w",
            encoding=encoding,
            delete=False,
            prefix=".tmp_",
            dir=os.path.dirname(os.path.abspath(path)),
        )
    except OSError as err:
        source.close()
        # Report the target path, not the name of the temporary file.
        err.filename = os.fspath(path)
        raise

    with temp_file as dest:
        dest_path = pathlib.Path(dest.name)
        error = None

        try:
            with source:
                yield (source, dest)
        except BaseException as err:
            error = err

    if error is None:
        try:
            if original_mode is not None:
                os.chmod(dest_path, original_mode)

            os.replace(dest_path, path)
        except BaseException:
            _discard_temp_file(dest_path)
            raise
    else:
        _discard_temp_file(dest_path)
        raise error from None


def set_key(
    dotenv_path: StrPath,
    key_to_set: str,
    value_to_set: str,
    quote_mode: str = "always",
    export: bool = False,
    encoding: Optional[str] = "utf-8",
    follow_symlinks: bool = False,
) -> Tuple[Optional[bool], str, str]:
    """
    Adds or Updates a key/value to the given .env

    The target .env file is created if it doesn't exist.

    This function doesn't follow symlinks by default, to avoid accidentally
    modifying a file at a potentially untrusted path. If you don't need this
    protection and need symlinks to be followed, use `follow_symlinks`.
    """
    if isinstance(dotenv_path, str):
        dotenv_path = os.path.expanduser(dotenv_path)
    else:
        dotenv_path = pathlib.Path(dotenv_path).expanduser()
    line_out = _format_set_line(
        key_to_set=key_to_set,
        value_to_set=value_to_set,
        quote_mode=quote_mode,
        export=export,
    )

    with rewrite(dotenv_path, encoding=encoding, follow_symlinks=follow_symlinks) as (
        source,
        dest,
    ):
        replaced = False
        missing_newline = False
        for mapping in with_warn_for_invalid_lines(parse_stream(source)):
            if mapping.key == key_to_set:
                dest.write(line_out)
                replaced = True
            else:
                dest.write(mapping.original.string)
                missing_newline = not mapping.original.string.endswith("\n")
        if not replaced:
            if missing_newline:
                dest.write("\n")
            dest.write(line_out)

    return True, key_to_set, value_to_set


def _format_set_line(
    key_to_set: str,
    value_to_set: str,
    quote_mode: str = "always",
    export: bool = False,
) -> str:
    """
    Build the text line representing a key/value assignment.
    """
    if quote_mode not in ("always", "auto", "never"):
        raise ValueError(f"Unknown quote_mode: {quote_mode}")

    quote = quote_mode == "always" or (
        quote_mode == "auto" and not value_to_set.isalnum()
    )

    if quote:
        # The single-quoted-value parser decodes `\\` and `\'`, so both have to
        # be escaped here for the value to survive a write/read round-trip.
        # Backslashes first, otherwise the backslash added by the quote
        # escaping would be escaped in turn.
        escaped = value_to_set.replace("\\", "\\\\").replace("'", "\\'")
        value_out = f"'{escaped}'"
    else:
        value_out = value_to_set
    if export:
        return f"export {key_to_set}={value_out}\n"
    return f"{key_to_set}={value_out}\n"


def unset_key(
    dotenv_path: StrPath,
    key_to_unset: str,
    quote_mode: str = "always",
    encoding: Optional[str] = "utf-8",
    follow_symlinks: bool = False,
) -> Tuple[Optional[bool], str]:
    """
    Removes a given key from the given `.env` file.

    If the .env path given doesn't exist, fails.
    If the given key doesn't exist in the .env, fails.

    This function doesn't follow symlinks by default, to avoid accidentally
    modifying a file at a potentially untrusted path. If you don't need this
    protection and need symlinks to be followed, use `follow_symlinks`.
    """
    if isinstance(dotenv_path, str):
        dotenv_path = os.path.expanduser(dotenv_path)
    else:
        dotenv_path = pathlib.Path(dotenv_path).expanduser()
    if not os.path.exists(dotenv_path):
        logger.warning("Can't delete from %s - it doesn't exist.", dotenv_path)
        return None, key_to_unset

    removed = False
    with rewrite(dotenv_path, encoding=encoding, follow_symlinks=follow_symlinks) as (
        source,
        dest,
    ):
        for mapping in with_warn_for_invalid_lines(parse_stream(source)):
            if mapping.key == key_to_unset:
                removed = True
            else:
                dest.write(mapping.original.string)

    if not removed:
        logger.warning(
            "Key %s not removed from %s - key doesn't exist.", key_to_unset, dotenv_path
        )
        return None, key_to_unset

    return removed, key_to_unset


def _version_of(path: StrPath) -> FileVersion:
    """
    Capture the current version identity of `path`.
    """
    try:
        with open(path, "rb") as stream:
            data = stream.read()
            stat_result = os.fstat(stream.fileno())
    except FileNotFoundError:
        return FileVersion(exists=False, size=0, mtime_ns=0, digest="")
    return FileVersion(
        exists=True,
        size=stat_result.st_size,
        mtime_ns=stat_result.st_mtime_ns,
        digest=hashlib.sha256(data).hexdigest(),
    )


def _read_text(path: StrPath, encoding: Optional[str]) -> str:
    """
    Read `path` as text, returning an empty string when it is missing.
    """
    try:
        with open(path, encoding=encoding) as stream:
            return stream.read()
    except FileNotFoundError:
        return ""


class DotenvEditor:
    """
    Stage changes against a snapshot of a .env file and commit them atomically.

    The editor records the file's version when it is created. At commit time
    the current version is checked again: if another process changed an
    unrelated key, the staged edits are merged into the fresh text; if a key
    touched by this editor also changed, a `DotenvVersionConflict` is raised
    (or returned, depending on `on_conflict`) and the file is left alone.

    Comments, blank lines, the position of repeated declarations and any key
    not staged here are preserved by replaying the edits over the current
    text rather than rewriting a stored snapshot.
    """

    def __init__(
        self,
        dotenv_path: StrPath,
        encoding: Optional[str] = "utf-8",
        quote_mode: str = "always",
        export: bool = False,
        follow_symlinks: bool = False,
        on_conflict: str = "raise",
    ) -> None:
        if on_conflict not in ("raise", "return"):
            raise ValueError(
                f"Unknown on_conflict: {on_conflict} (expected 'raise' or 'return')"
            )
        if isinstance(dotenv_path, str):
            dotenv_path = os.path.expanduser(dotenv_path)
        else:
            dotenv_path = pathlib.Path(dotenv_path).expanduser()

        self.dotenv_path: StrPath = dotenv_path
        self.encoding: Optional[str] = encoding
        self.quote_mode: str = quote_mode
        self.export: bool = export
        self.follow_symlinks: bool = follow_symlinks
        self.on_conflict: str = on_conflict

        self.base_version: FileVersion = _version_of(self._target_path())
        self._base_values: Dict[str, Any] = self._values_from(
            _read_text(self._target_path(), encoding)
        )
        # Insertion order of staged keys, mirroring first-staging order.
        self._staged: "OrderedDict[str, Any]" = OrderedDict()
        self._committed_version: Optional[FileVersion] = None
        self._has_conflict: bool = False

    def _target_path(self) -> StrPath:
        if self.follow_symlinks:
            return os.path.realpath(self.dotenv_path)
        return self.dotenv_path

    @staticmethod
    def _values_from(text: str) -> Dict[str, Any]:
        values: Dict[str, Any] = {}
        for mapping in with_warn_for_invalid_lines(parse_stream(io.StringIO(text))):
            if mapping.key is not None:
                values[mapping.key] = mapping.value
        return values

    def set(self, key: str, value: str) -> "DotenvEditor":
        """
        Stage setting `key` to `value`, replacing any earlier staged edit.
        """
        self._staged[key] = value
        self._has_conflict = False
        return self

    def unset(self, key: str) -> "DotenvEditor":
        """
        Stage removal of `key`.
        """
        self._staged[key] = _UNSET
        self._has_conflict = False
        return self

    @property
    def changes_pending(self) -> bool:
        """
        Whether staged edits have not been committed yet.
        """
        return (
            bool(self._staged)
            and self._committed_version is None
            and not self._has_conflict
        )

    def current_version(self) -> FileVersion:
        """
        Return the file's current on-disk version.
        """
        return _version_of(self._target_path())

    def _detect_conflicts(
        self, current_values: Mapping[str, Any]
    ) -> List[EditConflict]:
        conflicts: List[EditConflict] = []
        for key, desired in self._staged.items():
            base_value = self._base_values.get(key, MISSING)
            current_value = current_values.get(key, MISSING)
            if base_value != current_value:
                operation = "unset" if desired is _UNSET else "set"
                conflicts.append(
                    EditConflict(
                        key=key,
                        operation=operation,
                        base_value=base_value,
                        current_value=current_value,
                    )
                )
        return conflicts

    def _render(self, text: str) -> str:
        lines: List[str] = []
        handled: set[str] = set()
        missing_newline = False

        for mapping in with_warn_for_invalid_lines(parse_stream(io.StringIO(text))):
            if mapping.key is not None and mapping.key in self._staged:
                desired = self._staged[mapping.key]
                if desired is not _UNSET:
                    lines.append(
                        _format_set_line(
                            key_to_set=mapping.key,
                            value_to_set=desired,
                            quote_mode=self.quote_mode,
                            export=self.export,
                        )
                    )
                handled.add(mapping.key)
            else:
                lines.append(mapping.original.string)
                missing_newline = not mapping.original.string.endswith("\n")

        for key, desired in self._staged.items():
            if key in handled:
                continue
            if desired is _UNSET:
                continue
            if missing_newline and lines:
                lines.append("\n")
                missing_newline = False
            lines.append(
                _format_set_line(
                    key_to_set=key,
                    value_to_set=desired,
                    quote_mode=self.quote_mode,
                    export=self.export,
                )
            )

        return "".join(lines)

    def preview(self) -> str:
        """
        Render the staged edits without touching the file.

        The preview is built against the current on-disk text. The version it
        was based on is available through `base_version` (or
        `current_version`) so a publisher can re-confirm it before committing.
        """
        return self._render(_read_text(self._target_path(), self.encoding))

    def _atomic_write(self, text: str) -> None:
        target = self._target_path()
        try:
            path_stat = os.lstat(target)
            original_mode: Optional[int] = (
                stat.S_IMODE(path_stat.st_mode)
                if stat.S_ISREG(path_stat.st_mode)
                else None
            )
        except FileNotFoundError:
            original_mode = None

        try:
            temp_file = tempfile.NamedTemporaryFile(
                mode="w",
                encoding=self.encoding,
                delete=False,
                prefix=".tmp_",
                dir=os.path.dirname(os.path.abspath(target)),
            )
        except OSError as err:
            # Report the target path, not the name of the temporary file.
            err.filename = os.fspath(target)
            raise

        dest_path = pathlib.Path(temp_file.name)
        try:
            with temp_file as dest:
                dest.write(text)
            if original_mode is not None:
                os.chmod(dest_path, original_mode)
            os.replace(dest_path, target)
        except BaseException:
            _discard_temp_file(dest_path)
            raise

    def commit(self) -> Union[FileVersion, List[EditConflict]]:
        """
        Apply the staged edits if the protected keys are unchanged.

        Returns the new `FileVersion` on success. When the file changed and
        `on_conflict` is `"return"`, returns the list of `EditConflict`
        objects instead and leaves the file untouched; otherwise raises
        `DotenvVersionConflict`.
        """
        if self._committed_version is not None:
            return self._committed_version
        if not self._staged:
            self._committed_version = self.current_version()
            return self._committed_version

        target = self._target_path()
        current_text = _read_text(target, self.encoding)
        current_values = self._values_from(current_text)
        conflicts = self._detect_conflicts(current_values)
        if conflicts:
            # A retry must start from the version that won the race, not from
            # the stale snapshot this editor was created with.
            self.base_version = _version_of(target)
            self._base_values = current_values
            self._has_conflict = True
            if self.on_conflict == "return":
                return conflicts
            raise DotenvVersionConflict(conflicts)

        rendered = self._render(current_text)
        self._atomic_write(rendered)

        self._committed_version = _version_of(target)
        self._has_conflict = False
        # Retries start from the version that was just committed.
        self.base_version = self._committed_version
        self._base_values = self._values_from(
            _read_text(target, self.encoding)
        )
        self._staged = OrderedDict()
        return self._committed_version

    def __enter__(self) -> "DotenvEditor":
        return self

    def __exit__(self, exc_type, exc_value, traceback) -> None:
        if exc_type is None and self.changes_pending:
            self.commit()


@contextmanager
def edit_dotenv(
    dotenv_path: StrPath,
    encoding: Optional[str] = "utf-8",
    quote_mode: str = "always",
    export: bool = False,
    follow_symlinks: bool = False,
    on_conflict: str = "raise",
) -> Iterator[DotenvEditor]:
    """
    Open a version-checked editing session for `dotenv_path`.

    Unlike `set_key`, which unconditionally rewrites the file, this snapshots
    the file on entry and only commits if the keys staged here were not
    changed by another process in the meantime. Staged edits are committed
    automatically when the ``with`` block exits without an exception, or call
    `DotenvEditor.commit` explicitly to interleave other writers.
    """
    editor = DotenvEditor(
        dotenv_path,
        encoding=encoding,
        quote_mode=quote_mode,
        export=export,
        follow_symlinks=follow_symlinks,
        on_conflict=on_conflict,
    )
    try:
        yield editor
    except BaseException:
        # The caller's block failed: leave the staged edits uncommitted.
        raise
    else:
        if editor.changes_pending:
            editor.commit()


def resolve_variables(
    values: Iterable[Tuple[str, Optional[str]]],
    override: bool,
) -> Mapping[str, Optional[str]]:
    new_values: Dict[str, Optional[str]] = {}

    for name, value in values:
        if value is None:
            result = None
        else:
            atoms = parse_variables(value)
            env: Dict[str, Optional[str]] = {}
            if override:
                env.update(os.environ)  # type: ignore
                env.update(new_values)
            else:
                env.update(new_values)
                env.update(os.environ)  # type: ignore
            result = "".join(atom.resolve(env) for atom in atoms)

        new_values[name] = result

    return new_values


def _walk_to_root(path: str) -> Iterator[str]:
    """
    Yield directories starting from the given directory up to the root
    """
    if not os.path.exists(path):
        raise IOError("Starting path not found")

    if os.path.isfile(path):
        path = os.path.dirname(path)

    last_dir = None
    current_dir = os.path.abspath(path)
    while last_dir != current_dir:
        yield current_dir
        parent_dir = os.path.abspath(os.path.join(current_dir, os.path.pardir))
        last_dir, current_dir = current_dir, parent_dir


def find_dotenv(
    filename: str = ".env",
    raise_error_if_not_found: bool = False,
    usecwd: bool = False,
) -> str:
    """
    Search in increasingly higher folders for the given file

    A leading `~` in `filename` is expanded to the user's home directory, and
    an absolute `filename` is returned as is if it exists.

    Returns path to the file if found, or an empty string otherwise
    """
    filename = os.path.expanduser(filename)

    def _is_interactive():
        """Decide whether this is running in a REPL or IPython notebook"""
        if hasattr(sys, "ps1") or hasattr(sys, "ps2"):
            return True
        try:
            main = __import__("__main__", None, None, fromlist=["__file__"])
        except ModuleNotFoundError:
            return False
        return not hasattr(main, "__file__")

    def _is_debugger():
        return sys.gettrace() is not None

    if usecwd or _is_interactive() or _is_debugger() or getattr(sys, "frozen", False):
        # Should work without __file__, e.g. in REPL or IPython notebook.
        path = os.getcwd()
    else:
        # will work for .py files
        frame = sys._getframe()
        current_file = __file__

        while frame.f_code.co_filename == current_file or not os.path.exists(
            frame.f_code.co_filename
        ):
            assert frame.f_back is not None
            frame = frame.f_back
        frame_filename = frame.f_code.co_filename
        path = os.path.dirname(os.path.abspath(frame_filename))

    for dirname in _walk_to_root(path):
        check_path = os.path.join(dirname, filename)
        if _is_file_or_fifo(check_path):
            return check_path

    if raise_error_if_not_found:
        raise IOError("File not found")

    return ""


def load_dotenv(
    dotenv_path: Optional[StrPath] = None,
    stream: Optional[IO[str]] = None,
    verbose: bool = False,
    override: bool = False,
    interpolate: bool = True,
    encoding: Optional[str] = "utf-8",
) -> bool:
    """Parse a .env file and then load all the variables found as environment variables.

    Parameters:
        dotenv_path: Absolute or relative path to .env file. A leading `~` is
            expanded to the user's home directory.
        stream: Text stream (such as `io.StringIO`) with .env content, used if
            `dotenv_path` is `None`.
        verbose: Whether to output a warning the .env file is missing.
        override: Whether to override the system environment variables with the variables
            from the `.env` file.
        interpolate: Whether to interpolate variables using POSIX variable expansion.
        encoding: Encoding to be used to read the file.
    Returns:
        Bool: True if at least one environment variable is set else False

    If both `dotenv_path` and `stream` are `None`, `find_dotenv()` is used to find the
    .env file with its default parameters. If you need to change the default parameters
    of `find_dotenv()`, you can explicitly call `find_dotenv()` and pass the result
    to this function as `dotenv_path`.

    If the environment variable `PYTHON_DOTENV_DISABLED` is set to a truthy value,
    .env loading is disabled.
    """
    if _load_dotenv_disabled():
        logger.debug(
            "python-dotenv: .env loading disabled by PYTHON_DOTENV_DISABLED environment variable"
        )
        return False

    if dotenv_path is None and stream is None:
        dotenv_path = find_dotenv()

    dotenv = DotEnv(
        dotenv_path=dotenv_path,
        stream=stream,
        verbose=verbose,
        interpolate=interpolate,
        override=override,
        encoding=encoding,
    )
    return dotenv.set_as_environment_variables()


def dotenv_values(
    dotenv_path: Optional[StrPath] = None,
    stream: Optional[IO[str]] = None,
    verbose: bool = False,
    interpolate: bool = True,
    encoding: Optional[str] = "utf-8",
) -> Dict[str, Optional[str]]:
    """
    Parse a .env file and return its content as a dict.

    The returned dict will have `None` values for keys without values in the .env file.
    For example, `foo=bar` results in `{"foo": "bar"}` whereas `foo` alone results in
    `{"foo": None}`

    Parameters:
        dotenv_path: Absolute or relative path to the .env file. A leading `~` is
            expanded to the user's home directory.
        stream: `StringIO` object with .env content, used if `dotenv_path` is `None`.
        verbose: Whether to output a warning if the .env file is missing.
        interpolate: Whether to interpolate variables using POSIX variable expansion.
        encoding: Encoding to be used to read the file.

    If both `dotenv_path` and `stream` are `None`, `find_dotenv()` is used to find the
    .env file.
    """
    if dotenv_path is None and stream is None:
        dotenv_path = find_dotenv()

    return DotEnv(
        dotenv_path=dotenv_path,
        stream=stream,
        verbose=verbose,
        interpolate=interpolate,
        override=True,
        encoding=encoding,
    ).dict()


def _is_file_or_fifo(path: StrPath) -> bool:
    """
    Return True if `path` exists and is either a regular file or a FIFO.
    """
    if os.path.isfile(path):
        return True

    try:
        st = os.stat(path)
    except (FileNotFoundError, OSError):
        return False

    return stat.S_ISFIFO(st.st_mode)
