"""A local build backend that records every real ``build_wheel`` invocation.

Each call appends one line to the file named by the
``MARKED_BUILDSYS_LOG`` environment variable and writes a wheel carrying a
marker file so the artifact produced by this backend is unmistakable.
"""

import os
import os.path
from zipfile import ZipFile


MARKER = "MARKED-BY-MARKED-BUILDSYS"
WHEEL_NAME = "marked-1.0-py3-none-any.whl"


def _record_call():
    log_path = os.environ.get("MARKED_BUILDSYS_LOG")
    if not log_path:
        return
    with open(log_path, "a", encoding="utf-8") as f:
        f.write("build_wheel\n")


def build_wheel(wheel_directory, config_settings, metadata_directory=None):
    _record_call()
    wheel_path = os.path.join(wheel_directory, WHEEL_NAME)
    with ZipFile(wheel_path, "w") as zf:
        zf.writestr("marked-1.0.dist-info/MARKER", MARKER)
    return WHEEL_NAME


def get_requires_for_build_wheel(config_settings):
    return []
