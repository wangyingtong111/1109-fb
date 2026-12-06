"""Tests for the explicit sdist -> wheel fallback with output tracking.

These exercise the scenario described for the fallback mode: a previous
round's source artifact stays in the output directory, a failed sdist attempt
leaves a same-suffix partial file and raises ``UnsupportedOperation``, the
caller explicitly falls back to building a wheel exactly once, and the result
exposes file attribution and the files touched by the call.
"""

import subprocess
import tarfile
import zipfile
from os.path import join as pjoin

import pytest

from pyproject_hooks import BuildBackendHookCaller, BuildResult, UnsupportedOperation
from pyproject_hooks import quiet_subprocess_runner


OLD_SDIST = "previous-round-1.0.0.tar.gz"
OLD_CONTENT = b"previous-round source artifact still in use\n"
PARTIAL_SDIST = "demo-2.0.0.tar.gz"
WHEEL_NAME = "demo-2.0.0-py3-none-any.whl"
SDIST_NAME = "demo-1.0.0.tar.gz"


BACKEND_SOURCE = '''
import io
import os
import tarfile
import zipfile
from os.path import join as pjoin


class UnsupportedOperation(Exception):
    """Backend-local marker that the sdist cannot be produced."""


def build_sdist(sdist_directory, config_settings):
    mode = config_settings.get("mode", "ok")
    if mode == "partial_unsupported":
        target = "demo-2.0.0.tar.gz"
        with open(pjoin(sdist_directory, target), "wb") as f:
            f.write(b"partial-sdist-body-not-a-real-archive\\n")
            f.flush()
            os.fsync(f.fileno())
        raise UnsupportedOperation("backend cannot finish the sdist")
    if mode == "ordinary_error":
        target = "demo-2.0.0.tar.gz"
        with open(pjoin(sdist_directory, target), "wb") as f:
            f.write(b"partial-before-ordinary-failure\\n")
        raise RuntimeError("boom-real-backend-error")

    target = "demo-1.0.0.tar.gz"
    with tarfile.open(pjoin(sdist_directory, target), "w:gz") as tf:
        data = b"demo source\\n"
        info = tarfile.TarInfo("demo-1.0.0/demo.py")
        info.size = len(data)
        tf.addfile(info, io.BytesIO(data))
    return target


def build_wheel(wheel_directory, config_settings, metadata_directory=None):
    whl_name = "demo-2.0.0-py3-none-any.whl"
    with zipfile.ZipFile(pjoin(wheel_directory, whl_name), "w") as zf:
        zf.writestr("demo/__init__.py", "")
        zf.writestr(
            "demo-2.0.0.dist-info/METADATA",
            "Metadata-Version: 2.1\\nName: demo\\nVersion: 2.0.0\\n",
        )
        zf.writestr(
            "demo-2.0.0.dist-info/WHEEL",
            "Wheel-Version: 1.0\\nGenerator: test\\nRoot-Is-Purelib: true\\n"
            "Tag: py3-none-any\\n",
        )
    return whl_name
'''


class CountingRunner:
    """Wrap the quiet runner and record which hook subprocesses ran."""

    def __init__(self):
        self.hook_calls = []

    def __call__(self, cmd, cwd=None, extra_environ=None):
        self.hook_calls.append(cmd[2])
        return quiet_subprocess_runner(
            cmd, cwd=cwd, extra_environ=extra_environ
        )


@pytest.fixture
def scenario_project(tmp_path):
    project = tmp_path / "project"
    backend_dir = project / "backend"
    backend_dir.mkdir(parents=True)
    (backend_dir / "fallback_scenario_backend.py").write_text(
        BACKEND_SOURCE, encoding="utf-8"
    )
    dist = tmp_path / "dist"
    dist.mkdir()
    old_sdist = dist / OLD_SDIST
    old_sdist.write_bytes(OLD_CONTENT)

    runner = CountingRunner()
    hooks = BuildBackendHookCaller(
        str(project),
        "fallback_scenario_backend",
        backend_path=["backend"],
        runner=runner,
    )
    return {
        "tmp_path": tmp_path,
        "project": project,
        "dist": dist,
        "old_sdist": old_sdist,
        "runner": runner,
        "hooks": hooks,
    }


def test_fallback_scenario_tracks_files_and_attribution(scenario_project):
    dist = scenario_project["dist"]
    old_sdist = scenario_project["old_sdist"]
    hooks = scenario_project["hooks"]
    runner = scenario_project["runner"]
    partial_sdist = dist / PARTIAL_SDIST

    result = hooks.build_sdist_with_wheel_fallback(
        str(dist), {"mode": "partial_unsupported"}
    )

    assert isinstance(result, BuildResult)
    # The published artifact is the wheel chosen by the backend.
    assert result.name == WHEEL_NAME
    assert result.filename == WHEEL_NAME
    assert result.path == str(dist / WHEEL_NAME)
    assert result.kind == "wheel"
    assert result.artifact_type == "wheel"
    assert result.source == "wheel"
    assert result.builder == "build_wheel"
    assert result.fallback_used is True
    assert result.fell_back_to_wheel is True
    assert isinstance(result.error, UnsupportedOperation)
    assert (dist / WHEEL_NAME).is_file()
    assert zipfile.is_zipfile(dist / WHEEL_NAME)

    # The previous round's record keeps its name and content.
    assert old_sdist.is_file()
    assert old_sdist.read_bytes() == OLD_CONTENT
    assert str(old_sdist) in result.preexisting_files
    assert str(old_sdist) in result.previous_files

    # The failed attempt's partial same-suffix file is reported, not published.
    assert partial_sdist.is_file()
    assert str(partial_sdist) in result.failed_sdist_files
    assert str(partial_sdist) in result.partial_files
    assert str(partial_sdist) in result.created_files
    assert str(partial_sdist) in result.touched_files
    roles = {record.path: record.role for record in result.changes}
    assert roles[str(partial_sdist)] == "failed_sdist_output"
    assert roles[result.path] == "wheel_output"
    assert result.artifacts == [result.path]
    assert str(partial_sdist) not in result.publishable_artifacts

    # Wheel is built exactly once and the sdist hook ran once.
    assert runner.hook_calls.count("build_sdist") == 1
    assert runner.hook_calls.count("build_wheel") == 1

    # The directory holds exactly the previous record, the partial and wheel.
    assert sorted(path.name for path in dist.iterdir()) == sorted(
        [OLD_SDIST, PARTIAL_SDIST, WHEEL_NAME]
    )

    # The result is inspectable as data and via mapping access.
    assert result["name"] == WHEEL_NAME
    assert result.get("kind") == "wheel"
    assert result.to_dict()["fallback_used"] is True


def test_ordinary_error_propagates_and_does_not_fallback(scenario_project):
    dist = scenario_project["dist"]
    old_sdist = scenario_project["old_sdist"]
    hooks = scenario_project["hooks"]
    runner = scenario_project["runner"]

    with pytest.raises(subprocess.CalledProcessError) as exc_info:
        hooks.build_sdist_with_wheel_fallback(
            str(dist), {"mode": "ordinary_error"}
        )

    output = exc_info.value.stdout or b""
    if isinstance(output, bytes):
        output = output.decode("utf-8", 'replace')
    assert "boom-real-backend-error" in output

    assert runner.hook_calls.count("build_sdist") == 1
    assert runner.hook_calls.count("build_wheel") == 0
    assert old_sdist.is_file()
    assert old_sdist.read_bytes() == OLD_CONTENT
    assert (dist / PARTIAL_SDIST).is_file()
    assert not (dist / WHEEL_NAME).exists()


def test_discard_failed_outputs_removes_partial_but_keeps_old_record(
    scenario_project,
):
    dist = scenario_project["dist"]
    old_sdist = scenario_project["old_sdist"]
    hooks = scenario_project["hooks"]
    partial_sdist = dist / PARTIAL_SDIST

    result = hooks.build_sdist_with_wheel_fallback(
        str(dist),
        {"mode": "partial_unsupported"},
        discard_failed_outputs=True,
    )

    assert not partial_sdist.exists()
    assert str(partial_sdist) in result.removed_files
    assert str(partial_sdist) in result.failed_sdist_files
    assert old_sdist.is_file()
    assert old_sdist.read_bytes() == OLD_CONTENT
    assert (dist / WHEEL_NAME).is_file()
    assert sorted(path.name for path in dist.iterdir()) == sorted(
        [OLD_SDIST, WHEEL_NAME]
    )


def test_sdist_success_returns_sdist_attribution(scenario_project):
    dist = scenario_project["dist"]
    hooks = scenario_project["hooks"]

    result = hooks.build_sdist_with_wheel_fallback(
        str(dist), {"mode": "ok"}
    )

    assert result.kind == "sdist"
    assert result.fallback_used is False
    assert result.name == SDIST_NAME
    assert result.builder == "build_sdist"
    assert result.failed_sdist_files == []
    assert (dist / SDIST_NAME).is_file()
    assert tarfile.is_tarfile(dist / SDIST_NAME)


def test_legacy_entries_still_return_backend_chosen_names(scenario_project):
    dist = scenario_project["dist"]
    wheel_dir = scenario_project["tmp_path"] / "wheel-out"
    wheel_dir.mkdir()
    hooks = scenario_project["hooks"]

    sdist_name = hooks.build_sdist(str(dist), {"mode": "ok"})
    wheel_name = hooks.build_wheel(str(wheel_dir), {"mode": "ok"})

    assert isinstance(sdist_name, str)
    assert sdist_name == SDIST_NAME
    assert isinstance(wheel_name, str)
    assert wheel_name == WHEEL_NAME
    assert (dist / sdist_name).is_file()
    assert (wheel_dir / wheel_name).is_file()


@pytest.mark.parametrize(
    "kwargs",
    [
        {"fallback": True},
        {"fallback": "wheel"},
        {"fallback_to_wheel": True},
        {"allow_wheel_fallback": True},
    ],
)
def test_build_sdist_explicit_fallback_flags_return_result(
    scenario_project, kwargs
):
    dist = scenario_project["dist"]
    hooks = scenario_project["hooks"]

    result = hooks.build_sdist(
        str(dist), {"mode": "partial_unsupported"}, **kwargs
    )

    assert isinstance(result, BuildResult)
    assert result.kind == "wheel"
    assert result.fallback_used is True
    assert result.name == WHEEL_NAME


@pytest.mark.parametrize(
    "method_name",
    [
        "build_sdist_with_wheel_fallback",
        "build_sdist_with_fallback",
        "build_sdist_or_wheel",
        "build_sdist_fallback",
        "build_distribution",
    ],
)
def test_fallback_entry_point_aliases(scenario_project, method_name):
    dist = scenario_project["tmp_path"] / f"dist-{method_name}"
    dist.mkdir()
    (dist / OLD_SDIST).write_bytes(OLD_CONTENT)
    hooks = scenario_project["hooks"]

    result = getattr(hooks, method_name)(
        str(dist), {"mode": "partial_unsupported"}
    )

    assert result.kind == "wheel"
    assert result.fallback_used is True
    assert result.name == WHEEL_NAME
