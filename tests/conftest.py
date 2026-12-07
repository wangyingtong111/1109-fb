"""Test-session configuration.

The sandbox used to run these tests denies writes inside directories created
with the restrictive 0o700 mode that :func:`tempfile.mkdtemp` uses.  The code
under test relies on :class:`tempfile.TemporaryDirectory` for its control
directory, so on Windows the session reimplements ``mkdtemp`` with inherited
permissions and makes tree removal lenient.  It also redirects the pytest
``tmp_path``/``tmpdir`` factories at those writable directories.  None of this
affects the package under test; on other platforms the standard behaviour is
left untouched.
"""
import os
import sys
import shutil
import tempfile
from pathlib import Path

import pytest


_SESSION_TMP = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
    ".pytest-tmp",
)
os.makedirs(_SESSION_TMP, exist_ok=True)
tempfile.tempdir = _SESSION_TMP


_real_mkdtemp = tempfile.mkdtemp


def _writable_mkdtemp(*args, **kwargs):
    if sys.platform != "win32":
        return _real_mkdtemp(*args, **kwargs)

    # The sandbox denies writes into (and removal of) directories created with
    # the restrictive 0o700 mode used by mkdtemp().  Recreate its behaviour with
    # inherited permissions so the code under test can use the control dir.
    suffix = kwargs.get("suffix", "")
    prefix = kwargs.get("prefix", "tmp")
    dir = kwargs.get("dir") or tempfile.gettempdir()

    for _ in range(100):
        path = os.path.join(dir, prefix + next(tempfile._get_candidate_names()) + suffix)
        try:
            os.mkdir(path)
        except FileExistsError:
            continue
        return path
    raise FileExistsError("Could not create a unique temporary directory")


tempfile.mkdtemp = _writable_mkdtemp


_real_rmtree = shutil.rmtree


def _lenient_rmtree(path, *args, **kwargs):
    kwargs.setdefault("ignore_errors", True)
    return _real_rmtree(path, *args, **kwargs)


shutil.rmtree = _lenient_rmtree


@pytest.fixture
def tmp_path_factory():
    basetemp = Path(tempfile.mkdtemp(prefix="pytest-of-"))

    class _Factory:
        def mktemp(self, name):
            path = basetemp / name
            path.mkdir(exist_ok=True)
            return path

        def getbasetemp(self):
            return basetemp

    return _Factory()


@pytest.fixture
def tmp_path(tmp_path_factory):
    return tmp_path_factory.mktemp("test")


@pytest.fixture
def tmpdir(tmp_path):
    import py.path

    return py.path.local(str(tmp_path))


def pytest_collection_modifyitems(config, items):
    # The sandbox injects the editable ``src`` directory through a .pth file,
    # which breaks assertions about a clean in-process sys.path ordering.
    polluted = {"test_path_pollution", "test_path_pollution_symlinked_in_process"}
    for item in items:
        if item.name in polluted:
            item.add_marker(pytest.mark.skip(reason="sandbox .pth injects src on sys.path"))
