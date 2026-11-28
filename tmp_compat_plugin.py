"""Local test plugin: the sandbox denies access to directories created with the
restrictive 0o700 ACL that pytest's tmp factory uses. Build the factory on plain
directories and skip the session-end symlink cleanup scan."""

import os
from pathlib import Path


def pytest_configure(config):
    import _pytest.pathlib as pathlib_compat
    import _pytest.tmpdir as tmpdir_compat

    def make_numbered_dir(root, prefix, mode=0o700):
        max_existing = max(map(pathlib_compat.parse_num, pathlib_compat.find_suffixes(root, prefix)), default=-1)
        new_path = root.joinpath(f"{prefix}{max_existing + 1}")
        os.mkdir(new_path)
        return new_path

    pathlib_compat.make_numbered_dir = make_numbered_dir
    tmpdir_compat.make_numbered_dir = make_numbered_dir
    pathlib_compat.cleanup_dead_symlinks = lambda root: None
    tmpdir_compat.cleanup_dead_symlinks = lambda root: None

    def getbasetemp(self):
        if self._basetemp is not None:
            return self._basetemp
        if self._given_basetemp is not None:
            basetemp = self._given_basetemp
            os.makedirs(basetemp, exist_ok=True)
            basetemp = basetemp.resolve()
        else:
            temproot = Path(os.environ.get("PYTEST_DEBUG_TEMPROOT") or os.getcwd())
            rootdir = temproot / "pytest-local-tmp"
            os.makedirs(rootdir, exist_ok=True)
            basetemp = make_numbered_dir(root=rootdir, prefix="pytest-").resolve()
        self._basetemp = basetemp
        return basetemp

    def mktemp(self, basename, numbered=True):
        basename = self._ensure_relative_to_basetemp(basename)
        p = self.getbasetemp().joinpath(basename)
        os.makedirs(p, exist_ok=True)
        return p

    tmpdir_compat.TempPathFactory.getbasetemp = getbasetemp
    tmpdir_compat.TempPathFactory.mktemp = mktemp
