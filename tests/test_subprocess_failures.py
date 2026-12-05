"""Distinguishing the two ways a hook subprocess call can fail.

These tests deliberately use only the standard library (plus pytest) so they
can run in minimal environments.
"""

from contextlib import contextmanager
import os
from os.path import abspath, dirname, exists, isfile
from os.path import join as pjoin
import shutil

import pytest

from pyproject_hooks import (
    BuildBackendHookCaller,
    HookCallError,
    HookResultUnavailable,
    SubprocessRunnerError,
    default_subprocess_runner,
)
from tests.compat import tomllib


SAMPLES_DIR = pjoin(dirname(abspath(__file__)), "samples")
BUILDSYS_PKGS = pjoin(SAMPLES_DIR, "buildsys_pkgs")
WORK_BASE = pjoin(abspath(pjoin(dirname(abspath(__file__)), "..")), ".pytest-work")
_WORK_COUNTER = {"n": 0}


def get_hooks(pkg, runner, **kwargs):
    source_dir = pjoin(SAMPLES_DIR, pkg)
    with open(pjoin(source_dir, "pyproject.toml"), "rb") as f:
        data = tomllib.load(f)
    return BuildBackendHookCaller(
        source_dir,
        data["build-system"]["build-backend"],
        runner=runner,
        **kwargs,
    )


def backend_call_count(log_path):
    if not exists(log_path):
        return 0
    with open(log_path, encoding="utf-8") as f:
        return sum(1 for line in f if line.strip() == "build_wheel")


@pytest.fixture
def workdir():
    # Plain directories rather than tempfile.mkdtemp: some sandboxes give
    # mkdtemp directories an ACL that blocks the creating user from writing.
    os.makedirs(WORK_BASE, exist_ok=True)
    _WORK_COUNTER["n"] += 1
    path = pjoin(WORK_BASE, f"work-{_WORK_COUNTER['n']}")
    os.makedirs(path, exist_ok=True)
    yield path
    shutil.rmtree(path, ignore_errors=True)


@contextmanager
def backend_env(log_path):
    saved = {k: os.environ.get(k) for k in ("PYTHONPATH", "MARKED_BUILDSYS_LOG")}
    os.environ["PYTHONPATH"] = BUILDSYS_PKGS
    os.environ["MARKED_BUILDSYS_LOG"] = log_path
    try:
        yield
    finally:
        for key, value in saved.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value


class RunnerThatDropsResult:
    """Lets the hook run fully, then removes output.json before readback."""

    def __init__(self):
        self.control_dir = None

    def __call__(self, cmd, cwd=None, extra_environ=None):
        self.control_dir = cmd[-1]
        default_subprocess_runner(cmd, cwd=cwd, extra_environ=extra_environ)
        # The hook finished and wrote its real artifact; only the JSON return
        # channel is destroyed.
        os.remove(pjoin(self.control_dir, "output.json"))


class RunnerThatFailsBeforeStart:
    """Fails before ever launching the hook subprocess."""

    def __call__(self, cmd, cwd=None, extra_environ=None):
        raise RuntimeError("runner refused to start the subprocess")


def test_result_lost_after_hook_ran_is_not_retryable(workdir):
    log_path = pjoin(workdir, "backend-calls.log")
    wheel_dir = pjoin(workdir, "wheels")
    os.mkdir(wheel_dir)
    # A pre-existing, unrelated file must not count as this hook's output.
    stale = pjoin(wheel_dir, "stale-9.9-py3-none-any.whl")
    with open(stale, "w", encoding="utf-8") as f:
        f.write("left over from an earlier run")

    runner = RunnerThatDropsResult()
    hooks = get_hooks("pkg_marked", runner)
    with backend_env(log_path):
        with pytest.raises(HookResultUnavailable) as exc_info:
            hooks.build_wheel(wheel_dir, {})

    err = exc_info.value
    assert isinstance(err, HookCallError)
    assert err.retryable is False
    assert err.hook_name == "build_wheel"

    # The backend really ran, exactly once, and its marked artifact is present.
    assert backend_call_count(log_path) == 1
    artifacts = set(err.new_artifacts)
    assert stale not in artifacts
    wheel = pjoin(wheel_dir, "marked-1.0-py3-none-any.whl")
    assert wheel in artifacts
    assert isfile(wheel)


def test_pre_existing_output_does_not_mask_a_pre_start_failure(workdir):
    log_path = pjoin(workdir, "backend-calls.log")
    wheel_dir = pjoin(workdir, "wheels")
    os.mkdir(wheel_dir)
    stale = pjoin(wheel_dir, "stale-9.9-py3-none-any.whl")
    with open(stale, "w", encoding="utf-8") as f:
        f.write("left over from an earlier run")

    hooks = get_hooks("pkg_marked", RunnerThatFailsBeforeStart())
    with backend_env(log_path):
        with pytest.raises(SubprocessRunnerError) as exc_info:
            hooks.build_wheel(wheel_dir, {})

    err = exc_info.value
    assert isinstance(err, HookCallError)
    assert err.retryable is True
    # The stale file is not reported as a freshly produced artifact.
    assert err.new_artifacts == []
    assert stale not in err.new_artifacts
    # The original runner error is retained, programmatically.
    assert isinstance(err.runner_error, RuntimeError)
    assert err.__cause__ is err.runner_error
    assert "refused to start" in str(err.runner_error)
    # The backend never ran.
    assert backend_call_count(log_path) == 0
    assert not exists(pjoin(wheel_dir, "marked-1.0-py3-none-any.whl"))


def test_retry_after_pre_start_failure_produces_the_artifact(workdir):
    log_path = pjoin(workdir, "backend-calls.log")
    wheel_dir = pjoin(workdir, "wheels")
    os.mkdir(wheel_dir)

    failing = get_hooks("pkg_marked", RunnerThatFailsBeforeStart())
    with backend_env(log_path):
        with pytest.raises(SubprocessRunnerError):
            failing.build_wheel(wheel_dir, {})
        assert backend_call_count(log_path) == 0

        # The caller chooses to retry with a working runner; only now is the
        # wheel produced.
        working = get_hooks("pkg_marked", default_subprocess_runner)
        result = working.build_wheel(wheel_dir, {})

    assert result == "marked-1.0-py3-none-any.whl"
    assert backend_call_count(log_path) == 1
    assert isfile(pjoin(wheel_dir, result))


def test_two_failure_states_are_distinct_classes(workdir):
    log_path = pjoin(workdir, "backend-calls.log")
    with backend_env(log_path):
        pre_start = get_hooks("pkg_marked", RunnerThatFailsBeforeStart())
        with pytest.raises(HookCallError) as exc_info:
            pre_start.build_wheel(workdir, {})
        assert isinstance(exc_info.value, SubprocessRunnerError)
        assert not isinstance(exc_info.value, HookResultUnavailable)

        after_hook_dir = pjoin(workdir, "after")
        os.mkdir(after_hook_dir)
        after_hook = get_hooks("pkg_marked", RunnerThatDropsResult())
        with pytest.raises(HookCallError) as exc_info:
            after_hook.build_wheel(after_hook_dir, {})
        assert isinstance(exc_info.value, HookResultUnavailable)
        assert not isinstance(exc_info.value, SubprocessRunnerError)
