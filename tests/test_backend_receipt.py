from os import pathsep
from os.path import abspath, dirname, join as pjoin

import pytest
from testpath import modified_env
from testpath.tempdir import TemporaryDirectory

from pyproject_hooks import (
    BackendReceipt,
    BackendSourceChanged,
    BackendUnavailable,
    BuildBackendHookCaller,
)


SAMPLES_DIR = pjoin(dirname(abspath(__file__)), "samples")
RECEIPT_SOURCES = pjoin(SAMPLES_DIR, "receipt_sources")
FIRST_DIR = pjoin(RECEIPT_SOURCES, "first")
SECOND_DIR = pjoin(RECEIPT_SOURCES, "second")
PROJECT_DIR = pjoin(RECEIPT_SOURCES, "project")


def _make_caller(order, backend="dupebackend", runner=None):
    if order == "first":
        directories = [FIRST_DIR, SECOND_DIR]
    else:
        directories = [SECOND_DIR, FIRST_DIR]
    return BuildBackendHookCaller(PROJECT_DIR, backend, runner=runner), directories


@pytest.fixture
def logdir(tmp_path, monkeypatch):
    log_dir = tmp_path / "logs"
    log_dir.mkdir()
    monkeypatch.setenv("TEST_RECEIPT_LOGDIR", str(log_dir))
    return log_dir


def _pythonpath(directories):
    return modified_env({"PYTHONPATH": pathsep.join(directories)})


def test_get_backend_receipt_describes_loaded_module(logdir):
    caller, directories = _make_caller("first")
    with _pythonpath(directories):
        receipt = caller.get_backend_receipt()

    assert isinstance(receipt, BackendReceipt)
    assert receipt.backend == "dupebackend"
    assert receipt.backend_module == "dupebackend"
    assert receipt.object_path == ""
    assert receipt.backend_file == abspath(
        pjoin(FIRST_DIR, "dupebackend", "__init__.py")
    )
    assert receipt.cwd == abspath(PROJECT_DIR)
    assert caller.last_backend_receipt == receipt


def test_receipt_guarded_build_detects_swapped_source(logdir):
    caller, directories = _make_caller("first")
    with _pythonpath(directories):
        features = caller._supported_features()
        receipt = caller.get_backend_receipt()

    # Both copies advertise the same capabilities.
    swapped_caller, swapped_directories = _make_caller("second")
    with _pythonpath(swapped_directories):
        assert swapped_caller._supported_features() == features

        with TemporaryDirectory() as wheel_dir:
            with pytest.raises(BackendSourceChanged) as exc_info:
                swapped_caller.build_with_receipt(
                    "build_wheel",
                    {
                        "wheel_directory": wheel_dir,
                        "config_settings": {},
                        "metadata_directory": None,
                    },
                    receipt,
                )

    error = exc_info.value
    assert error.expected.backend_file == receipt.backend_file
    assert error.actual.backend_file == abspath(
        pjoin(SECOND_DIR, "dupebackend", "__init__.py")
    )
    # The build hook never ran: only the import happened in the subprocess.
    assert not (logdir / "calls.log").exists()


def test_same_source_builds_in_fresh_subprocess(logdir):
    caller, directories = _make_caller("first")
    with _pythonpath(directories):
        receipt = caller.get_backend_receipt()

    # A brand new caller (and therefore fresh subprocesses) reusing the order
    # that produced the receipt keeps building normally.
    rebuilt_caller, rebuilt_directories = _make_caller("first")
    with _pythonpath(rebuilt_directories):
        with TemporaryDirectory() as wheel_dir:
            result = rebuilt_caller.build_with_receipt(
                "build_wheel",
                {
                    "wheel_directory": wheel_dir,
                    "config_settings": {},
                    "metadata_directory": None,
                },
                receipt,
            )

    assert result == "pkg-1.0-py3-none-any.whl"
    assert (logdir / "calls.log").read_text(encoding="utf-8").startswith(
        f"first:build_wheel:{abspath(PROJECT_DIR)}"
    )


def test_receipt_matches_actually_loaded_submodule(logdir):
    caller, directories = _make_caller(
        "first", backend="dupebackend.hooks:api"
    )
    with _pythonpath(directories):
        receipt = caller.get_backend_receipt()

    # The receipt must name the submodule that really carries the entry object
    # rather than the top-level package from the entry point.
    assert receipt.backend_module == "dupebackend.hooks"
    assert receipt.object_path == "api"
    assert receipt.backend_file == abspath(
        pjoin(FIRST_DIR, "dupebackend", "hooks", "__init__.py")
    )

    with _pythonpath(directories):
        with TemporaryDirectory() as wheel_dir:
            result = caller.build_with_receipt(
                "build_wheel",
                {
                    "wheel_directory": wheel_dir,
                    "config_settings": {},
                    "metadata_directory": None,
                },
                receipt,
            )
        assert result == "pkg-1.0-py3-none-any.whl"

        swapped, swapped_directories = _make_caller(
            "second", backend="dupebackend.hooks:api"
        )
        with _pythonpath(swapped_directories), TemporaryDirectory() as wheel_dir:
            with pytest.raises(BackendSourceChanged) as exc_info:
                swapped.build_with_receipt(
                    "build_wheel",
                    {
                        "wheel_directory": wheel_dir,
                        "config_settings": {},
                        "metadata_directory": None,
                    },
                    receipt,
                )
        assert exc_info.value.actual.backend_module == "dupebackend.hooks"
        assert exc_info.value.actual.backend_file == abspath(
            pjoin(SECOND_DIR, "dupebackend", "hooks", "__init__.py")
        )


def test_receipt_when_entry_point_is_a_submodule(logdir):
    caller, directories = _make_caller(
        "first", backend="dupebackend.hooks"
    )
    with _pythonpath(directories):
        receipt = caller.get_backend_receipt()

    assert receipt.backend_module == "dupebackend.hooks"
    assert receipt.object_path == ""
    assert receipt.backend_file == abspath(
        pjoin(FIRST_DIR, "dupebackend", "hooks", "__init__.py")
    )


def test_receipt_flow_uses_custom_runner(logdir):
    calls = []

    def recording_runner(cmd, cwd=None, extra_environ=None):
        import os
        import subprocess

        calls.append((list(cmd), cwd, dict(extra_environ or {})))
        env = os.environ.copy()
        env.update(extra_environ or {})
        subprocess.run(cmd, cwd=cwd, env=env, check=True)

    caller, directories = _make_caller("first", runner=recording_runner)
    with _pythonpath(directories):
        receipt = caller.get_backend_receipt()
        with TemporaryDirectory() as wheel_dir:
            result = caller.build_with_receipt(
                "build_wheel",
                {
                    "wheel_directory": wheel_dir,
                    "config_settings": {},
                    "metadata_directory": None,
                },
                receipt,
            )

    assert result == "pkg-1.0-py3-none-any.whl"
    assert len(calls) == 2
    assert all(cwd == abspath(PROJECT_DIR) for _, cwd, _ in calls)
    assert (
        calls[0][2]["_PYPROJECT_HOOKS_BUILD_BACKEND"] == "dupebackend"
    )
    assert "_PYPROJECT_HOOKS_EXPECTED_RECEIPT_JSON" in calls[1][2]
    assert (
        calls[1][2]["_PYPROJECT_HOOKS_EXPECTED_RECEIPT_JSON"] == receipt.as_env()
    )


def test_plain_call_keeps_return_value_and_records_receipt(logdir):
    caller, directories = _make_caller("first")
    assert caller.last_backend_receipt is None
    with _pythonpath(directories):
        result = caller.get_requires_for_build_wheel({})

    assert result == ["wheelwright"]
    assert isinstance(caller.last_backend_receipt, BackendReceipt)
    assert caller.last_backend_receipt.backend_module == "dupebackend"


def test_backend_unavailable_still_raised(logdir):
    caller = BuildBackendHookCaller(PROJECT_DIR, "no_such_backend_xyz")
    with modified_env({"PYTHONPATH": FIRST_DIR}):
        with pytest.raises(BackendUnavailable) as exc_info:
            caller.get_requires_for_build_wheel({})
    assert exc_info.value.backend_name == "no_such_backend_xyz"

    with modified_env({"PYTHONPATH": FIRST_DIR}):
        with pytest.raises(BackendUnavailable):
            BuildBackendHookCaller(
                PROJECT_DIR, "no_such_backend_xyz"
            ).get_backend_receipt()
