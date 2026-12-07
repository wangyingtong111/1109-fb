"""Entry object exposed through a package submodule (``second`` copy)."""

import os


def _log(hook_name):
    log = os.path.join(os.environ["TEST_RECEIPT_LOGDIR"], "submodule.log")
    with open(log, "a", encoding="utf-8") as f:
        f.write(f"second:{hook_name}\n")


class _Api:
    def build_wheel(self, wheel_directory, config_settings, metadata_directory=None):
        _log("build_wheel")
        name = "pkg-1.0-py3-none-any.whl"
        with open(os.path.join(wheel_directory, name), "wb"):
            pass
        return name


api = _Api()
