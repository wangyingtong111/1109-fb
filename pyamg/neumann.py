"""Steady-state diffusion with full-flux (pure Neumann) boundary conditions.

A pure Neumann discretization has a constant null space on every connected
component of the mesh, so the linear system ``A x = b`` is singular.  When the
mesh splits into components that are not connected to one another, each
component carries its own free constant, and a small global residual does not
pin any of them down: the component means of the iterate then drift with the
initial guess.  On top of that, the discrete compatibility condition
(orthogonality of ``b`` to each component's constant mode) must hold
component by component; a source that merely balances over the whole domain
is not a valid right-hand side.

This module gives the singular solve an explicit, stable physical reference
(the zero component-mean gauge) and reports, in a readable way, when the
supplied data cannot support a solution.  All work arrays have size
proportional to the number of unknowns; no dense global operator is ever
formed.
"""

import warnings

import numpy as np
from scipy.sparse import issparse, csr_array

from .graph import connected_components
from .blackbox import make_csr, solver_configuration, solver

__all__ = [
    'NeumannError',
    'NeumannCompatibilityError',
    'NeumannStructureError',
    'neumann_components',
    'check_compatibility',
    'solve_neumann',
]

# Supported ways of fixing the free constant on every component.
_REFERENCES = ('zero-mean',)


class NeumannError(ValueError):
    """Base class for errors raised by the pure-Neumann helpers."""


class NeumannCompatibilityError(NeumannError):
    """Right-hand side violates the per-component compatibility condition.

    A pure-Neumann system only has a solution when the source and boundary
    flux balance separately on every connected component, i.e. when the
    component-wise sums of ``b`` vanish up to rounding.
    """


class NeumannStructureError(NeumannError):
    """Operator does not have the expected pure-Neumann null space.

    Raised when a connected component of ``A`` does not sum to zero along its
    rows, which means its constant vector is not a null-space mode.
    """


def _as_csr(A):
    """Return ``A`` as CSR without the blackbox print on implicit conversion."""
    if not issparse(A) or A.format != 'csr':
        A = csr_array(A)
    if A.shape[0] != A.shape[1]:
        raise ValueError('Argument A must be square')
    return A


def _component_sums(values, labels, num_components):
    """Sum ``values`` within each connected component (O(n) work and space)."""
    sums = np.bincount(labels, weights=np.real(values),
                       minlength=num_components)
    if np.iscomplexobj(values):
        sums = sums + 1j * np.bincount(labels, weights=np.imag(values),
                                       minlength=num_components)
    return sums


def neumann_components(A, tol=None):
    """Label components and verify the pure-Neumann null-space structure.

    Parameters
    ----------
    A : array, sparse matrix
        Square operator of the pure-Neumann diffusion problem, in any sparse
        or dense format convertible to CSR.
    tol : float, optional
        Tolerance for declaring a component row sum non-zero.  It defaults to
        ``100 * eps * sqrt(n_k) * max(1, ||A||_max)`` on component ``k``,
        where ``n_k`` is the component size.

    Returns
    -------
    labels : ndarray of int
        Component label of every unknown, using the integers
        ``0, 1, ..., K-1`` where ``K`` is the number of components.  Labels
        follow the first vertex encountered, so relabeling the unknowns
        reorders them deterministically.
    num_components : int
        Number of connected components ``K``.

    Raises
    ------
    NeumannStructureError
        If the rows of some component do not sum to zero, so that the
        constant vector is not a null-space mode there.

    Notes
    -----
    The routine only allocates arrays whose size is linear in the number of
    unknowns; it relies on the CSR connected-components kernel in
    :mod:`pyamg.amg_core`.

    """
    A = _as_csr(A)
    # The connected-components kernel follows the sparsity pattern, so an
    # explicit zero entry (e.g. a placeholder produced by block-diagonal
    # assembly) must not be mistaken for an edge between components.
    if A.nnz and np.count_nonzero(A.data) != A.nnz:
        A = A.copy()
        A.eliminate_zeros()
    n = A.shape[0]
    labels = connected_components(A)
    num_components = int(labels.max()) + 1 if n else 0

    # Row sums, then aggregate absolute row-sum mass per component.
    row_sums = np.asarray(A.sum(axis=1)).ravel()
    component_mass = np.bincount(labels, weights=np.abs(row_sums),
                                 minlength=num_components)
    component_sizes = np.bincount(labels, minlength=num_components)
    max_abs = float(np.abs(A.data).max()) if A.nnz else 0.0
    eps = np.finfo(A.dtype if np.issubdtype(A.dtype, np.floating)
                   else np.float64).eps

    bad = []
    for component in range(num_components):
        scale = max(1.0, max_abs)
        default_tol = 100.0 * eps * np.sqrt(component_sizes[component]) * scale
        component_tol = default_tol if tol is None else tol
        if component_mass[component] > component_tol:
            bad.append((component, int(component_sizes[component]),
                        component_mass[component], component_tol))

    if bad:
        lines = [
            'pure-Neumann operator requires zero row sums on every '
            'connected component, but the component(s) below do not have a '
            'constant null-space mode:',
        ]
        for component, size, mass, component_tol in bad:
            lines.append(
                f'  component {component}: {size} unknowns, '
                f'sum of |row sums| = {mass:.3e}, tolerance = '
                f'{component_tol:.3e}')
        raise NeumannStructureError('\n'.join(lines))

    return labels, num_components


def check_compatibility(b, labels, num_components, tol=None):
    """Check the per-component compatibility condition on ``b``.

    Parameters
    ----------
    b : array
        Right-hand side, one entry per unknown.
    labels : ndarray of int
        Component labels returned by :func:`neumann_components`.
    num_components : int
        Number of connected components.
    tol : float or array_like, optional
        Acceptable component imbalance.  A scalar applies to every component;
        an array is interpreted component by component.  The default on
        component ``k`` is
        ``100 * eps * sqrt(n_k) * max(1, ||b_k||_2)``.

    Returns
    -------
    imbalance : ndarray
        Component-wise sums of ``b``.

    Raises
    ------
    NeumannCompatibilityError
        If one or more components fail the balance check.  The message lists
        every offending component with its label, size, imbalance and
        tolerance, so that the source of the imbalance is directly readable.

    """
    b = np.asarray(b).ravel()
    labels = np.asarray(labels)
    sizes = np.bincount(labels, minlength=num_components)
    imbalance = _component_sums(b, labels, num_components)

    if tol is None:
        eps = np.finfo(b.dtype if np.issubdtype(b.dtype, np.floating)
                       else np.float64).eps
        component_norms = np.sqrt(np.bincount(
            labels, weights=np.abs(b) ** 2, minlength=num_components))
        tolerances = 100.0 * eps * np.sqrt(sizes) * np.maximum(
            1.0, component_norms)
    else:
        tolerances = np.broadcast_to(np.asarray(tol, dtype=float),
                                     (num_components,)).copy()

    failed = [k for k in range(num_components)
              if abs(imbalance[k]) > tolerances[k]]
    if failed:
        lines = [
            'pure-Neumann system is incompatible: source and flux must '
            'balance separately on every connected component.  The '
            'following component(s) have a non-zero net source '
            '(global balance alone is not sufficient):',
        ]
        for component in failed:
            lines.append(
                f'  component {component}: {int(sizes[component])} unknowns, '
                f'net source = {imbalance[component]:.6e}, tolerance = '
                f'{tolerances[component]:.3e}')
        raise NeumannCompatibilityError('\n'.join(lines))

    return imbalance


def _zero_component_means(x, labels, num_components):
    """Subtract each component mean in place, fixing the physical gauge."""
    means = _component_sums(x, labels, num_components)
    sizes = np.bincount(labels, minlength=num_components)
    x -= (means / sizes)[labels]
    return x


def solve_neumann(A, b, x0=None, tol=1e-10, maxiter=400,
                  reference='zero-mean', existing_solver=None,
                  residuals=None):
    """Solve a pure-Neumann diffusion system with an explicit reference.

    Parameters
    ----------
    A : array, sparse matrix
        Pure-Neumann operator.  Every connected component must have zero row
        sums (a constant null-space mode).
    b : array
        Right-hand side whose component-wise sums vanish (source and flux
        balance on each component).
    x0 : array, optional
        Initial guess.  Its component means are removed before the solve, so
        they cannot bias the selected reference.
    tol : float
        Relative residual tolerance handed to the Krylov acceleration.
    maxiter : int
        Maximum number of Krylov iterations.
    reference : str
        Physical reference used to fix the free constant on every component.
        Only ``'zero-mean'`` is supported, selecting the unique solution whose
        mean is zero on each connected component.
    existing_solver : MultilevelSolver, optional
        Reuse a multilevel solver previously built for this matrix.
    residuals : list, optional
        Receives the Krylov residual history.

    Returns
    -------
    x : ndarray
        Solution in the selected reference gauge.
    info : dict
        Diagnostics with keys ``'labels'`` (component labels),
        ``'num_components'``, ``'component_means'``, ``'component_residuals'``
        ``'status'`` (the Krylov halting flag) and ``'solver'`` (the
        multilevel solver, reusable on later calls).

    Raises
    ------
    NeumannStructureError
        If a component lacks the constant null-space mode.
    NeumannCompatibilityError
        If the right-hand side does not balance on every component.

    Notes
    -----
    The connected components, projection and bookkeeping use O(n) extra
    storage, and the smoothed-aggregation hierarchy built for the solve stays
    sparse: an isolated small component never triggers a dense global matrix.

    """
    if reference not in _REFERENCES:
        raise ValueError(
            f"unknown reference {reference!r}; expected one of "
            f"{', '.join(repr(item) for item in _REFERENCES)}")

    A = make_csr(A)
    b = np.asarray(b).ravel()
    if b.shape[0] != A.shape[0]:
        raise ValueError('A and b must have the same number of rows')
    if A.shape[0] == 0:
        raise ValueError('Argument A must have at least one row')

    # Validate structure and data before touching any solver state.  Raising
    # here keeps an existing_solver reusable with a later, legal right-hand
    # side.
    labels, num_components = neumann_components(A)
    check_compatibility(b, labels, num_components)

    if existing_solver is None:
        # An isolated component with no edges (e.g. a single unknown with a
        # zero row) makes the Hermitian fast-check compare zero against zero;
        # that scalar 0/0 is harmless for an otherwise well-formed operator.
        with np.errstate(invalid='ignore', divide='ignore'):
            config = solver_configuration(A, B=None, verb=False)
        existing_solver = solver(A, config)
    elif existing_solver.levels[0].A.shape[0] != A.shape[0]:
        raise TypeError('Argument existing_solver must have level 0 matrix '
                        'of the same size as A')

    if x0 is None:
        x = np.zeros(A.shape[0], dtype=A.dtype)
    else:
        x = np.array(x0, dtype=A.dtype).ravel()
    # The initial displacement must not carry a component constant into the
    # selected gauge.
    _zero_component_means(x, labels, num_components)

    # The projected operator is singular with a constant null space per
    # component.  Starting Krylov acceleration from an arbitrary gauge can
    # make CG meet an indefinite preconditioner or stall GMRES against the
    # null-space mode.  A short phase of plain multigrid cycles first drives
    # every component into the fast, gauge-invariant convergence regime; the
    # Krylov phase then polishes the residual.
    warmup = min(20, max(5, maxiter // 10))
    x, _warmup_status = existing_solver.solve(
        b, x0=x, accel=None, tol=0.0, maxiter=warmup, return_info=True)
    _zero_component_means(x, labels, num_components)

    accel = 'gmres'
    krylov_maxiter = min(maxiter, A.shape[0])
    with warnings.catch_warnings():
        # GMRES warns when its inner iteration count is capped at n; the cap
        # is intentional here and the final residual is checked explicitly.
        warnings.simplefilter('ignore', UserWarning)
        x, status = existing_solver.solve(
            b, x0=x, accel=accel, tol=tol, maxiter=krylov_maxiter,
            residuals=residuals, return_info=True)
    # Re-apply the gauge in case the iterative correction left a residual
    # component-wise drift.
    _zero_component_means(x, labels, num_components)

    component_means = _component_sums(x, labels, num_components)
    residual = b - A @ x
    component_norms = np.sqrt(np.bincount(
        labels, weights=np.abs(residual) ** 2, minlength=num_components))
    right_hand_norms = np.sqrt(np.bincount(
        labels, weights=np.abs(b) ** 2, minlength=num_components))
    denominators = np.maximum(right_hand_norms,
                              np.finfo(residual.dtype).tiny)
    component_residuals = component_norms / denominators

    info = {
        'labels': labels,
        'num_components': num_components,
        'component_means': component_means,
        'component_residuals': component_residuals,
        'status': status,
        'solver': existing_solver,
    }
    return x, info
