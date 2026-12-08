"""ctypes bridge to the ASan-instrumented native kernel library.

The bridge is a thin, fully type-annotated wrapper.  Every array is passed as a
contiguous ``double``/``int`` buffer so that an out-of-range index or short
buffer in the C layer is caught by the AddressSanitizer build rather than by
undefined behaviour.
"""

from pathlib import Path

import ctypes
import numpy as np


class NativeUnavailable(RuntimeError):
    """Raised when the compiled shared library cannot be loaded."""


_ERROR_TEXT = {
    1: "dimension error inside native kernel",
    2: "null pointer inside native kernel",
    3: "Jacobi eigendecomposition did not converge",
}


def _check(status: int) -> None:
    if status != 0:
        raise RuntimeError(f"native kernel failed: {_ERROR_TEXT.get(status, status)}")


class NativeBridge:
    """Loaded native library with checked wrappers."""

    DLL_NAME = "schwarz_native.dll"

    def __init__(self, dll_path: Path = None):
        if dll_path is None:
            dll_path = Path(__file__).resolve().parents[1] / "build" / self.DLL_NAME
        self.dll_path = Path(dll_path)
        try:
            self.lib = ctypes.CDLL(str(self.dll_path))
        except OSError as exc:
            raise NativeUnavailable(f"cannot load {self.dll_path}: {exc}") from exc
        self._configure()

    def _configure(self) -> None:
        double_p = ctypes.POINTER(ctypes.c_double)
        int_p = ctypes.POINTER(ctypes.c_int)
        self.lib.ss_pinv_solve.argtypes = [
            double_p, double_p, ctypes.c_int, ctypes.c_double,
            double_p, double_p, double_p, int_p,
        ]
        self.lib.ss_pinv_solve.restype = ctypes.c_int
        self.lib.ss_residual_norm.argtypes = [double_p, double_p, double_p,
                                              ctypes.c_int, double_p]
        self.lib.ss_residual_norm.restype = ctypes.c_int
        self.lib.ss_scatter_add.argtypes = [
            double_p, double_p, int_p, ctypes.c_int, ctypes.c_int,
        ]
        self.lib.ss_scatter_add.restype = ctypes.c_int
        self.lib.ss_remove_mean.argtypes = [double_p, ctypes.c_int, double_p]
        self.lib.ss_remove_mean.restype = ctypes.c_int
        self.lib.ss_boundary_flux.argtypes = [
            ctypes.c_double, ctypes.c_double, ctypes.c_double, double_p,
        ]
        self.lib.ss_boundary_flux.restype = ctypes.c_int
        self.lib.ss_version.argtypes = []
        self.lib.ss_version.restype = ctypes.c_char_p

    @staticmethod
    def _doubles(array):
        return np.ascontiguousarray(array, dtype=np.float64)

    @staticmethod
    def _ints(array):
        return np.ascontiguousarray(array, dtype=np.int32)

    def version(self) -> str:
        return self.lib.ss_version().decode("utf-8")

    def pinv_solve(self, matrix, rhs, rank_tol: float):
        """Native pseudoinverse solve returning (correction, eigenvalues,
        null-space amplitude, rank)."""
        a = self._doubles(matrix)
        b = self._doubles(rhs)
        n = a.shape[0]
        correction = np.zeros(n, dtype=np.float64)
        eigenvalues = np.zeros(n, dtype=np.float64)
        null_amplitude = ctypes.c_double(0.0)
        rank = ctypes.c_int(0)
        status = self.lib.ss_pinv_solve(
            a.ctypes.data_as(ctypes.POINTER(ctypes.c_double)),
            b.ctypes.data_as(ctypes.POINTER(ctypes.c_double)),
            n, ctypes.c_double(rank_tol),
            correction.ctypes.data_as(ctypes.POINTER(ctypes.c_double)),
            eigenvalues.ctypes.data_as(ctypes.POINTER(ctypes.c_double)),
            ctypes.byref(null_amplitude), ctypes.byref(rank),
        )
        _check(status)
        return correction, eigenvalues, float(null_amplitude.value), int(rank.value)

    def residual_norm(self, matrix, b, x) -> float:
        a = self._doubles(matrix)
        bv = self._doubles(b)
        xv = self._doubles(x)
        out = ctypes.c_double(0.0)
        status = self.lib.ss_residual_norm(
            a.ctypes.data_as(ctypes.POINTER(ctypes.c_double)),
            bv.ctypes.data_as(ctypes.POINTER(ctypes.c_double)),
            xv.ctypes.data_as(ctypes.POINTER(ctypes.c_double)),
            a.shape[0], ctypes.byref(out),
        )
        _check(status)
        return float(out.value)

    def scatter_add(self, global_vector, local_correction, indices):
        target = self._doubles(global_vector)
        local = self._doubles(local_correction)
        idx = self._ints(indices)
        status = self.lib.ss_scatter_add(
            target.ctypes.data_as(ctypes.POINTER(ctypes.c_double)),
            local.ctypes.data_as(ctypes.POINTER(ctypes.c_double)),
            idx.ctypes.data_as(ctypes.POINTER(ctypes.c_int)),
            idx.size, target.size,
        )
        _check(status)
        return target

    def remove_mean(self, vector):
        values = self._doubles(vector)
        output = np.zeros_like(values)
        status = self.lib.ss_remove_mean(
            values.ctypes.data_as(ctypes.POINTER(ctypes.c_double)),
            values.size,
            output.ctypes.data_as(ctypes.POINTER(ctypes.c_double)),
        )
        _check(status)
        return output

    def boundary_flux(self, conductivity, u_boundary, u_interior) -> float:
        out = ctypes.c_double(0.0)
        status = self.lib.ss_boundary_flux(
            ctypes.c_double(conductivity), ctypes.c_double(u_boundary),
            ctypes.c_double(u_interior), ctypes.byref(out),
        )
        _check(status)
        return float(out.value)
