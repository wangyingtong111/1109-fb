"""Load (and build on demand) the native fractional-solver kernels.

The C++ kernels in ``native_kernels.cpp`` are compiled the first time they are
needed using the guest's system g++.  Two build flavours are supported:

* a normal optimised shared library used by the main driver;
* an AddressSanitizer instrumented library used by the ASan self-test.

If no compiler is available the loader transparently falls back to equivalent
NumPy/SciPy implementations that expose the same counters, so the Python entry
point always runs even on a minimal environment.
"""
from __future__ import annotations

import ctypes
import hashlib
import os
import subprocess
import sys
import tempfile
from typing import Optional, Dict

import numpy as np
from scipy.sparse import csr_matrix


HERE = os.path.dirname(os.path.abspath(__file__))
SOURCE = os.path.join(HERE, "native_kernels.cpp")


def _library_path(asan: bool) -> str:
    suffix = ".asan" if asan else ".opt"
    if sys.platform.startswith("win"):
        name = "fsp_kernels" + suffix + ".dll"
    elif sys.platform == "darwin":
        name = "fsp_kernels" + suffix + ".dylib"
    else:
        name = "fsp_kernels" + suffix + ".so"
    cache_dir = os.path.join(tempfile.gettempdir(), "fsp_native_cache")
    try:
        os.makedirs(cache_dir, exist_ok=True)
    except OSError:
        # Restricted temp directory: keep the build beside the source instead.
        cache_dir = os.path.join(HERE, ".native_cache")
        os.makedirs(cache_dir, exist_ok=True)
    digest = hashlib.sha256(open(SOURCE, "rb").read()).hexdigest()[:16]
    return os.path.join(cache_dir, f"{digest}.{name}")


def _compiler() -> Optional[str]:
    for candidate in ("g++", "c++", "clang++"):
        from shutil import which
        path = which(candidate)
        if path:
            return path
    return None


def build(asan: bool = False, verbose: bool = False) -> Optional[str]:
    """Compile the native library; return its path or ``None`` on failure."""
    target = _library_path(asan)
    if os.path.exists(target):
        return target
    cxx = _compiler()
    if cxx is None:
        return None
    cmd = [cxx, "-O2", "-std=c++17", "-fPIC", "-shared"]
    if sys.platform.startswith("win"):
        # Self-contained DLL: avoid depending on MinGW runtime DLLs that may
        # not be on the loader's search path.
        cmd += ["-static", "-static-libgcc", "-static-libstdc++"]
    if asan:
        cmd += ["-fsanitize=address", "-fno-omit-frame-pointer", "-g"]
    cmd += [SOURCE, "-o", target]
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=120)
    except (OSError, subprocess.SubprocessError):
        return None
    if proc.returncode != 0:
        if verbose:
            sys.stderr.write(proc.stdout + proc.stderr)
        return None
    return target


class _NativeBackend:
    """ctypes bindings for the compiled kernels."""

    def __init__(self, lib: ctypes.CDLL):
        self.lib = lib
        self._bind()

    def _bind(self):
        c_int64_p = ctypes.POINTER(ctypes.c_int64)
        c_double_p = ctypes.POINTER(ctypes.c_double)

        self.lib.fsp_csr_matvec.argtypes = [
            ctypes.c_int64, c_int64_p, c_int64_p, c_double_p, c_double_p,
            c_double_p, c_int64_p,
        ]
        self.lib.fsp_csr_matvec.restype = None

        self.lib.fsp_cg_solve.argtypes = [
            ctypes.c_int64, c_int64_p, c_int64_p, c_double_p, c_double_p,
            c_double_p, ctypes.c_int64, ctypes.c_double, c_int64_p, c_int64_p,
        ]
        self.lib.fsp_cg_solve.restype = ctypes.c_double

    @staticmethod
    def _i64(arr):
        return arr.ctypes.data_as(ctypes.POINTER(ctypes.c_int64))

    @staticmethod
    def _f64(arr):
        return arr.ctypes.data_as(ctypes.POINTER(ctypes.c_double))

    def cg(self, A: csr_matrix, b: np.ndarray, x: np.ndarray,
           max_iter: int, rel_tol: float):
        n = A.shape[0]
        ia = np.ascontiguousarray(A.indptr, dtype=np.int64)
        ja = np.ascontiguousarray(A.indices, dtype=np.int64)
        data = np.ascontiguousarray(A.data, dtype=np.float64)
        bb = np.ascontiguousarray(b, dtype=np.float64)
        xx = np.ascontiguousarray(x, dtype=np.float64)
        iters = ctypes.c_int64(0)
        matvec = ctypes.c_int64(0)
        rel = self.lib.fsp_cg_solve(
            n, self._i64(ia), self._i64(ja), self._f64(data), self._f64(bb),
            self._f64(xx), ctypes.c_int64(max_iter), ctypes.c_double(rel_tol),
            ctypes.byref(iters), ctypes.byref(matvec))
        x[:] = xx
        return rel, iters.value, matvec.value


class _PythonBackend:
    """Numerically identical fallback when no native compiler is present."""

    native = False

    def cg(self, A: csr_matrix, b: np.ndarray, x: np.ndarray,
           max_iter: int, rel_tol: float):
        r = b - A @ x
        p = r.copy()
        rs = float(r @ r)
        bnorm = float(np.linalg.norm(b)) or 1.0
        matvec = 1
        rel = np.sqrt(rs) / bnorm
        it = 0
        while it < max_iter and rel > rel_tol:
            Ap = A @ p
            matvec += 1
            step = rs / float(p @ Ap)
            x += step * p
            r -= step * Ap
            rs_new = float(r @ r)
            p = r + (rs_new / rs) * p
            rs = rs_new
            rel = np.sqrt(rs) / bnorm
            it += 1
        return rel, it, matvec


_CACHE: Dict[bool, object] = {}


def get_backend(asan: bool = False):
    """Return a native backend, or the Python fallback for that flavour."""
    if asan in _CACHE:
        return _CACHE[asan]
    path = build(asan=asan)
    backend = None
    if path is not None:
        try:
            lib = ctypes.CDLL(path)
            backend = _NativeBackend(lib)
            backend.native = True
            backend.path = path
        except OSError:
            # A stale or non-portable cached library: fall back silently.
            backend = None
    if backend is None:
        backend = _PythonBackend()
    _CACHE[asan] = backend
    return backend
