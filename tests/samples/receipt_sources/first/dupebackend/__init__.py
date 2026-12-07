"""Same-named build backend used to test backend source receipts.

The ``first`` and ``second`` candidate directories both ship a package with
this name; only the import order decides which copy a hook subprocess loads.
"""

import os

SOURCE_TAG = "first"


def _log(hook_name):
    log = os.path.join(os.environ["TEST_RECEIPT_LOGDIR"], "calls.log")
    with open(log, "a", encoding="utf-8") as f:
        f.write(f"first:{hook_name}:{os.path.abspath(os.getcwd())}\n")


def get_requires_for_build_wheel(config_settings):
    _log("get_requires_for_build_wheel")
    return ["wheelwright"]


def build_editable(wheel_directory, config_settings, metadata_directory=None):
    _log("build_editable")
    return _write_wheel(wheel_directory)


def build_wheel(wheel_directory, config_settings, metadata_directory=None):
    _log("build_wheel")
    return _write_wheel(wheel_directory)


def _write_wheel(wheel_directory):
    name = "pkg-1.0-py3-none-any.whl"
    with open(os.path.join(wheel_directory, name), "wb"):
        pass
    return name
