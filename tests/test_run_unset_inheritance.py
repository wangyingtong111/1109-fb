"""Acceptance coverage for explicit cancel-inheritance in ``dotenv run``.

The scenarios mirror the task contract: a key-only ``COLOR`` declaration is
an explicit unset marker when the new opt-in flag is used, ``ZONE=`` keeps
an explicit empty value, references default against the canceled view, and
the parent process environment is never modified.
"""

import json
import os
import subprocess
import sys
from pathlib import Path
from typing import Dict, List

from click.testing import CliRunner

import dotenv
from dotenv.cli import cli as dotenv_cli, remove_env_key
from dotenv.main import resolve_variables

SRC_DIR = str(Path(dotenv.__file__).resolve().parents[1])

READER_CODE = (
    "import os, json, sys; "
    "print(json.dumps(["
    "os.getenv('Color'), os.getenv('COLOR'), os.getenv('ZONE'), "
    "os.getenv('DEPENDENT'), os.getenv('COLORFUL'), "
    "sorted({k for k in os.environ if k.casefold() == 'color'})"
    "])); "
    "sys.exit(int(sys.argv[1]))"
)

CANCEL_FILE_CONTENT = "COLOR\nZONE=\nDEPENDENT=${COLOR:-fallback}\n"
EMPTY_FILE_CONTENT = "ZONE=\n"

SCENARIO_KEYS = ("Color", "COLOR", "ZONE", "DEPENDENT", "COLORFUL")


def _scenario_parent_env() -> Dict[str, str]:
    env = {
        key: value
        for key, value in os.environ.items()
        if key not in SCENARIO_KEYS
    }
    if sys.platform == "win32":
        env["Color"] = "inherited"
    else:
        env["COLOR"] = "inherited"
    env["ZONE"] = "original"
    env["COLORFUL"] = "neighbor"
    env["PYTHONPATH"] = SRC_DIR + (
        os.pathsep + env["PYTHONPATH"] if env.get("PYTHONPATH") else ""
    )
    return env


def _run_dotenv_subprocess(
    env_file: Path,
    run_args: List[str],
    parent_env: Dict[str, str],
    exit_code: int = 0,
    use_reader: bool = True,
) -> subprocess.CompletedProcess:
    command = [sys.executable, "-m", "dotenv", "-f", str(env_file), "run", *run_args]
    if use_reader:
        command.extend([sys.executable, "-c", READER_CODE, str(exit_code)])
    return subprocess.run(
        command,
        env=parent_env,
        capture_output=True,
        text=True,
        timeout=20,
    )


def _reader_payload(result: subprocess.CompletedProcess) -> List:
    lines = [line for line in result.stdout.strip().splitlines() if line.strip()]
    assert lines, f"no JSON output\nstdout={result.stdout!r}\nstderr={result.stderr!r}"
    return json.loads(lines[-1])


def test_unset_bare_keys_real_subprocess_cancels_inheritance(tmp_path, monkeypatch):
    """The exact scenario from the prompt, driven through a real subprocess."""
    env_file = tmp_path / "settings.env"
    env_file.write_text(CANCEL_FILE_CONTENT, encoding="utf-8")

    monkeypatch.setenv("ZONE", "original")
    monkeypatch.setenv("COLORFUL", "neighbor")
    if sys.platform == "win32":
        monkeypatch.setenv("Color", "inherited")
    else:
        monkeypatch.setenv("COLOR", "inherited")

    parent_env = _scenario_parent_env()
    result = _run_dotenv_subprocess(
        env_file, ["--unset-bare-keys"], parent_env, exit_code=7
    )

    assert result.returncode == 7, result.stderr
    payload = _reader_payload(result)
    color_color_spelling, color_upper_spelling, zone, dependent, colorful, variants = (
        payload
    )

    if sys.platform == "win32":
        # The cancellation declaration uses COLOR while the parent has Color:
        # no case variant of the key may reach the child.
        assert color_color_spelling is None
        assert color_upper_spelling is None
        assert variants == []
    else:
        # Other platforms keep case-sensitive key comparison.
        assert color_upper_spelling is None

    assert zone == ""
    assert dependent == "fallback"
    assert colorful == "neighbor"

    # The CLI tells the caller that the new semantics is in use.
    assert "unset-bare-keys" in result.stderr
    assert "COLOR" in result.stderr

    # The calling (parent) process keeps its original variables and values.
    assert os.environ["ZONE"] == "original"
    assert os.environ["COLORFUL"] == "neighbor"
    if sys.platform == "win32":
        assert os.environ["Color"] == "inherited"
    else:
        assert os.environ["COLOR"] == "inherited"
    assert parent_env["ZONE"] == "original"
    assert parent_env["COLORFUL"] == "neighbor"


def test_alternating_cancel_empty_and_disabled_runs(tmp_path, monkeypatch):
    """One driver alternates cancel / explicit-empty / legacy-mode invocations."""
    cancel_file = tmp_path / "cancel.env"
    cancel_file.write_text(CANCEL_FILE_CONTENT, encoding="utf-8")
    empty_file = tmp_path / "empty.env"
    empty_file.write_text(EMPTY_FILE_CONTENT, encoding="utf-8")

    for key, value in (
        ("Color", "inherited"),
        ("ZONE", "original"),
        ("COLORFUL", "neighbor"),
    ):
        monkeypatch.setenv(key, value)

    parent_env = _scenario_parent_env()

    # 1. Cancel declaration with the new mode enabled; child exits nonzero (7).
    canceled = _run_dotenv_subprocess(
        cancel_file, ["--unset-bare-keys"], parent_env, exit_code=7
    )
    assert canceled.returncode == 7, canceled.stderr
    payload = _reader_payload(canceled)
    assert payload[2] == ""
    assert payload[3] == "fallback"
    assert payload[4] == "neighbor"
    if sys.platform == "win32":
        assert payload[0] is None and payload[5] == []

    # 2. Explicit empty value is passed through as an empty string (legacy path).
    emptied = _run_dotenv_subprocess(empty_file, [], parent_env, exit_code=0)
    assert emptied.returncode == 0, emptied.stderr
    empty_payload = _reader_payload(emptied)
    assert empty_payload[2] == ""

    # 3. New mode disabled: the same bare declaration keeps historical behavior.
    legacy = _run_dotenv_subprocess(cancel_file, [], parent_env, exit_code=0)
    assert legacy.returncode == 0, legacy.stderr
    legacy_payload = _reader_payload(legacy)
    if sys.platform == "win32":
        assert legacy_payload[0] == "inherited"
        assert [key.casefold() for key in legacy_payload[5]] == ["color"]
    assert legacy_payload[2] == ""
    assert legacy_payload[4] == "neighbor"
    assert "unset-bare-keys" not in legacy.stderr

    # 4. A failing command in cancel mode reports the error and propagates exit 1.
    missing = _run_dotenv_subprocess(
        cancel_file,
        ["--unset-bare-keys", "dotenv-acceptance-command-does-not-exist"],
        parent_env,
        use_reader=False,
    )
    assert missing.returncode == 1
    assert "Command not found" in missing.stderr

    # 5. An alias flag enables the same semantics and a nonzero child code propagates.
    aliased = _run_dotenv_subprocess(
        cancel_file, ["--cancel-inherited"], parent_env, exit_code=3
    )
    assert aliased.returncode == 3, aliased.stderr
    alias_payload = _reader_payload(aliased)
    assert alias_payload[3] == "fallback"
    if sys.platform == "win32":
        assert alias_payload[0] is None and alias_payload[5] == []

    # After successful and exceptional runs the parent snapshot is intact.
    assert parent_env["Color"] == "inherited"
    assert parent_env["ZONE"] == "original"
    assert parent_env["COLORFUL"] == "neighbor"
    assert os.environ["Color"] == "inherited"
    assert os.environ["ZONE"] == "original"
    assert os.environ["COLORFUL"] == "neighbor"


def test_run_flag_passes_none_markers_to_run_command(dotenv_path, monkeypatch):
    dotenv_path.write_text(CANCEL_FILE_CONTENT, encoding="utf-8")
    captured: Dict[str, object] = {}

    def fake_run_command(command, env):
        captured["command"] = command
        captured["env"] = dict(env)

    monkeypatch.setattr("dotenv.cli.run_command", fake_run_command)
    runner = CliRunner()
    result = runner.invoke(
        dotenv_cli,
        ["--file", str(dotenv_path), "run", "--unset-bare-keys", "worker"],
    )

    assert result.exit_code == 0, result.output
    env = captured["env"]
    assert env["COLOR"] is None
    assert env["ZONE"] == ""
    assert env["DEPENDENT"] == "fallback"
    assert "COLOR" in result.output


def test_run_without_flag_keeps_legacy_bare_key_ignored(dotenv_path, monkeypatch):
    dotenv_path.write_text("COLOR\nZONE=\n", encoding="utf-8")
    captured: Dict[str, object] = {}

    def fake_run_command(command, env):
        captured["env"] = dict(env)

    monkeypatch.setattr("dotenv.cli.run_command", fake_run_command)
    runner = CliRunner()
    result = runner.invoke(
        dotenv_cli, ["--file", str(dotenv_path), "run", "worker"]
    )

    assert result.exit_code == 0, result.output
    env = captured["env"]
    assert "COLOR" not in env
    assert env["ZONE"] == ""


def test_remove_env_key_platform_rules():
    windows_env = {"Color": "inherited", "ZONE": "original", "COLORFUL": "neighbor"}
    remove_env_key(windows_env, "COLOR", case_insensitive=True)
    assert "Color" not in windows_env
    assert "COLOR" not in windows_env
    assert windows_env["ZONE"] == "original"
    assert windows_env["COLORFUL"] == "neighbor"

    posix_env = {"Color": "inherited", "COLOR": "upper", "ZONE": "original"}
    remove_env_key(posix_env, "COLOR", case_insensitive=False)
    assert "COLOR" not in posix_env
    assert posix_env["Color"] == "inherited"
    assert posix_env["ZONE"] == "original"


def test_resolve_variables_canceled_key_uses_default(monkeypatch):
    monkeypatch.setenv("COLOR", "inherited")
    resolved = resolve_variables(
        [("COLOR", None), ("DEPENDENT", "${COLOR:-fallback}")],
        override=True,
        unset_keys=["COLOR"],
    )
    assert resolved["COLOR"] is None
    assert resolved["DEPENDENT"] == "fallback"


def test_resolve_variables_windows_casefold_cancel(monkeypatch):
    monkeypatch.setenv("Color", "inherited")
    resolved = resolve_variables(
        [("COLOR", None), ("DEPENDENT", "${COLOR:-fallback}")],
        override=True,
        unset_keys=["COLOR"],
        case_insensitive_unset=True,
    )
    assert resolved["DEPENDENT"] == "fallback"


def test_cli_help_documents_opt_in_flag():
    runner = CliRunner()
    result = runner.invoke(dotenv_cli, ["run", "--help"])
    assert result.exit_code == 0
    assert "--unset-bare-keys" in result.output
    assert "--override" in result.output
    assert "--no-override" in result.output
