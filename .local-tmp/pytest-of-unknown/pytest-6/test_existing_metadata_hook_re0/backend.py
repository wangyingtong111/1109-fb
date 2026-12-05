
from pathlib import Path


def prepare_metadata_for_build_wheel(metadata_directory, config_settings=None):
    dist_info = Path(metadata_directory) / "hook-only-2.0.dist-info"
    dist_info.mkdir(parents=True)
    (dist_info / "METADATA").write_text(
        "Name: hook-only\nVersion: 2.0\n", encoding="utf-8"
    )
    return dist_info.name


prepare_metadata_for_build_editable = prepare_metadata_for_build_wheel


def build_wheel(destination, config_settings=None, metadata_directory=None):
    raise AssertionError("metadata hook should be used directly")


build_editable = build_wheel
