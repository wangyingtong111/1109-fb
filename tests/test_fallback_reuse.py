import json
import os
import subprocess
import zipfile
from os.path import abspath, dirname
from os.path import join as pjoin

import pytest
from testpath import modified_env
from testpath.tempdir import TemporaryDirectory

from pyproject_hooks import BuildBackendHookCaller

SAMPLES_DIR = pjoin(dirname(abspath(__file__)), "samples")
BUILDSYS_PKGS = pjoin(SAMPLES_DIR, "buildsys_pkgs")


CONFIG = {"answer": 42, "items": ["a", "b"]}


def get_reuse_hooks(pkg="pkg2"):
    return BuildBackendHookCaller(pjoin(SAMPLES_DIR, pkg), "buildsys_reuse")


def read_calls(path):
    if not os.path.exists(path):
        return []
    with open(path, encoding="utf-8") as f:
        return f.read().splitlines()


def read_build_kind(path):
    with zipfile.ZipFile(path) as zf:
        return json.loads(zf.read("build-kind.txt"))["kind"]


def test_reuse_is_scoped_to_build_kind_and_config():
    hooks = get_reuse_hooks()
    with TemporaryDirectory() as calls_dir:
        calls_path = pjoin(calls_dir, "calls.txt")
        with modified_env(
            {"PYTHONPATH": BUILDSYS_PKGS, "TEST_REUSE_CALLS": calls_path}
        ):
            with TemporaryDirectory() as metadata_dir:
                dist_info = hooks.prepare_metadata_for_build_wheel(
                    metadata_dir, CONFIG
                )
                metadata_directory = pjoin(metadata_dir, dist_info)
                assert read_calls(calls_path) == ["build_wheel"]

                with TemporaryDirectory() as editable_dir:
                    editable = hooks.build_editable(
                        editable_dir, CONFIG, metadata_directory=metadata_directory
                    )
                    kind = read_build_kind(pjoin(editable_dir, editable))
                    assert kind == "editable"
                assert read_calls(calls_path) == ["build_wheel", "build_editable"]

                with TemporaryDirectory() as wheel_dir:
                    wheel = hooks.build_wheel(
                        wheel_dir,
                        {"items": ["a", "b"], "answer": 42},
                        metadata_directory=metadata_directory,
                    )
                    assert read_build_kind(pjoin(wheel_dir, wheel)) == "wheel"
                assert read_calls(calls_path) == ["build_wheel", "build_editable"]

                with TemporaryDirectory() as changed_dir:
                    changed = hooks.build_wheel(
                        changed_dir,
                        {"answer": 42, "items": ["b", "a"]},
                        metadata_directory=metadata_directory,
                    )
                    kind = read_build_kind(pjoin(changed_dir, changed))
                    assert kind == "wheel"
                assert read_calls(calls_path) == [
                    "build_wheel",
                    "build_editable",
                    "build_wheel",
                ]


def test_replaced_wheel_is_not_reused():
    hooks = get_reuse_hooks()
    with TemporaryDirectory() as calls_dir:
        calls_path = pjoin(calls_dir, "calls.txt")
        with modified_env(
            {"PYTHONPATH": BUILDSYS_PKGS, "TEST_REUSE_CALLS": calls_path}
        ):
            with TemporaryDirectory() as metadata_dir:
                dist_info = hooks.prepare_metadata_for_build_wheel(
                    metadata_dir, CONFIG
                )
                metadata_directory = pjoin(metadata_dir, dist_info)
                prepared_wheel = pjoin(
                    metadata_dir, "pkg2-0.5-py2.py3-none-any.whl"
                )
                with open(prepared_wheel, "wb") as f:
                    f.write(b"replaced wheel")

                with TemporaryDirectory() as wheel_dir:
                    wheel = hooks.build_wheel(
                        wheel_dir, CONFIG, metadata_directory=metadata_directory
                    )
                    assert read_build_kind(pjoin(wheel_dir, wheel)) == "wheel"
                assert read_calls(calls_path) == ["build_wheel", "build_wheel"]


def test_failed_preparation_is_not_reused():
    hooks = get_reuse_hooks()
    with TemporaryDirectory() as calls_dir:
        calls_path = pjoin(calls_dir, "calls.txt")
        with modified_env(
            {"PYTHONPATH": BUILDSYS_PKGS, "TEST_REUSE_CALLS": calls_path}
        ):
            with TemporaryDirectory() as metadata_dir:
                dist_info = hooks.prepare_metadata_for_build_wheel(
                    metadata_dir, CONFIG
                )
                metadata_directory = pjoin(metadata_dir, dist_info)

                with modified_env({"TEST_REUSE_FAIL": "1"}):
                    with pytest.raises(subprocess.CalledProcessError):
                        hooks.prepare_metadata_for_build_wheel(
                            metadata_dir, CONFIG
                        )
                assert read_calls(calls_path) == ["build_wheel", "build_wheel"]

                with TemporaryDirectory() as wheel_dir:
                    wheel = hooks.build_wheel(
                        wheel_dir, CONFIG, metadata_directory=metadata_directory
                    )
                    assert read_build_kind(pjoin(wheel_dir, wheel)) == "wheel"
                assert read_calls(calls_path) == [
                    "build_wheel",
                    "build_wheel",
                    "build_wheel",
                ]


def test_editable_preparation_fallback_reuses_editable_wheel():
    hooks = get_reuse_hooks("pkg3")
    with TemporaryDirectory() as calls_dir:
        calls_path = pjoin(calls_dir, "calls.txt")
        with modified_env(
            {"PYTHONPATH": BUILDSYS_PKGS, "TEST_REUSE_CALLS": calls_path}
        ):
            with TemporaryDirectory() as metadata_dir:
                dist_info = hooks.prepare_metadata_for_build_editable(
                    metadata_dir, CONFIG
                )
                metadata_directory = pjoin(metadata_dir, dist_info)
                with TemporaryDirectory() as editable_dir:
                    editable = hooks.build_editable(
                        editable_dir, CONFIG, metadata_directory=metadata_directory
                    )
                    kind = read_build_kind(pjoin(editable_dir, editable))
                    assert kind == "editable"
                assert read_calls(calls_path) == ["build_editable"]
