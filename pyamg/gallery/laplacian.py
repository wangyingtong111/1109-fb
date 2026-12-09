"""Discretizations of the Poisson problem."""
# pylint: disable=redefined-builtin

import numpy as np
import scipy as sp

from .quasiperiodic import quasiperiodic_laplacian
from .stencil import stencil_grid


def poisson(grid, dtype=float, format=None, type='FD', *,
            periodic=None, phase=None, connection=None, mass=0.0,
            twist=None, angle=None, origin=0, origin_axis=0):
    """Return a sparse matrix for the N-dimensional Poisson problem.

    The matrix represents a finite difference approximation to the
    Poisson problem on a regular n-dimensional grid with unit grid
    spacing.  The default boundary condition is zero (Dirichlet); periodic
    and quasi-periodic seams may be requested through ``periodic``,
    ``phase``, or ``connection``.

    The last dimension is iterated over first: z, then y, then x.
    This should be used with :meth:`nupy.mgrid` or :meth:`numpy.ndenumerate`.

    Parameters
    ----------
    grid : tuple of integers
        Grid dimensions e.g. (100,100).
    dtype : dtype
        Target dtype.
    format : str
        Sparse array format to return, e.g. "csr", "coo", etc.
    type : str
        Discretization type, either finite difference (FD) or finite element (FE).
    periodic : bool, sequence, or mapping, optional
        Axes that use a periodic seam instead of the historical zero
        boundary convention.  A scalar applies to every axis.
    phase : None, scalar, sequence, or mapping, optional
        Quasi-periodic seam phase angle(s) in radians.  Supplying a phase
        implies ``periodic=True``.  A complex angle changes the amplitude
        of the connection factor.
    connection : None, scalar, sequence, or mapping, optional
        Direct complex seam connection factor(s).  Mutually exclusive with
        ``phase``.
    mass : float, complex, or array_like, optional
        Diagonal compensation added to the operator.
    twist, angle : optional
        Aliases for ``phase``.
    origin : int or sequence of int, optional
        Move the unit-cell origin by this many nodes.  The returned operator
        describes the same physical field in the shifted indexing.
    origin_axis : int, optional
        Axis used when ``origin`` is scalar.

    Returns
    -------
    sparray
        Sparse matrix.

    Notes
    -----
    The matrix is symmetric and positive definite (SPD).

    Examples
    --------
    >>> from pyamg.gallery import poisson
    >>> # 4 nodes in one dimension
    >>> poisson((4,)).toarray()
    array([[ 2., -1.,  0.,  0.],
           [-1.,  2., -1.,  0.],
           [ 0., -1.,  2., -1.],
           [ 0.,  0., -1.,  2.]])

    >>> # rectangular two dimensional grid
    >>> poisson((2,3)).toarray()
    array([[ 4., -1.,  0., -1.,  0.,  0.],
           [-1.,  4., -1.,  0., -1.,  0.],
           [ 0., -1.,  4.,  0.,  0., -1.],
           [-1.,  0.,  0.,  4., -1.,  0.],
           [ 0., -1.,  0., -1.,  4., -1.],
           [ 0.,  0., -1.,  0., -1.,  4.]])

    >>> # quasi-periodic seam with connection exp(1j * phase)
    >>> A = poisson((4,), dtype=complex, periodic=True, phase=0.25)

    """
    grid = tuple(grid)

    N = len(grid)  # grid dimension

    if N < 1 or min(grid) < 1:
        raise ValueError(f'Invalid grid shape: {grid}')

    if twist is not None:
        if phase is not None:
            raise ValueError('Specify phase or twist, not both')
        phase = twist
    if angle is not None:
        if phase is not None:
            raise ValueError('Specify phase or angle, not both')
        phase = angle
    if phase is not None and connection is not None:
        raise ValueError('Specify phase or connection, not both')

    if periodic is None:
        periodic_requested = False
    elif isinstance(periodic, dict):
        periodic_requested = any(bool(item) for item in periodic.values())
    elif np.ndim(periodic) == 0:
        periodic_requested = bool(periodic)
    else:
        periodic_requested = bool(np.asarray(periodic, dtype=bool).any())

    seam_requested = (
        phase is not None or connection is not None or periodic_requested
    )

    if seam_requested:
        if periodic is None:
            periodic = True
        return quasiperiodic_laplacian(
            grid, phase=phase, connection=connection, dtype=dtype,
            format=format, mass=mass, periodic=periodic, type=type,
            origin=origin, origin_axis=origin_axis,
        )

    # create N-dimension Laplacian stencil
    if type == 'FD':
        stencil = np.zeros((3,) * N, dtype=dtype)
        for i in range(N):
            stencil[(1,)*i + (0,) + (1,)*(N-i-1)] = -1
            stencil[(1,)*i + (2,) + (1,)*(N-i-1)] = -1
        stencil[(1,)*N] = 2*N

    if type == 'FE':
        stencil = -np.ones((3,) * N, dtype=dtype)
        stencil[(1,)*N] = 3**N - 1

    matrix = stencil_grid(stencil, grid, format=format)
    if mass is not None and np.asarray(mass).any():
        from .quasiperiodic import _diagonal_shift  # noqa: PLC0415
        shift = _diagonal_shift(mass, matrix.shape[0], matrix.dtype)
        matrix = (matrix + shift).asformat(format)
    return matrix


def gauge_laplacian(npts, spacing=1.0, beta=0.1):
    """Construct a Gauge Laplacian from Quantum Chromodynamics for regular 2D grids.

    Note that this function is not written efficiently, but should be
    fine for N x N grids where N is in the low hundreds.

    Parameters
    ----------
    npts : int
        Number of pts in x and y directions.
    spacing : float
        Grid spacing between points.
    beta : float
        Temperature.
        If beta=0, then the result is the typical 5pt Laplacian stencil.

    Returns
    -------
    csr_array
        A is Hermitian positive definite for ``beta > 0.0``.
        A is Symmetric semi-definite for ``beta = 0.0``.

    References
    ----------
    .. [1] MacLachlan, S. and Oosterlee, C.,
       "Algebraic Multigrid Solvers for Complex-Valued Matrices",
       Vol. 30, SIAM J. Sci. Comp, 2008

    Examples
    --------
    >>> from pyamg.gallery import gauge_laplacian
    >>> A = gauge_laplacian(10)

    """
    # The gauge Laplacian has the same sparsity structure as a normal
    # Laplacian, so we start out with a Poisson Operator
    N = npts
    A = poisson((N, N), format='coo', dtype=complex)

    # alpha is a random function of a point's integer position
    # on a 1-D grid along the x or y direction.  e.g. the first
    # point at (0,0) would be evaluate at alpha_*[0], while the
    # last point at (N*spacing, N*spacing) would evaluate at alpha_*[-1]
    alpha_x = 1.0j * 2.0 * np.pi * beta * np.random.randn(N*N)
    alpha_y = 1.0j * 2.0 * np.pi * beta * np.random.randn(N*N)

    # Replace off diagonals of A
    for i in range(A.nnz):
        r = A.row[i]
        c = A.col[i]
        diff = np.abs(r - c)
        index = min(r, c)
        if r > c:
            s = -1.0
        else:
            s = 1.0
        if diff == 1:
            # differencing in the x-direction
            A.data[i] = -1.0 * np.exp(s * alpha_x[index])
        if diff == N:
            # differencing in the y-direction
            A.data[i] = -1.0 * np.exp(s * alpha_y[index])

    # Handle periodic BCs
    alpha_x = 1.0j * 2.0 * np.pi * beta * np.random.randn(N*N)
    alpha_y = 1.0j * 2.0 * np.pi * beta * np.random.randn(N*N)
    new_r = []
    new_c = []
    new_data = []
    new_diff = []
    for i in range(0, N):
        new_r.append(i)
        new_c.append(i + N*N - N)
        new_diff.append(N)

    for i in range(N*N - N, N*N):
        new_r.append(i)
        new_c.append(i - N*N + N)
        new_diff.append(N)

    for i in range(0, N*N-1, N):
        new_r.append(i)
        new_c.append(i + N - 1)
        new_diff.append(1)

    for i in range(N-1, N*N, N):
        new_r.append(i)
        new_c.append(i - N + 1)
        new_diff.append(1)

    for i, (r, c) in enumerate(zip(new_r, new_c, strict=False)):
        diff = new_diff[i]
        index = min(r, c)
        if r > c:
            s = -1.0
        else:
            s = 1.0
        if diff == 1:
            # differencing in the x-direction
            new_data.append(-1.0 * np.exp(s * alpha_x[index]))
        if diff == N:
            # differencing in the y-direction
            new_data.append(-1.0 * np.exp(s * alpha_y[index]))

    # Construct Final Matrix
    data = np.hstack((A.data, np.array(new_data)))
    row = np.hstack((A.row, np.array(new_r, dtype=A.row.dtype)))
    col = np.hstack((A.col, np.array(new_c, dtype=A.row.dtype)))
    A = sp.sparse.coo_array((data, (row, col)), shape=(N*N, N*N)).tocsr()

    return (1.0/spacing**2)*A
