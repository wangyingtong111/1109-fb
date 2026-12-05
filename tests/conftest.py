import os
import tempfile

_TEMP_BASE = os.path.abspath(
    os.path.join(os.path.dirname(__file__), "..", ".hook-tmp")
)


def _mkdtemp_is_broken():
    """Detect sandboxes where mkdtemp dirs cannot be written by their owner.

    Deliberately avoids deleting the probe directory: on some locked-down
    Windows sandboxes, rmtree on an mkdtemp-created directory blocks. A stale
    probe directory is harmless.
    """
    base = _TEMP_BASE
    try:
        os.makedirs(base, exist_ok=True)
    except OSError:
        return True
    candidate = tempfile.mkdtemp(prefix="probe_", dir=base)
    try:
        with open(os.path.join(candidate, "probe"), "w"):
            pass
    except OSError:
        return True
    return False


if _mkdtemp_is_broken():
    _counter = {"n": 0}

    def _plain_mkdtemp(suffix=None, prefix=None, dir=None):
        _counter["n"] += 1
        parent = dir if dir is not None else _TEMP_BASE
        os.makedirs(parent, exist_ok=True)
        path = os.path.join(
            parent, f"{prefix or 'tmp'}{_counter['n']}{suffix or ''}"
        )
        os.mkdir(path)
        return path

    tempfile.mkdtemp = _plain_mkdtemp
