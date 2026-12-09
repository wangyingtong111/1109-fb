"""Solve quasi-periodic unit-cell problems with algebraic multigrid.

The main entry point is :func:`solve_quasiperiodic`.  It builds an operator
on one unit cell, solves it with a sparse multigrid hierarchy, and returns
the local field together with its true residual, seam flux, and terminal
status::

    >>> import numpy as np
    >>> from pyamg import solve_quasiperiodic
    >>> n, angle = 32, 0.7
    >>> index = np.arange(n)
    >>> exact = np.exp(1j * angle * index / n)
    >>> from pyamg.gallery import poisson
    >>> A = poisson((n,), dtype=complex, periodic=True, phase=angle,
    ...             mass=1e-5)
    >>> result = solve_quasiperiodic((n,), A @ exact, phase=angle,
    ...                              mass=1e-5, dtype=complex, tol=1e-11)
    >>> bool(np.linalg.norm(result.x - exact) / np.linalg.norm(exact) < 1e-9)
    True

"""

from dataclasses import dataclass, field
from enum import IntEnum

import numpy as np
from scipy import sparse
from scipy.sparse.linalg import spsolve

from .aggregation.aggregation import smoothed_aggregation_solver
from .gallery.quasiperiodic import (
    connection_factors,
    normalize_phases,
    seam_flux,
    shift_origin,
)
from .gallery.laplacian import poisson

__all__ = [
    'QuasiPeriodicConvergenceError',
    'QuasiPeriodicInfo',
    'QuasiPeriodicReferenceError',
    'QuasiPeriodicResult',
    'QuasiPeriodicSolver',
    'QuasiPeriodicSourceError',
    'QuasiPeriodicStatus',
    'quasi_periodic_solve',
    'quasi_periodic_solver',
    'quasiperiodic_solve',
    'quasiperiodic_solver',
    'solve_quasi_periodic',
    'solve_quasiperiodic',
]


class QuasiPeriodicStatus(IntEnum):
    """Terminal status of a quasi-periodic solve."""

    CONVERGED = 0
    NOT_CONVERGED = 1
    NO_REFERENCE = 2
    REFERENCE_NOT_FOUND = 2
    INVALID_SOURCE = 3


QuasiPeriodicInfo = QuasiPeriodicStatus


class QuasiPeriodicError(Exception):
    """Base class for quasi-periodic solver failures."""


class QuasiPeriodicReferenceError(QuasiPeriodicError):
    """Raised when a singular problem needs a reference that was not given."""


class QuasiPeriodicConvergenceError(QuasiPeriodicError):
    """Raised when the true residual did not reach the requested tolerance."""


class QuasiPeriodicSourceError(QuasiPeriodicError):
    """Raised for a nonfinite or incompatible right-hand side."""


_STATUS_MESSAGES = {
    QuasiPeriodicStatus.CONVERGED: 'converged',
    QuasiPeriodicStatus.NOT_CONVERGED: 'not converged',
    QuasiPeriodicStatus.NO_REFERENCE: 'reference required but not located',
    QuasiPeriodicStatus.INVALID_SOURCE: 'invalid or incompatible source',
}


def _is_scalar_zero(value):
    if value is None:
        return True
    array = np.asarray(value)
    return bool(np.all(array == 0))


def _upcast(*values):
    dtypes = []
    for value in values:
        if isinstance(value, np.dtype):
            dtypes.append(value)
        elif hasattr(value, 'dtype') and not isinstance(value, np.ndarray):
            dtypes.append(np.dtype(value.dtype))
        else:
            dtypes.append(np.asarray(value).dtype)
    dtype = np.dtype(np.result_type(*dtypes))
    if dtype.kind in 'iub':
        dtype = np.float64
    elif dtype.kind == 'f' and dtype.itemsize < 8:
        dtype = np.float64
    elif dtype.kind == 'c' and dtype.itemsize < 16:
        dtype = np.complex128
    return dtype


def _true_residual(A, b, x, dtype):
    b_acc = np.asarray(b, dtype=dtype).reshape(-1)
    x_acc = np.asarray(x, dtype=dtype).reshape(-1)
    if A.dtype.kind != 'c' and np.iscomplexobj(x_acc):
        Ax = A @ x_acc.real + 1j * (A @ x_acc.imag)
    else:
        Ax = A.astype(dtype, copy=False) @ x_acc
    residual = b_acc - Ax
    norm_b = float(np.linalg.norm(b_acc))
    norm_r = float(np.linalg.norm(residual))
    if norm_b == 0.0:
        relative = 0.0 if norm_r == 0.0 else np.inf
    else:
        relative = norm_r / norm_b
    return residual, norm_r, relative


def _hierarchy_bytes(solver):
    seen = set()
    total = 0
    for level in solver.levels:
        for name in ('A', 'P', 'R'):
            matrix = getattr(level, name, None)
            if matrix is None:
                continue
            for array in (matrix.data, matrix.indices, matrix.indptr):
                address = array.__array_interface__['data'][0]
                if address not in seen:
                    seen.add(address)
                    total += array.nbytes
    return total


@dataclass
class QuasiPeriodicResult:
    """Field, true residual, seam flux, and status of a unit-cell solve.

    Attributes
    ----------
    x : ndarray
        Local unit-cell field.  It satisfies the quasi-periodic seam
        relation and the original discrete operator.
    field, u : ndarray
        Aliases for ``x``.
    status : QuasiPeriodicStatus
        Terminal state of the solve.
    info : int
        Integer version of ``status`` (zero means converged).
    residual : ndarray
        True residual computed with the original operator in at least
        double precision.
    residual_norm, relative_residual : float
        Euclidean and relative norms of ``residual``.
    seam_flux : tuple of ndarray
        Flux across each quasi-periodic seam, one entry per axis.
    seam_jump : tuple of ndarray
        Field jump ``u_high - gamma * u_low`` on each seam.
    phase, connection, periodic : tuple
        Normalized phase angles, connection factors, and per-axis seam
        flags used by the solve.
    reference : int, str, or None
        Gauge reference used for a singular problem.
    iterations : int
        Number of multigrid or Krylov iterations reported by the solver.

    """

    x: np.ndarray
    status: QuasiPeriodicStatus
    residual: np.ndarray
    residual_norm: float
    relative_residual: float
    seam_flux: tuple
    seam_jump: tuple
    phase: tuple
    connection: tuple
    periodic: tuple
    grid: tuple | None
    reference: object
    reference_value: object
    iterations: int
    maxiter: int
    tol: float
    method: str
    hierarchy: object = field(default=None, repr=False, compare=False)

    @property
    def field(self):
        """Return the local unit-cell field."""
        return self.x

    @property
    def u(self):
        """Return the local unit-cell field."""
        return self.x

    @property
    def info(self):
        """Return the integer status code."""
        return int(self.status)

    @property
    def converged(self):
        """Whether the true residual reached the requested tolerance."""
        return self.status == QuasiPeriodicStatus.CONVERGED

    @property
    def success(self):
        """Alias for :attr:`converged`."""
        return self.converged

    @property
    def message(self):
        """Human-readable status message."""
        return _STATUS_MESSAGES.get(self.status, 'unknown status')

    @property
    def flux(self):
        """Alias for :attr:`seam_flux`."""
        return self.seam_flux

    @property
    def cross_seam_flux(self):
        """Alias for :attr:`seam_flux`."""
        return self.seam_flux

    @property
    def hierarchy_bytes(self):
        """Bytes held by the sparse multigrid hierarchy, if available."""
        return _hierarchy_bytes(self.hierarchy) if self.hierarchy is not None else 0

    def __iter__(self):
        yield self.x
        yield self.residual_norm
        yield self.seam_flux

    def as_tuple(self):
        """Return ``(field, residual_norm, seam_flux)``."""
        return self.x, self.residual_norm, self.seam_flux

    def neighbor(self, axis=0, direction=1):
        """Return the same local values in an adjacent cell.

        ``direction=1`` reads the next cell and ``direction=-1`` reads the
        preceding cell.  The reverse direction uses the inverse connection
        factor, so reading a cell and then reading back returns the same
        values.

        """
        factor = self.connection[int(axis)] ** int(direction)
        return factor * self.x

    def global_field(self, cells=(-1, 0, 1), axis=0):
        """Return the local field as seen in neighboring cells."""
        cells = np.asarray(cells, dtype=np.int64).reshape(-1)
        factor = self.connection[int(axis)] ** cells
        if self.grid is None:
            if self.x.ndim == 1 and int(axis) == 0:
                return factor[:, None] * self.x[None, :]
            raise ValueError('grid metadata is required for a multidim field')
        values = self.x.reshape(self.grid)
        shape = (cells.size,) + (1,) * values.ndim
        return factor.reshape(shape) * values[np.newaxis]

    def shifted_origin(self, shift=1, axis=0):
        """Return the same physical field in a cell with a shifted origin."""
        if self.grid is None:
            raise ValueError('grid metadata is required to shift the origin')
        return shift_origin(self.x, self.grid, connection=self.connection,
                            shift=shift, axis=axis)


def _constant_nullspace(A, tol=1e-13):
    size = A.shape[0]
    ones = np.ones(size, dtype=A.dtype)
    scale = max(float(np.max(np.abs(A).sum(axis=1))), 1.0)
    left = float(np.linalg.norm(A @ ones)) <= tol * scale
    right = float(np.linalg.norm(A.conjugate().T @ ones)) <= tol * scale
    return left and right


def _normalize_reference(reference):
    if reference is None:
        return None, 0.0
    if isinstance(reference, str):
        if reference in ('mean', 'zero-mean', 'zero_mean'):
            return 'mean', 0.0
        raise ValueError(f'Unknown reference {reference!r}')
    if isinstance(reference, tuple) and len(reference) == 2:
        return reference[0], reference[1]
    if np.ndim(reference) == 0:
        return int(reference), 0.0
    weights = np.asarray(reference, dtype=np.float64).reshape(-1)
    if weights.size == 0 or not np.any(weights):
        raise ValueError('reference weights must contain a nonzero entry')
    return weights, 0.0


def _pin_system(A, b, reference, reference_value):
    size = A.shape[0]
    dtype = _upcast(A.dtype, b)
    matrix = A.astype(dtype).tolil(copy=True)
    rhs = np.asarray(b, dtype=dtype).copy().reshape(-1)
    if isinstance(reference, str):
        matrix[0, :] = 1.0 / size
        rhs[0] = reference_value
        return matrix.tocsr(), rhs
    if np.ndim(reference) == 0:
        node = int(reference) % size
        matrix[node, :] = 0
        matrix[node, node] = 1
        rhs[node] = reference_value
        return matrix.tocsr(), rhs
    weights = np.asarray(reference, dtype=np.float64).reshape(-1)
    if weights.size != size:
        raise ValueError('reference weights must have one entry per node')
    weights = weights / np.sum(weights)
    matrix[0, :] = weights
    rhs[0] = reference_value
    return matrix.tocsr(), rhs


def _compatible_source(b, dtype):
    values = np.asarray(b, dtype=dtype).reshape(-1)
    norm_b = float(np.linalg.norm(values))
    if norm_b == 0.0:
        return True
    null_component = abs(np.sum(values)) / (np.sqrt(values.size) * norm_b)
    return null_component <= 1e-8


class QuasiPeriodicSolver:
    """Algebraic multigrid solver for a single quasi-periodic unit cell.

    Parameters
    ----------
    A : sparse matrix
        Unit-cell operator, usually built by :func:`pyamg.gallery.poisson`
        with a phase or by
        :func:`pyamg.gallery.quasiperiodic_laplacian`.
    grid : tuple of int, optional
        Unit-cell dimensions.  Required for seam flux and origin shifts
        when the matrix alone does not carry that information.
    phase : None, scalar, sequence, or mapping, optional
        Seam phase angle(s) in radians.
    connection : None, scalar, sequence, or mapping, optional
        Direct seam connection factor(s).
    mass : optional
        Diagonal compensation used when building the operator.  It is used
        only to decide whether the constant mode is an exact null space.
    reference : int, ``'mean'``, or None, optional
        Gauge reference for a singular zero-phase periodic operator.  If
        omitted, a singular problem reports
        :attr:`QuasiPeriodicStatus.NO_REFERENCE` instead of returning an
        arbitrary constant offset.
    periodic : bool, sequence, or mapping, optional
        Axes that carry a seam.  The default is every axis.
    symmetry : {'hermitian', 'nonsymmetric'} or None, optional
        Symmetry passed to smoothed aggregation.  The default is detected
        from the matrix.
    max_coarse : int, optional
        Maximum coarse-grid size.
    direct_threshold : int, optional
        Largest gauge-fixed system solved with sparse direct factorization.
        For larger gauge-fixed systems a sparse AMG/GMRES hierarchy is used.

    """

    def __init__(self, A, grid=None, phase=None, connection=None, mass=None,
                 reference=None, periodic=None, symmetry=None, max_coarse=10,
                 direct_threshold=4096, **sa_kwargs):
        matrix = sparse.csr_array(A)
        if matrix.ndim != 2 or matrix.shape[0] != matrix.shape[1]:
            raise ValueError('A must be a square sparse matrix')
        self.A = matrix
        self.grid = tuple(int(size) for size in grid) if grid is not None else None
        if self.grid is not None and int(np.prod(self.grid)) != matrix.shape[0]:
            raise ValueError('grid does not match the matrix size')
        if phase is not None and connection is not None:
            raise ValueError('Specify phase or connection, not both')
        ndim = len(self.grid) if self.grid is not None else 1
        self.phase = normalize_phases(phase, ndim)
        self.connection = connection_factors(phase, ndim, connection=connection)
        if periodic is None:
            self.periodic = (True,) * ndim
        elif isinstance(periodic, dict):
            self.periodic = tuple(
                bool(periodic.get(axis, periodic.get(name, False)))
                for axis, name in enumerate(('x', 'y', 'z')[:ndim])
            )
        elif np.ndim(periodic) == 0:
            self.periodic = (bool(periodic),) * ndim
        else:
            values = np.asarray(periodic, dtype=bool).reshape(-1)
            if values.size != ndim:
                raise ValueError('periodic must have one entry per axis')
            self.periodic = tuple(bool(item) for item in values)
        self.reference, self.reference_value = _normalize_reference(reference)
        self.mass = mass
        self.direct_threshold = int(direct_threshold)
        factor_distance = min(abs(factor - 1) for factor in self.connection)
        mass_array = np.asarray(mass).reshape(-1) if mass is not None else np.array([])
        mass_size = abs(mass_array[0]) if mass_array.size else 0.0
        self.ill_conditioned = (
            factor_distance <= 1e-4
            and mass_size <= 1e-6
        )
        self.singular = (
            _is_scalar_zero(mass)
            and all(abs(factor - 1) <= 8 * np.finfo(float).eps
                    for factor in self.connection)
            and _constant_nullspace(matrix)
        )
        if symmetry is None:
            difference = matrix - matrix.conjugate().T
            scale = max(float(np.max(np.abs(matrix).sum(axis=1))), 1.0)
            symmetry = 'hermitian' if difference.nnz == 0 else (
                'hermitian'
                if float(np.max(np.abs(difference.data), initial=0.0)) <= 1e-12 * scale
                else 'nonsymmetric'
            )
        self.symmetry = symmetry
        self.accel = 'cg' if symmetry == 'hermitian' else 'gmres'
        self.max_coarse = int(max_coarse)
        self.sa_kwargs = dict(sa_kwargs)
        self.ml = smoothed_aggregation_solver(
            matrix, symmetry=symmetry, max_coarse=max_coarse, **self.sa_kwargs
        )

    @property
    def hierarchy_bytes(self):
        """Bytes held by the sparse multigrid hierarchy."""
        return _hierarchy_bytes(self.ml)

    @property
    def levels(self):
        """Multigrid levels of the unit-cell hierarchy."""
        return self.ml.levels

    def _result(self, x, b, status, iterations, maxiter, tol, method,
                reference=None, reference_value=None):
        dtype = (np.complex128 if np.iscomplexobj(self.A) or np.iscomplexobj(x)
                 else np.float64)
        residual, residual_norm, relative = _true_residual(self.A, b, x, dtype)
        actual_converged = (
            relative <= tol
            or (relative == 0.0 and residual_norm == 0.0)
        )
        if status == QuasiPeriodicStatus.CONVERGED and not actual_converged:
            status = QuasiPeriodicStatus.NOT_CONVERGED
        if self.grid is None:
            flux = tuple()
            jump = tuple()
        else:
            flux_obj = seam_flux(x, self.grid, connection=self.connection,
                                 axis=None, periodic=self.periodic)
            flux = flux_obj.values
            jump = flux_obj.jumps
        return QuasiPeriodicResult(
            x=np.asarray(x),
            status=status,
            residual=residual,
            residual_norm=residual_norm,
            relative_residual=relative,
            seam_flux=flux,
            seam_jump=jump,
            phase=self.phase,
            connection=self.connection,
            periodic=self.periodic,
            grid=self.grid,
            reference=reference,
            reference_value=reference_value,
            iterations=int(iterations),
            maxiter=int(maxiter),
            tol=float(tol),
            method=method,
            hierarchy=self.ml,
        )

    def solve(self, b, x0=None, tol=1e-10, maxiter=100,
              reference=Ellipsis, reference_value=0.0, accel=None,
              fallback=True, raise_on_failure=False, return_info=False):
        """Solve one quasi-periodic unit-cell system.

        Parameters
        ----------
        b : ndarray
            Source term on the unit cell.
        x0 : ndarray, optional
            Initial guess.
        tol : float
            Relative true-residual tolerance.
        maxiter : int
            Maximum number of solver iterations.
        reference : optional
            Override the gauge reference stored on the solver.  Use an
            integer node, ``'mean'``, or ``None``.
        reference_value : float or complex
            Value assigned to the gauge reference.  For ``'mean'`` this is
            the target mean.
        accel : str or callable, optional
            Krylov acceleration passed to the PyAMG hierarchy.
        fallback : bool
            Use a sparse direct solve when a small system fails to reach the
            requested tolerance.
        raise_on_failure : bool
            Raise instead of returning a non-converged result.

        Returns
        - ``QuasiPeriodicResult`` or, when ``return_info=True``,
          ``(result, info)``.

        """
        values = np.asarray(b)
        if values.size != self.A.shape[0]:
            raise ValueError('b must have one entry per unit-cell node')
        dtype = _upcast(self.A.dtype, values)
        if dtype.kind in 'iu':
            dtype = np.float64
        values = values.astype(dtype, copy=False).reshape(-1)

        if reference is Ellipsis:
            reference = self.reference
            reference_value = self.reference_value
        else:
            reference, implicit_value = _normalize_reference(reference)
            if implicit_value != 0.0:
                reference_value = implicit_value

        if not np.all(np.isfinite(values)):
            result = self._result(np.zeros_like(values), values,
                                  QuasiPeriodicStatus.INVALID_SOURCE, 0,
                                  maxiter, tol, 'none')
            if raise_on_failure:
                raise QuasiPeriodicSourceError('source contains nonfinite values')
            return (result, result.info) if return_info else result

        if np.all(values == 0):
            result = self._result(np.zeros_like(values), values,
                                  QuasiPeriodicStatus.CONVERGED, 0,
                                  maxiter, tol, 'zero')
            return (result, result.info) if return_info else result

        if self.singular and reference is None:
            result = self._result(np.zeros_like(values), values,
                                  QuasiPeriodicStatus.NO_REFERENCE, 0,
                                  maxiter, tol, 'none')
            if raise_on_failure:
                raise QuasiPeriodicReferenceError(
                    'The zero-phase periodic operator has a constant null '
                    'space; provide a reference such as reference="mean" '
                    'or an integer node.'
                )
            return (result, result.info) if return_info else result

        if self.singular and not _compatible_source(values, dtype):
            result = self._result(np.zeros_like(values), values,
                                  QuasiPeriodicStatus.INVALID_SOURCE, 0,
                                  maxiter, tol, 'none')
            if raise_on_failure:
                raise QuasiPeriodicSourceError(
                    'The source is incompatible with the constant null space '
                    'of the zero-phase periodic operator.'
                )
            return (result, result.info) if return_info else result

        if self.singular:
            matrix, rhs = _pin_system(self.A, values, reference,
                                      reference_value)
            if matrix.shape[0] <= self.direct_threshold:
                x = spsolve(matrix, rhs).reshape(self.A.shape[0])
                iterations = 0
                method = 'direct-gauge'
            else:
                pinned = smoothed_aggregation_solver(
                    matrix, symmetry='nonsymmetric',
                    max_coarse=self.max_coarse, **self.sa_kwargs
                )
                history = []
                x, _ = pinned.solve(
                    rhs, tol=tol, maxiter=maxiter, accel='gmres',
                    return_info=True, residuals=history,
                )
                iterations = max(len(history) - 1, 0)
                method = 'amg-gauge'
            result = self._result(
                x, values, QuasiPeriodicStatus.CONVERGED, iterations,
                maxiter, tol, method, reference=reference,
                reference_value=reference_value,
            )
            if not result.converged and raise_on_failure:
                raise QuasiPeriodicConvergenceError(result.message)
            if not result.converged:
                result.status = QuasiPeriodicStatus.NOT_CONVERGED
            return (result, result.info) if return_info else result

        start = None if x0 is None else np.asarray(x0, dtype=dtype).reshape(-1)
        active_accel = self.accel if accel is None else accel
        if self.A.dtype.kind != 'c' and np.iscomplexobj(values):
            real_history = []
            imag_history = []
            real_start = None if start is None else start.real
            imag_start = None if start is None else start.imag
            real_part, _ = self.ml.solve(
                values.real, x0=real_start, tol=tol, maxiter=maxiter,
                accel=active_accel, return_info=True, residuals=real_history,
            )
            imag_part, _ = self.ml.solve(
                values.imag, x0=imag_start, tol=tol, maxiter=maxiter,
                accel=active_accel, return_info=True, residuals=imag_history,
            )
            x = np.asarray(real_part) + 1j * np.asarray(imag_part)
            iterations = max(len(real_history) - 1, len(imag_history) - 1, 0)
        else:
            history = []
            x, _ = self.ml.solve(
                values, x0=start, tol=tol, maxiter=maxiter,
                accel=active_accel, return_info=True, residuals=history,
            )
            iterations = max(len(history) - 1, 0)
        method = f'amg-{active_accel}'
        result = self._result(
            x, values, QuasiPeriodicStatus.CONVERGED, iterations,
            maxiter, tol, method,
        )
        if reference is not None:
            result.reference = reference
            if isinstance(reference, str):
                result.reference_value = np.mean(result.x)
            elif isinstance(reference, tuple) and len(reference) == 2:
                result.reference_value = result.x[int(reference[0]) % result.x.size]
            elif np.ndim(reference) == 0:
                result.reference_value = result.x[int(reference) % result.x.size]

        direct_retry = (
            fallback and maxiter >= 5
            and self.A.shape[0] <= self.direct_threshold
            and (not result.converged or self.ill_conditioned)
        )
        if direct_retry:
            if self.A.dtype.kind != 'c' and np.iscomplexobj(values):
                real_part = spsolve(self.A, values.real)
                imag_part = spsolve(self.A, values.imag)
                x = (real_part + 1j * imag_part).reshape(self.A.shape[0])
            else:
                x = spsolve(self.A, values).reshape(self.A.shape[0])
            result = self._result(
                x, values, QuasiPeriodicStatus.CONVERGED, 0,
                maxiter, tol, 'direct-fallback',
            )

        if not result.converged or result.status != QuasiPeriodicStatus.CONVERGED:
            result = self._result(
                result.x, values, QuasiPeriodicStatus.NOT_CONVERGED,
                result.iterations, maxiter, tol, result.method,
            )
            if raise_on_failure:
                raise QuasiPeriodicConvergenceError(result.message)
        return (result, result.info) if return_info else result


def quasiperiodic_solver(A, grid=None, phase=None, connection=None, mass=None,
                         reference=None, periodic=None, **kwargs):
    """Create a :class:`QuasiPeriodicSolver` for a unit-cell operator."""
    return QuasiPeriodicSolver(
        A, grid=grid, phase=phase, connection=connection, mass=mass,
        reference=reference, periodic=periodic, **kwargs
    )


quasi_periodic_solver = quasiperiodic_solver


def solve_quasiperiodic(grid, b=None, phase=None, connection=None, mass=0.0,
                        reference=None, reference_value=0.0, dtype=None, type='FD',
                        format='csr', periodic=True, origin=0, origin_axis=0,
                        tol=1e-10, maxiter=100, x0=None, solver=None,
                        return_info=False, **solver_kwargs):
    """Build and solve a quasi-periodic unit-cell problem.

    Parameters
    ----------
    grid : tuple of int or sparse matrix
        Unit-cell dimensions, or a ready unit-cell operator.  When a matrix
        is supplied, pass ``grid_shape`` through ``solver_kwargs`` if seam
        flux and origin shifts are needed.
    b : ndarray, optional
        Right-hand side.  If omitted, the function returns a solver object.
    phase, connection, mass : optional
        Seam and compensation parameters; see
        :func:`pyamg.gallery.quasiperiodic_laplacian`.
    reference : optional
        Gauge reference for a singular zero-phase problem.
    reference_value : float or complex, optional
        Value assigned to the gauge reference.  For ``'mean'`` this is the
        target mean.
    dtype, type, format, periodic : optional
        Operator construction options.
    origin, origin_axis : optional
        Shift the unit-cell origin while preserving the physical field.
    tol, maxiter, x0 : optional
        Solver options.
    solver : QuasiPeriodicSolver, optional
        Reuse an existing unit-cell hierarchy.
    **solver_kwargs
        Extra arguments passed to :class:`QuasiPeriodicSolver`.

    Returns
    - QuasiPeriodicResult when ``b`` is supplied.
    - QuasiPeriodicSolver when ``b`` is omitted.

    """
    if sparse.issparse(grid):
        matrix = sparse.csr_array(grid)
        grid_shape = solver_kwargs.pop('grid_shape', None)
        if grid_shape is not None:
            solver_kwargs['grid'] = grid_shape
        active = solver or QuasiPeriodicSolver(
            matrix, phase=phase, connection=connection, mass=mass,
            reference=reference, periodic=periodic, **solver_kwargs
        )
    else:
        grid = tuple(int(size) for size in grid)
        matrix = poisson(
            grid, dtype=dtype, format=format, type=type, periodic=periodic,
            phase=phase, connection=connection, mass=mass, origin=origin,
            origin_axis=origin_axis,
        )
        active = solver or QuasiPeriodicSolver(
            matrix, grid=grid, phase=phase, connection=connection,
            mass=mass, reference=reference, periodic=periodic,
            **solver_kwargs
        )
    if b is None:
        return active
    solve_kwargs = {}
    if reference is not None:
        solve_kwargs['reference'] = reference
    if reference_value != 0.0:
        solve_kwargs['reference_value'] = reference_value
    return active.solve(b, tol=tol, maxiter=maxiter, x0=x0,
                        return_info=return_info, **solve_kwargs)


solve_quasi_periodic = solve_quasiperiodic
quasiperiodic_solve = solve_quasiperiodic
quasi_periodic_solve = solve_quasiperiodic
