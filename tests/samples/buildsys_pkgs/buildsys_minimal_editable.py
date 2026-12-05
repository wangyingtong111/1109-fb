from glob import glob
from os.path import join as pjoin
from zipfile import ZipFile

from buildsys_minimal import build_sdist  # noqa: F401


def build_editable(wheel_directory, config_settings, metadata_directory=None):
    whl_file = "pkg3-0.5-py2.py3-none-any.whl"
    with ZipFile(pjoin(wheel_directory, whl_file), "w") as zf:
        for pyfile in glob("*.py"):
            zf.write(pyfile)
        for metadata in glob("*.dist-info/*"):
            zf.write(metadata)
    return whl_file
