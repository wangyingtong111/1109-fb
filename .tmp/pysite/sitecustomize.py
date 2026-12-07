"""Local-only sandbox workaround: force permissive mkdir modes.

Under the Codex Windows exec sandbox, directories created with mode 0o700
end up inaccessible to the same process.  tempfile.mkdtemp uses 0o700, so map
it to 0o777 for local test runs.  This file is not part of the repository.
"""

import os

_real_mkdir = os.mkdir


def _mkdir_permissive(path, mode=0o777, *, dir_fd=None):
    if dir_fd is None:
        return _real_mkdir(path, 0o777)
    return _real_mkdir(path, 0o777, dir_fd=dir_fd)


os.mkdir = _mkdir_permissive
