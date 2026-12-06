"""Backend used to check reuse of wheels built during metadata preparation."""

import json
import os
from glob import glob
from os.path import join as pjoin
from zipfile import ZipFile


def _log_call(name):
    with open(os.environ["TEST_REUSE_CALLS"], "a", encoding="utf-8") as f:
        f.write(name + "\n")


def _write_wheel(wheel_directory, build_kind, config_settings):
    dist_info = os.path.basename(glob("*.dist-info")[0])
    filename = dist_info[: -len(".dist-info")] + "-py2.py3-none-any.whl"
    with ZipFile(pjoin(wheel_directory, filename), "w") as zf:
        for pyfile in glob("*.py"):
            zf.write(pyfile)
        for metadata in glob(dist_info + "/*"):
            zf.write(metadata)
        zf.writestr(
            "build-kind.txt",
            json.dumps(
                {"kind": build_kind, "config_settings": config_settings},
                sort_keys=True,
            ),
        )
    return filename


def build_wheel(wheel_directory, config_settings, metadata_directory=None):
    _log_call("build_wheel")
    if os.environ.get("TEST_REUSE_FAIL"):
        raise RuntimeError("deliberate build failure")
    return _write_wheel(wheel_directory, "wheel", config_settings)


def build_editable(wheel_directory, config_settings, metadata_directory=None):
    _log_call("build_editable")
    return _write_wheel(wheel_directory, "editable", config_settings)


def build_sdist(sdist_directory, config_settings):
    raise AssertionError("not used")
