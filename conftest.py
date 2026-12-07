"""Local-only test bootstrap.

Some sandboxed runs create ``tempfile.mkdtemp`` directories that reject new
file creation, which stops SQLite from opening its database. When the
``DC_SANDBOX_TMP`` environment variable is set, redirect temporary directories
to pre-created, writable folders under that path. This shim is inert in normal
environments where the variable is absent.
"""

import os
import tempfile

_SANDBOX_TMP = os.environ.get('DC_SANDBOX_TMP')

if _SANDBOX_TMP:
    os.makedirs(_SANDBOX_TMP, exist_ok=True)
    tempfile.tempdir = _SANDBOX_TMP
    import uuid

    def _stable_mkdtemp(prefix=None, dir=None, **kwargs):
        del dir, kwargs
        name = (prefix or 'tmp') + uuid.uuid4().hex
        path = os.path.join(_SANDBOX_TMP, name)
        os.makedirs(path, exist_ok=True)
        return path

    tempfile.mkdtemp = _stable_mkdtemp
