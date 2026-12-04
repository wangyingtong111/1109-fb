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
    Sequence,
    Set,
    Tuple,
    Union,
)

from .parser import Binding, parse_stream
from .variables import Literal, Variable, parse_variables

# A type alias for a string path to be used for the paths in this file.
# These paths may flow to `open()` and `os.replace()`.
StrPath = Union[str, "os.PathLike[str]"]

logger = logging.getLogger(__name__)


class LayerDeclaration(NamedTuple):
    key: str
    value: Optional[str]
    line: Optional[int]
    layer: int


class LayerCycle(NamedTuple):
    layer: int
    keys: Tuple[str, ...]
    declarations: Tuple[LayerDeclaration, ...]

    def __str__(self) -> str:
        details = ", ".join(
            f"{declaration.key} (line {declaration.line})"
            if declaration.line is not None
            else declaration.key
            for declaration in self.declarations
        )
        return f"variable cycle in layer {self.layer}: {details}"


class LayeredValues(OrderedDict[str, Optional[str]]):
    """Resolved values with layer provenance and non-fatal cycle reports."""

    def __init__(
        self,
        values: Optional[Mapping[str, Optional[str]]] = None,
        *,
        cycles: Iterable[LayerCycle] = (),
        sources: Optional[Mapping[str, LayerDeclaration]] = None,
        layer_count: int = 0,
    ) -> None:
        super().__init__(values or {})
        self.cycles: Tuple[LayerCycle, ...] = tuple(cycles)
        self.sources: Dict[str, LayerDeclaration] = dict(sources or {})
        self.layer_count = layer_count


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

    def bindings(self) -> Iterator[Binding]:
        """Yield parsed declarations, including their original source positions."""
        with self._get_stream() as stream:
            for mapping in with_warn_for_invalid_lines(parse_stream(stream)):
                if mapping.key is not None:
                    yield mapping

    def parse(self) -> Iterator[Tuple[str, Optional[str]]]:
        for mapping in self.bindings():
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
        line_out = f"export {key_to_set}={value_out}\n"
    else:
        line_out = f"{key_to_set}={value_out}\n"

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


LayerSource = Union[
    StrPath,
    IO[str],
    Mapping[str, Optional[str]],
    Iterable[Any],
    None,
]


def _declarations_from_bindings(
    bindings: Iterable[Binding],
    layer: int,
) -> List[LayerDeclaration]:
    declarations: List[LayerDeclaration] = []
    for binding in with_warn_for_invalid_lines(iter(bindings)):
        if binding.key is None:
            continue
        declarations.append(
            LayerDeclaration(
                key=binding.key,
                value=binding.value,
                line=binding.original.line,
                layer=layer,
            )
        )
    return declarations


def _declarations_from_source(
    source: LayerSource,
    layer: int,
    *,
    encoding: Optional[str],
    verbose: bool,
) -> List[LayerDeclaration]:
    if source is None:
        return []

    if isinstance(source, Mapping):
        return [
            LayerDeclaration(key=key, value=value, line=None, layer=layer)
            for key, value in source.items()
        ]

    if isinstance(source, (str, os.PathLike)):
        path = os.path.expanduser(os.fspath(source))
        if not _is_file_or_fifo(path):
            if verbose:
                logger.info(
                    "python-dotenv could not find configuration file %s.", path
                )
            return []
        with open(path, encoding=encoding) as stream:
            return _declarations_from_bindings(parse_stream(stream), layer)

    if hasattr(source, "read"):
        return _declarations_from_bindings(parse_stream(source), layer)

    declarations: List[LayerDeclaration] = []
    for item in source:
        if isinstance(item, Binding):
            if item.key is not None:
                declarations.append(
                    LayerDeclaration(
                        key=item.key,
                        value=item.value,
                        line=item.original.line,
                        layer=layer,
                    )
                )
        else:
            try:
                key, value = item
            except (TypeError, ValueError) as error:
                raise TypeError(
                    "layers must contain streams, paths, mappings, "
                    "or (key, value) declarations"
                ) from error
            declarations.append(
                LayerDeclaration(key=key, value=value, line=None, layer=layer)
            )
    return declarations


def _collapse_declarations(
    declarations: Iterable[LayerDeclaration],
) -> "OrderedDict[str, LayerDeclaration]":
    assignments: "OrderedDict[str, LayerDeclaration]" = OrderedDict()
    for declaration in declarations:
        assignments[declaration.key] = declaration
    return assignments


def _strongly_connected_components(
    graph: Mapping[str, Set[str]],
) -> List[List[str]]:
    index = 0
    indices: Dict[str, int] = {}
    lowlinks: Dict[str, int] = {}
    stack: List[str] = []
    on_stack: Set[str] = set()
    components: List[List[str]] = []

    def visit(node: str) -> None:
        nonlocal index
        indices[node] = index
        lowlinks[node] = index
        index += 1
        stack.append(node)
        on_stack.add(node)

        for neighbor in graph[node]:
            if neighbor not in indices:
                visit(neighbor)
                lowlinks[node] = min(lowlinks[node], lowlinks[neighbor])
            elif neighbor in on_stack:
                lowlinks[node] = min(lowlinks[node], indices[neighbor])

        if lowlinks[node] == indices[node]:
            component: List[str] = []
            while True:
                member = stack.pop()
                on_stack.remove(member)
                component.append(member)
                if member == node:
                    break
            components.append(component)

    for node in graph:
        if node not in indices:
            visit(node)

    return components


def _find_layer_cycles(
    assignments: Mapping[str, LayerDeclaration],
    layer: int,
) -> Tuple[LayerCycle, ...]:
    graph: Dict[str, Set[str]] = {}
    for key, declaration in assignments.items():
        dependencies: Set[str] = set()
        if declaration.value is not None:
            for atom in parse_variables(declaration.value):
                if (
                    isinstance(atom, Variable)
                    and atom.name in assignments
                    and atom.name != key
                ):
                    dependencies.add(atom.name)
        graph[key] = dependencies

    cycles: List[LayerCycle] = []
    for component in _strongly_connected_components(graph):
        if len(component) < 2:
            continue
        keys = tuple(key for key in assignments if key in component)
        declarations = tuple(assignments[key] for key in keys)
        cycles.append(LayerCycle(layer=layer, keys=keys, declarations=declarations))
    return tuple(cycles)


def _resolve_layer(
    declarations: Iterable[LayerDeclaration],
    *,
    previous: Mapping[str, Optional[str]],
    environ: Mapping[str, Optional[str]],
    override: bool,
    interpolate: bool,
    layer: int,
) -> Tuple["OrderedDict[str, Optional[str]]", Tuple[LayerCycle, ...]]:
    assignments = _collapse_declarations(declarations)
    cycles = _find_layer_cycles(assignments, layer) if interpolate else ()
    cycle_keys = {key for cycle in cycles for key in cycle.keys}
    resolved: Dict[str, Optional[str]] = {}

    def lookup(name: str, declaring: str) -> Tuple[bool, Optional[str]]:
        current = assignments.get(name)
        if not override and name in environ:
            return True, environ[name]

        if current is not None and name != declaring and name not in cycle_keys:
            return True, resolve(name)

        if name in previous:
            return True, previous[name]

        # A cyclic declaration is still present. References to it fall back to
        # the last layer where a value was established, or to the environment,
        # instead of recursively reading itself.
        if current is not None and name != declaring and name in cycle_keys:
            if override and name in environ:
                return True, environ[name]
            return False, None

        if override and name in environ:
            return True, environ[name]
        return False, None

    def resolve(key: str) -> Optional[str]:
        if key in resolved:
            return resolved[key]

        declaration = assignments[key]
        if declaration.value is None:
            result: Optional[str] = None
        elif not interpolate:
            result = declaration.value
        else:
            parts: List[str] = []
            for atom in parse_variables(declaration.value):
                if isinstance(atom, Literal):
                    parts.append(atom.value)
                    continue

                present, value = lookup(atom.name, key)
                if not present:
                    parts.append(atom.default if atom.default is not None else "")
                elif value is not None:
                    parts.append(value)
            result = "".join(parts)

        resolved[key] = result
        return result

    values: "OrderedDict[str, Optional[str]]" = OrderedDict(
        (key, resolve(key)) for key in assignments
    )
    return values, cycles


def _infer_declaration_layers(
    declarations: Iterable[LayerDeclaration],
) -> List[List[LayerDeclaration]]:
    layers: List[List[LayerDeclaration]] = []
    current: List[LayerDeclaration] = []
    current_keys: Set[str] = set()

    for declaration in declarations:
        if declaration.key in current_keys:
            layers.append(current)
            current = []
            current_keys = set()
        current.append(declaration)
        current_keys.add(declaration.key)

    if current:
        layers.append(current)
    return layers


def _resolve_layered_declarations(
    layers: Sequence[Sequence[LayerDeclaration]],
    *,
    environ: Mapping[str, Optional[str]],
    override: bool,
    interpolate: bool,
) -> LayeredValues:
    values: "OrderedDict[str, Optional[str]]" = OrderedDict()
    sources: "OrderedDict[str, LayerDeclaration]" = OrderedDict()
    cycles: List[LayerCycle] = []

    for layer_index, declarations in enumerate(layers):
        layer_values, layer_cycles = _resolve_layer(
            declarations,
            previous=values,
            environ=environ,
            override=override,
            interpolate=interpolate,
            layer=layer_index,
        )
        values.update(layer_values)
        assignments = _collapse_declarations(declarations)
        for key, declaration in assignments.items():
            sources[key] = declaration
        cycles.extend(layer_cycles)

    for cycle in cycles:
        logger.warning("python-dotenv found a %s", cycle)

    return LayeredValues(
        values,
        cycles=cycles,
        sources=sources,
        layer_count=len(layers),
    )


def _normalise_layer_sources(
    sources: Iterable[LayerSource],
) -> List[LayerSource]:
    source_list = list(sources)
    if len(source_list) != 1:
        return source_list

    only = source_list[0]
    if not isinstance(only, (list, tuple)):
        return source_list

    items = list(only)
    if not items:
        return [only]

    if all(
        isinstance(item, Binding)
        or (
            isinstance(item, (tuple, list))
            and len(item) == 2
            and isinstance(item[0], str)
        )
        for item in items
    ):
        return [items]
    return items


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
    *,
    override: bool = True,
    environ: Optional[Mapping[str, Optional[str]]] = None,
    sequential: bool = False,
    layers: Optional[Iterable[LayerSource]] = None,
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
        override: Whether variables in the input take precedence over values in
            `environ` while expanding references.
        environ: Read-only environment used for lookups. Defaults to
            `os.environ`. This function never writes to it.
        sequential: Use the original single-file, declaration-order resolution.
        layers: Additional lower-to-higher-priority inputs. When provided, the
            `dotenv_path` or `stream` is treated as the first layer.

    If both `dotenv_path` and `stream` are `None`, `find_dotenv()` is used to find the
    .env file.
    """
    if sequential:
        if layers:
            raise ValueError("layers cannot be combined with sequential parsing")
        return dotenv_values_sequential(
            dotenv_path=dotenv_path,
            stream=stream,
            verbose=verbose,
            interpolate=interpolate,
            override=override,
            encoding=encoding,
        )

    source_list: List[LayerSource] = []
    if dotenv_path is not None:
        source_list.append(dotenv_path)
    elif stream is not None:
        source_list.append(stream)

    if layers is not None:
        source_list.extend(_normalise_layer_sources(layers))

    if not source_list and layers is None:
        source_list = [find_dotenv()]

    declaration_layers = [
        _declarations_from_source(
            source,
            index,
            encoding=encoding,
            verbose=verbose,
        )
        for index, source in enumerate(source_list)
    ]

    if layers is None:
        flat_declarations = [
            declaration
            for layer_declarations in declaration_layers
            for declaration in layer_declarations
        ]
        declaration_layers = _infer_declaration_layers(flat_declarations)

    return _resolve_layered_declarations(
        declaration_layers,
        environ=os.environ if environ is None else environ,
        override=override,
        interpolate=interpolate,
    )


def dotenv_values_layered(
    *sources: LayerSource,
    layers: Optional[Iterable[LayerSource]] = None,
    verbose: bool = False,
    interpolate: bool = True,
    encoding: Optional[str] = "utf-8",
    override: bool = True,
    environ: Optional[Mapping[str, Optional[str]]] = None,
) -> LayeredValues:
    """Resolve lower-to-higher-priority .env inputs without mutating the environment.

    Each input is resolved against values from earlier layers and declarations
    visible in its own layer. Once a layer is resolved, derived values are fixed:
    later layers may override the source variables, but not retroactively change
    derived values from an earlier layer.

    A cycle inside one layer is reported on the returned mapping's `cycles`
    attribute, and through a warning. Other declarations in that layer still
    resolve normally.
    """
    if sources and layers is not None:
        raise ValueError("pass layers either positionally or by keyword")

    source_list = _normalise_layer_sources(sources if layers is None else layers)
    if not source_list and layers is None:
        source_list = [find_dotenv()]

    declaration_layers = [
        _declarations_from_source(
            source,
            index,
            encoding=encoding,
            verbose=verbose,
        )
        for index, source in enumerate(source_list)
    ]
    if len(declaration_layers) == 1:
        declaration_layers = _infer_declaration_layers(declaration_layers[0])

    return _resolve_layered_declarations(
        declaration_layers,
        environ=os.environ if environ is None else environ,
        override=override,
        interpolate=interpolate,
    )


dotenv_values_for_layers = dotenv_values_layered
resolve_dotenv_layers = dotenv_values_layered


def dotenv_values_sequential(
    dotenv_path: Optional[StrPath] = None,
    stream: Optional[IO[str]] = None,
    verbose: bool = False,
    interpolate: bool = True,
    encoding: Optional[str] = "utf-8",
    *,
    override: bool = True,
) -> Dict[str, Optional[str]]:
    """Parse one input using the original declaration-order resolution."""
    if dotenv_path is None and stream is None:
        dotenv_path = find_dotenv()

    return DotEnv(
        dotenv_path=dotenv_path,
        stream=stream,
        verbose=verbose,
        interpolate=interpolate,
        override=override,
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
