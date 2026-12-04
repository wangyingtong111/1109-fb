import json
import os
import shlex
import shutil
import sys
from contextlib import contextmanager
from typing import IO, Any, Dict, Iterator, List, Optional

if sys.platform == "win32":
    from subprocess import Popen

try:
    import click
except ImportError:
    sys.stderr.write(
        "It seems python-dotenv is not installed with cli option. \n"
        'Run pip install "python-dotenv[cli]" to fix this.'
    )
    sys.exit(1)

from .main import DotEnv, dotenv_values, resolve_variables, set_key, unset_key
from .version import __version__


def enumerate_env() -> Optional[str]:
    """
    Return a path for the ${pwd}/.env file.

    If pwd does not exist, return None.
    """
    try:
        cwd = os.getcwd()
    except FileNotFoundError:
        return None
    path = os.path.join(cwd, ".env")
    return path


def remove_env_key(env: Dict[str, str], key: str, *, case_insensitive: bool) -> None:
    """Remove ``key`` from a copied environment mapping.

    Environment variables compare case-insensitively on Windows, so a
    cancellation declaration spelled ``COLOR`` must also remove an inherited
    ``Color`` entry. On case-sensitive platforms only the exact spelling is
    removed.
    """
    if case_insensitive:
        folded_key = key.casefold()
        for existing_key in list(env):
            if existing_key.casefold() == folded_key:
                del env[existing_key]
    else:
        env.pop(key, None)


@click.group()
@click.option(
    "-f",
    "--file",
    default=enumerate_env(),
    type=click.Path(file_okay=True),
    help="Location of the .env file, defaults to .env file in current working directory.",
)
@click.option(
    "-q",
    "--quote",
    default="always",
    type=click.Choice(["always", "never", "auto"]),
    help="Whether to quote or not the variable values. Default mode is always. This does not affect parsing.",
)
@click.option(
    "-e",
    "--export",
    default=False,
    type=click.BOOL,
    help="Whether to write the dot file as an executable bash script.",
)
@click.version_option(version=__version__)
@click.pass_context
def cli(ctx: click.Context, file: Any, quote: Any, export: Any) -> None:
    """This script is used to set, get or unset values from a .env file."""
    if file is not None:
        file = os.path.expanduser(file)
    ctx.obj = {"QUOTE": quote, "EXPORT": export, "FILE": file}


@contextmanager
def stream_file(path: os.PathLike) -> Iterator[IO[str]]:
    """
    Open a file and yield the corresponding (decoded) stream.

    Exits with error code 2 if the file cannot be opened.
    """

    try:
        with open(path) as stream:
            yield stream
    except OSError as exc:
        print(f"Error opening env file: {exc}", file=sys.stderr)
        sys.exit(2)


@cli.command(name="list")
@click.pass_context
@click.option(
    "--format",
    "output_format",
    default="simple",
    type=click.Choice(["simple", "json", "shell", "export"]),
    help="The format in which to display the list. Default format is simple, "
    "which displays name=value without quotes.",
)
def list_values(ctx: click.Context, output_format: str) -> None:
    """Display all the stored key/value."""
    file = ctx.obj["FILE"]

    with stream_file(file) as stream:
        values = dotenv_values(stream=stream)

    if output_format == "json":
        click.echo(json.dumps(values, indent=2, sort_keys=True))
    else:
        prefix = "export " if output_format == "export" else ""
        for k in sorted(values):
            v = values[k]
            if v is not None:
                if output_format in ("export", "shell"):
                    v = shlex.quote(v)
                click.echo(f"{prefix}{k}={v}")


@cli.command(name="set")
@click.pass_context
@click.argument("key", required=True)
@click.argument("value", required=True)
def set_value(ctx: click.Context, key: Any, value: Any) -> None:
    """
    Store the given key/value.

    This doesn't follow symlinks, to avoid accidentally modifying a file at a
    potentially untrusted path.
    """

    file = ctx.obj["FILE"]
    quote = ctx.obj["QUOTE"]
    export = ctx.obj["EXPORT"]
    try:
        success, key, value = set_key(file, key, value, quote, export)
    except OSError as exc:
        print(f"Error writing env file: {exc}", file=sys.stderr)
        sys.exit(2)
    if success:
        click.echo(f"{key}={value}")
    else:
        sys.exit(1)


@cli.command()
@click.pass_context
@click.argument("key", required=True)
def get(ctx: click.Context, key: Any) -> None:
    """Retrieve the value for the given key."""
    file = ctx.obj["FILE"]

    with stream_file(file) as stream:
        values = dotenv_values(stream=stream)

    # Empty strings are valid values; only missing keys / bare keys (None) fail.
    if key not in values or values[key] is None:
        sys.exit(1)
    click.echo(values[key])


@cli.command()
@click.pass_context
@click.argument("key", required=True)
def unset(ctx: click.Context, key: Any) -> None:
    """
    Removes the given key.

    This doesn't follow symlinks, to avoid accidentally modifying a file at a
    potentially untrusted path.
    """
    file = ctx.obj["FILE"]
    quote = ctx.obj["QUOTE"]
    try:
        success, key = unset_key(file, key, quote)
    except OSError as exc:
        print(f"Error writing env file: {exc}", file=sys.stderr)
        sys.exit(2)
    if success:
        click.echo(f"Successfully removed {key}")
    else:
        sys.exit(1)


@cli.command(
    context_settings={
        "allow_extra_args": True,
        "allow_interspersed_args": False,
        "ignore_unknown_options": True,
    }
)
@click.pass_context
@click.option(
    "--override/--no-override",
    default=True,
    help="Override variables from the environment file with those from the .env file.",
)
@click.option(
    "--unset-bare-keys",
    "--unset-bare",
    "--bare-keys-unset",
    "--cancel-inherited",
    "unset_bare_keys",
    is_flag=True,
    default=False,
    help=(
        "Treat key-only lines without an '=' (for example 'COLOR') as explicit "
        "unset declarations: the named variable is removed from the environment "
        "snapshot passed to the command, cancelling inheritance from the parent "
        "process. An empty assignment such as 'ZONE=' still passes an empty value. "
        "Disabled by default, so key-only lines keep being ignored."
    ),
)
@click.argument("commandline", nargs=-1, type=click.UNPROCESSED)
def run(
    ctx: click.Context,
    override: bool,
    unset_bare_keys: bool,
    commandline: tuple[str, ...],
) -> None:
    """Run command with environment variables present."""
    file = ctx.obj["FILE"]
    if not os.path.isfile(file):
        raise click.BadParameter(
            f"Invalid value for '-f' \"{file}\" does not exist.", ctx=ctx
        )

    dotenv_as_dict: Dict[str, Optional[str]] = {}
    if not unset_bare_keys:
        # Historical behavior: key-only declarations parse to None and are
        # ignored; only assigned values are added to the command environment.
        for key, value in DotEnv(
            file, override=override, encoding="utf-8"
        ).dict().items():
            if value is not None and (override or key not in os.environ):
                dotenv_as_dict[key] = value
    else:
        # Explicit cancel-inheritance mode. Key-only lines become deletion
        # markers (None) that run_command applies to the copied snapshot.
        # Resolution runs against the same synthesized view so references to
        # a canceled key fall back to their defaults.
        dotenv_file = DotEnv(file, override=override, encoding="utf-8")
        raw_values = list(dotenv_file.parse())
        canceled_keys = [key for key, value in raw_values if value is None]
        resolved = resolve_variables(
            raw_values,
            override=override,
            unset_keys=canceled_keys,
            case_insensitive_unset=(sys.platform == "win32"),
        )
        for key, value in resolved.items():
            if value is None:
                dotenv_as_dict[key] = None
            elif override or key not in os.environ:
                dotenv_as_dict[key] = value

    if not commandline:
        click.echo("No command given.")
        sys.exit(1)

    marker_keys = [key for key, value in dotenv_as_dict.items() if value is None]
    if marker_keys:
        click.echo(
            "dotenv run: unset-bare-keys is active; key-only declaration(s) "
            "are unset for this command only: " + ", ".join(marker_keys),
            err=True,
        )

    run_command([*commandline, *ctx.args], dotenv_as_dict)


def run_command(command: List[str], env: Dict[str, Optional[str]]) -> None:
    """Replace the current process with the specified command.

    Replaces the current process with the specified command and the variables from `env`
    added in the current environment variables.

    A value of ``None`` in ``env`` is an explicit unset marker: the matching
    key is removed from the environment snapshot. On Windows environment keys
    compare case-insensitively, so every spelling variant is removed; on
    other platforms only the exact key is removed.

    Parameters
    ----------
    command: List[str]
        The command and it's parameters
    env: Dict
        The additional environment variables, or ``None`` markers for keys
        that must not be inherited by the command

    Returns
    -------
    None
        This function does not return any value. It replaces the current process with the new one.

    """
    # Copy the current environment so the calling process (and its parent
    # environment) is never modified by the run.
    cmd_env = os.environ.copy()
    case_insensitive_keys = sys.platform == "win32"
    for key, value in env.items():
        if value is None:
            remove_env_key(cmd_env, key, case_insensitive=case_insensitive_keys)
        else:
            cmd_env[key] = value

    if sys.platform == "win32":
        # Resolve the command as suggested in Python's docs
        # (https://docs.python.org/3/library/subprocess.html#popen-constructor).
        executable = shutil.which(command[0], path=cmd_env.get("PATH"))
        try:
            # `execvpe` on Windows returns control immediately.
            p = Popen(
                command,
                executable=executable,
                universal_newlines=True,
                bufsize=0,
                shell=False,
                env=cmd_env,
            )
        except FileNotFoundError:
            print(f"Command not found: {command[0]}", file=sys.stderr)
            sys.exit(1)

        _, _ = p.communicate()

        sys.exit(p.returncode)
    else:
        try:
            os.execvpe(command[0], args=command, env=cmd_env)
        except FileNotFoundError:
            print(f"Command not found: {command[0]}", file=sys.stderr)
            sys.exit(1)
