"""Quasi-periodic (Floquet-Bloch) discretizations on a single unit cell.

The finite-difference and finite-element operators in this module act on one
unit cell of a repeated material.  A field that crosses the seam of axis
``d`` continues as

    u(x + L_d e_d) = gamma_d u(x),

where ``gamma_d`` is the connection factor for that axis.  For a real phase
``phase_d`` the factor is ``gamma_d = exp(1j * phase_d)``.  A direct complex
``connection`` may be supplied instead, which also allows amplitude changes
between neighboring cells.
"""

from dataclasses import dataclass

import numpy as np
from scipy import sparse

__all__ = [
    'SeamFlux',
    'adjacent_cell',
    'adjacent_field',
    'bloch_laplacian',
    'cell_connection',
    'connection_factors',
    'normalize_phases',
    'periodic_stencil_grid',
    'phase_factor',
    'quasi_periodic_laplacian',
    'quasiperiodic_laplacian',
    'seam_flux',
    'seam_jump',
    'seam_pairs',
    'shift_operator',
    'shift_origin',
    'wrap_phase',
]

_PHASE_WRAP_TOL = 32 * np.finfo(float).eps


def _normalize_axis_value(value, ndim, name, default=0.0):
    if value is None:
        return tuple(default for _ in range(ndim))
    if isinstance(value, dict):
        result = [default] * ndim
        axis_names = ('x', 'y', 'z')
        for key, item in value.items():
            if isinstance(key, str):
                if key not in axis_names[:ndim]:
                    raise ValueError(f'Unknown axis {key!r} for {name}')
                axis = axis_names.index(key)
            else:
                axis = int(key)
            if axis < 0:
                axis += ndim
            if not 0 <= axis < ndim:
                raise ValueError(f'Axis {axis} is out of range for {name}')
            result[axis] = item
        return tuple(result)
    array = np.asarray(value)
    if array.ndim == 0:
        return tuple(array.item() for _ in range(ndim))
    flat = array.reshape(-1)
    if flat.size == 1:
        return tuple(flat[0].item() for _ in range(ndim))
    if flat.size != ndim:
        raise ValueError(f'Expected one {name} value per axis, got {flat.size}')
    return tuple(item.item() for item in flat)


def wrap_phase(phase):
    """Wrap a phase angle onto the principal branch ``(-pi, pi]``.

    Parameters
    ----------
    phase : complex or array_like
        A phase angle.  The imaginary part, if any, is preserved so that
        complex angles can still describe amplitude-changing connections.

    Returns
    -------
    complex or ndarray
        The wrapped phase.  A value equivalent to ``-pi`` is represented by
        ``+pi`` so that the branch cut has one unambiguous representative.

    """
    value = np.asarray(phase, dtype=np.complex128)
    real = (value.real + np.pi) % (2.0 * np.pi) - np.pi
    real = np.where(np.isclose(real, -np.pi, rtol=0.0, atol=_PHASE_WRAP_TOL),
                    np.pi, real)
    result = real + 1j * value.imag
    if result.ndim == 0:
        return complex(result)
    return result


def normalize_phases(phase, ndim=None):
    """Return one wrapped phase angle per grid axis.

    Parameters
    ----------
    phase : None, scalar, sequence, or mapping
        Phase angle(s) in radians.  ``None`` selects the historical zero
        phase (plain periodic) convention.  A scalar is broadcast to every
        axis.  A sequence is interpreted one entry per axis, and a mapping
        may use integer axis numbers or the names ``'x'``, ``'y'``, and
        ``'z'``.
    ndim : int, optional
        Number of axes.  If omitted, a scalar phase is treated as one axis
        and a sequence uses its own length.

    Returns
    -------
    tuple of complex
        One phase per axis on the principal branch.

    Notes
    -----
    The principal representative is used because a connection factor
    ``exp(1j * phase)`` is unchanged by adding any integer multiple of
    ``2 * pi``.  Wrapping keeps phases on either side of the branch cut
    numerically and semantically equivalent.

    """
    if ndim is None:
        if phase is None or np.ndim(phase) == 0 or isinstance(phase, dict):
            ndim = 1
        else:
            ndim = int(np.asarray(phase).size)
    ndim = int(ndim)
    if ndim < 1:
        raise ValueError('ndim must be positive')
    values = _normalize_axis_value(phase, ndim, 'phase', 0.0)
    return tuple(wrap_phase(value) for value in values)


def connection_factors(phase=None, ndim=None, direction=1, connection=None):
    """Return the connection factor for each grid axis.

    Parameters
    ----------
    phase : None, scalar, sequence, or mapping
        Phase angle(s) in radians.  Ignored when ``connection`` is given.
    ndim : int, optional
        Number of axes.
    direction : int
        ``1`` reads the next cell in the positive axis direction and ``-1``
        reads the preceding cell.  Other integers raise the factor to that
        power, which is useful for repeated cells.
    connection : None, scalar, sequence, or mapping
        Direct complex connection factor(s).  This is convenient when the
        caller already stores ``gamma`` rather than an angle.

    Returns
    -------
    tuple of complex
        ``gamma_d ** direction`` for every axis.

    """
    direction = int(direction)
    if connection is not None:
        if phase is not None:
            raise ValueError('Specify phase or connection, not both')
        if ndim is None:
            if np.ndim(connection) == 0 or isinstance(connection, dict):
                ndim = 1
            else:
                ndim = int(np.asarray(connection).size)
        factors = _normalize_axis_value(connection, int(ndim), 'connection', 1.0)
    else:
        if ndim is None:
            if phase is None or np.ndim(phase) == 0 or isinstance(phase, dict):
                ndim = 1
            else:
                ndim = int(np.asarray(phase).size)
        phases = normalize_phases(phase, ndim)
        factors = tuple(np.exp(1j * item) for item in phases)
    return tuple(np.complex128(factor) ** direction for factor in factors)


def phase_factor(phase, direction=1):
    """Return ``exp(1j * phase) ** direction`` on the principal branch."""
    return np.complex128(np.exp(1j * wrap_phase(phase))) ** int(direction)


def cell_connection(phase=None, cells=1, axis=0, connection=None):
    """Return the connection factor that relates a cell to its reference."""
    ndim = int(axis) + 1
    source = connection if connection is not None else phase
    if source is not None and not isinstance(source, dict) and np.ndim(source) > 0:
        ndim = max(ndim, int(np.asarray(source).size))
    factors = connection_factors(phase, ndim, connection=connection)
    return np.complex128(factors[int(axis)]) ** int(cells)


def adjacent_field(field, phase=None, cells=1, axis=0, connection=None):
    """Return the same local field as seen ``cells`` cells away.

    Positive ``cells`` read the next cell and negative values read preceding
    cells.  The result is multiplied by the inverse factor when reading in
    the reverse direction, so the global field is preserved.

    """
    return cell_connection(phase, cells=cells, axis=axis,
                           connection=connection) * np.asarray(field)


adjacent_cell = adjacent_field


def _periodic_axes(periodic, ndim):
    if periodic is None:
        return tuple(False for _ in range(ndim))
    values = _normalize_axis_value(periodic, ndim, 'periodic', False)
    return tuple(bool(value) for value in values)


def _grid_coordinates(grid, count):
    coords = []
    stride = 1
    strides = []
    for size in reversed(grid):
        strides.append(stride)
        stride *= size
    strides = tuple(reversed(strides))
    flat = np.arange(count, dtype=np.int64)
    for axis, size in enumerate(grid):
        coords.append((flat // strides[axis]) % size)
    return coords


def _periodic_stencil_grid(S, grid, connections, periodic_axes, dtype):
    grid = tuple(int(size) for size in grid)
    ndim = len(grid)
    dtype = np.dtype(dtype)
    if ndim < 1 or min(grid) < 1:
        raise ValueError(f'Invalid grid shape: {grid}')
    stencil = np.asarray(S, dtype=dtype)
    if stencil.ndim != ndim:
        raise ValueError('stencil dimension must equal the number of grid dimensions')
    if not (np.asarray(stencil.shape) % 2 == 1).all():
        raise ValueError('all stencil dimensions must be odd')
    if len(connections) != ndim or len(periodic_axes) != ndim:
        raise ValueError('one connection and periodicity flag is required per axis')

    count = int(np.prod(grid))
    coords = _grid_coordinates(grid, count)
    rows_all = []
    cols_all = []
    data_all = []
    center = np.asarray(stencil.shape, dtype=np.int64) // 2
    active = np.argwhere(stencil != 0)

    for offset in active:
        delta = tuple(int(item - mid) for item, mid in zip(offset, center, strict=True))
        coefficient = stencil[tuple(offset)]
        target = [None] * ndim
        factor = np.ones(count, dtype=dtype)
        valid = np.ones(count, dtype=bool)
        for axis in range(ndim):
            raw = coords[axis] + delta[axis]
            if periodic_axes[axis]:
                quotient, remainder = np.divmod(raw, grid[axis])
                target[axis] = remainder
                if delta[axis] != 0:
                    factor = factor * (connections[axis] ** quotient)
            else:
                valid &= (raw >= 0) & (raw < grid[axis])
                target[axis] = np.clip(raw, 0, grid[axis] - 1)
        if not valid.any():
            continue
        selected = np.flatnonzero(valid)
        columns = np.ravel_multi_index(
            tuple(target[axis][selected] for axis in range(ndim)), grid
        )
        rows_all.append(selected)
        cols_all.append(columns)
        data_all.append(coefficient * factor[selected])

    rows = np.concatenate(rows_all)
    cols = np.concatenate(cols_all)
    data = np.concatenate(data_all)
    if dtype.kind == 'f' and np.iscomplexobj(data):
        data = data.real
    data = np.asarray(data, dtype=dtype)
    matrix = sparse.coo_array((data, (rows, cols)), shape=(count, count))
    matrix.sum_duplicates()
    matrix = matrix.tocsr()
    matrix.sort_indices()
    return matrix


def periodic_stencil_grid(S, grid, phase=None, connection=None, periodic=True,
                          dtype=None, format=None):
    """Construct a sparse matrix from a stencil with seam connections.

    Parameters
    ----------
    S : ndarray
        Odd-shaped local stencil.
    grid : tuple of int
        Unit-cell dimensions.
    phase : None, scalar, sequence, or mapping
        Seam phase angle(s) in radians.
    connection : None, scalar, sequence, or mapping
        Direct seam connection factor(s).
    periodic : bool, sequence, or mapping
        Axes with a periodic seam.  Other axes use the historical zero
        boundary convention of :func:`stencil_grid`.
    dtype : dtype, optional
        Target dtype.  Nonzero phases and complex connections promote the
        default to ``complex128``.
    format : str, optional
        Sparse format to return.

    Returns
    -------
    sparray
        Sparse matrix on a single unit cell.

    """
    grid = tuple(int(size) for size in grid)
    ndim = len(grid)
    if ndim < 1 or min(grid) < 1:
        raise ValueError(f'Invalid grid shape: {grid}')
    axes = _periodic_axes(periodic, ndim)
    if phase is not None and connection is not None:
        raise ValueError('Specify phase or connection, not both')
    factors = connection_factors(phase, ndim, connection=connection)
    if dtype is None:
        nonzero = any(abs(factor - 1) > 0 for factor in factors)
        dtype = np.complex128 if nonzero else np.float64
    else:
        dtype = np.dtype(dtype)
        if dtype.kind in 'fiu' and any(abs(factor - 1) > 0 for factor in factors):
            dtype = np.complex64 if dtype.itemsize <= 4 else np.complex128
    matrix = _periodic_stencil_grid(S, grid, factors, axes, dtype)
    if format is not None:
        matrix = matrix.asformat(format)
    return matrix


def _poisson_stencil(grid, dtype, type):
    ndim = len(grid)
    if type == 'FD':
        stencil = np.zeros((3,) * ndim, dtype=dtype)
        for axis in range(ndim):
            low = (1,) * axis + (0,) + (1,) * (ndim - axis - 1)
            high = (1,) * axis + (2,) + (1,) * (ndim - axis - 1)
            stencil[low] = -1
            stencil[high] = -1
        stencil[(1,) * ndim] = 2 * ndim
        return stencil
    if type == 'FE':
        stencil = -np.ones((3,) * ndim, dtype=dtype)
        stencil[(1,) * ndim] = 3**ndim - 1
        return stencil
    raise ValueError('only stencil types "FE" and "FD" are supported')


def quasiperiodic_laplacian(grid, phase=None, connection=None, dtype=None,
                            format=None, mass=0.0, periodic=True, type='FD',
                            origin=0, origin_axis=0):
    """Return a unit-cell Laplacian with quasi-periodic seams.

    Parameters
    ----------
    grid : tuple of int
        Unit-cell dimensions (the number of nodes in each direction).
    phase : None, scalar, sequence, or mapping
        Phase angle(s) in radians, one per axis.  ``None`` selects the
        historical zero-phase periodic convention.  A complex phase is
        interpreted as ``real + 1j * imag`` and changes the amplitude of
        the connection factor.
    connection : None, scalar, sequence, or mapping
        Direct seam connection factor(s) ``gamma``.  Mutually exclusive
        with ``phase``.
    dtype : dtype, optional
        Target dtype.  The default is real for zero phase and complex
        otherwise.
    format : str, optional
        Sparse format to return.
    mass : float, complex, or array_like
        Diagonal compensation added to the operator.  A tiny positive
        value regularizes the zero-phase periodic null space.
    periodic : bool, sequence, or mapping
        Axes with a quasi-periodic seam.  Other axes retain the historical
        zero boundary convention.
    type : {'FD', 'FE'}
        Discretization type, matching :func:`poisson`.
    origin : int or sequence of int, optional
        Move the unit-cell origin by this many nodes.  A scalar uses
        ``origin_axis``.  The returned operator describes the same physical
        field in the shifted indexing.
    origin_axis : int, optional
        Axis used when ``origin`` is scalar.

    Returns
    -------
    sparray
        Sparse unit-cell operator.

    Notes
    -----
    Only one unit cell is assembled.  Repeated cells are represented by
    multiplying the local field by powers of the connection factors; no
    larger matrix or denser hierarchy is needed.

    """
    grid = tuple(int(size) for size in grid)
    ndim = len(grid)
    if ndim < 1 or min(grid) < 1:
        raise ValueError(f'Invalid grid shape: {grid}')
    if phase is not None and connection is not None:
        raise ValueError('Specify phase or connection, not both')
    axes = _periodic_axes(periodic, ndim)
    factors = connection_factors(phase, ndim, connection=connection)
    for axis, (flag, factor) in enumerate(zip(axes, factors, strict=True)):
        if not flag and abs(factor - 1) > 0:
            raise ValueError(
                f'axis {axis} has a nonzero connection but is not periodic'
            )
    if dtype is None:
        nonzero_phase = any(abs(factor - 1) > 0 for factor in factors)
        dtype = np.complex128 if nonzero_phase else np.float64
    else:
        dtype = np.dtype(dtype)
        if dtype.kind in 'fiu' and any(abs(factor - 1) > 0 for factor in factors):
            dtype = np.complex64 if dtype.itemsize <= 4 else np.complex128
        if np.iscomplexobj(np.asarray(mass)) and dtype.kind in 'fiu':
            dtype = np.complex64 if dtype.itemsize <= 4 else np.complex128
    stencil = _poisson_stencil(grid, dtype, type)
    matrix = _periodic_stencil_grid(stencil, grid, factors, axes, dtype)
    shift = _diagonal_shift(mass, matrix.shape[0], dtype)
    if shift is not None:
        matrix = (matrix + shift).tocsr()
        matrix.sum_duplicates()
        matrix.sort_indices()
    if origin is not None and np.any(np.asarray(origin)):
        matrix = shift_operator(matrix, grid, connection=factors, shift=origin,
                                axis=origin_axis)
    if format is not None:
        matrix = matrix.asformat(format)
    return matrix


def _diagonal_shift(mass, size, dtype):
    if mass is None:
        return None
    array = np.asarray(mass)
    if array.ndim == 0:
        value = array.item()
        if value == 0:
            return None
        if np.iscomplexobj(array) and dtype != np.complex128:
            dtype = np.complex128
        return sparse.eye(size, format='csr', dtype=dtype) * value
    if array.size != size:
        raise ValueError('mass must be scalar or have one entry per node')
    values = array.astype(dtype, copy=False)
    if np.iscomplexobj(values) and dtype != np.complex128:
        dtype = np.complex128
        values = array.astype(dtype, copy=False)
    return sparse.diags(values, format='csr', dtype=dtype)


def seam_pairs(grid, axis=None):
    """Return local node pairs facing each other across the seams.

    Parameters
    ----------
    grid : tuple of int
        Unit-cell dimensions.
    axis : int, optional
        Return only the pairs for this axis.

    Returns
    -------
    tuple of (ndarray, ndarray) or list
        For each axis, ``(high, low)`` index arrays.  The relation is
        ``u_ghost = gamma * u[low]`` at the face immediately outside
        ``high``.  A single axis returns one pair rather than a list.

    """
    grid = tuple(int(size) for size in grid)
    if len(grid) < 1 or min(grid) < 1:
        raise ValueError(f'Invalid grid shape: {grid}')
    indices = np.arange(int(np.prod(grid)), dtype=np.int64).reshape(grid)
    result = []
    for direction in range(len(grid)):
        high = np.take(indices, grid[direction] - 1, axis=direction).ravel()
        low = np.take(indices, 0, axis=direction).ravel()
        result.append((high, low))
    if axis is not None:
        return result[int(axis)]
    return result


def _reshape_field(field, grid):
    values = np.asarray(field)
    if grid is None:
        return values
    grid = tuple(int(size) for size in grid)
    return values.reshape(grid)


def _axis_factors(phase, connection, ndim):
    if connection is not None:
        return _normalize_axis_value(connection, ndim, 'connection', 1.0)
    return connection_factors(phase, ndim, connection=None)


def seam_jump(field, grid, phase=None, connection=None, axis=None, periodic=None):
    """Return the quasi-periodic seam jump ``u_high - gamma * u_low``.

    Parameters
    ----------
    field : ndarray
        Local unit-cell field.
    grid : tuple of int
        Unit-cell dimensions.
    phase, connection : optional
        Seam description; see :func:`quasiperiodic_laplacian`.
    axis : int, optional
        Return one axis instead of all axes.
    periodic : bool, sequence, or mapping, optional
        Axes with a seam.  Nonperiodic axes report a zero jump.

    Returns
    -------
    ndarray or list of ndarray
        The seam jump for each requested axis.

    """
    grid = tuple(int(size) for size in grid)
    values = _reshape_field(field, grid).ravel()
    factors = _axis_factors(phase, connection, len(grid))
    axes = ((True,) * len(grid) if periodic is None
            else _periodic_axes(periodic, len(grid)))
    result = []
    for direction, (high, low) in enumerate(seam_pairs(grid)):
        if axes[direction]:
            result.append(values[high] - factors[direction] * values[low])
        else:
            result.append(np.zeros(high.size, dtype=values.dtype))
    if axis is not None:
        return result[int(axis)]
    return result


@dataclass(frozen=True)
class SeamFlux:
    """Flux values on every quasi-periodic seam of a unit cell."""

    grid: tuple
    values: tuple
    jumps: tuple
    factors: tuple

    def __getitem__(self, axis):
        return self.values[int(axis)]

    def __iter__(self):
        return iter(self.values)

    def __len__(self):
        return len(self.values)

    def total(self, axis=None):
        """Return the sum of the seam flux on one or all axes."""
        if axis is not None:
            return np.sum(self.values[int(axis)])
        return sum(np.sum(item) for item in self.values)


def seam_flux(field, grid, phase=None, connection=None, conductivity=1.0,
              spacing=1.0, axis=None, periodic=None):
    """Return the physical flux across each quasi-periodic seam.

    For the unit-spacing finite-difference Laplacian, the outward flux is
    ``(u_high - gamma * u_low) / spacing``, multiplied by ``conductivity``
    when supplied.  This is the discrete quantity whose continuity is
    enforced by the quasi-periodic operator.

    Parameters
    ----------
    field : ndarray
        Local unit-cell field.
    grid : tuple of int
        Unit-cell dimensions.
    phase, connection : optional
        Seam description; see :func:`quasiperiodic_laplacian`.
    conductivity : float or array_like, optional
        Scaling coefficient for each seam node.
    spacing : float or sequence, optional
        Grid spacing per axis.  A scalar is broadcast to all axes.
    axis : int, optional
        Return one axis instead of all axes.
    periodic : bool, sequence, or mapping, optional
        Axes with a seam.  Nonperiodic axes report zero flux.

    Returns
    -------
    SeamFlux or ndarray
        A :class:`SeamFlux` object for all axes, or the flux array for one
        axis.

    """
    grid = tuple(int(size) for size in grid)
    values = _reshape_field(field, grid).ravel()
    factors = _axis_factors(phase, connection, len(grid))
    spacings = _normalize_axis_value(spacing, len(grid), 'spacing', 1.0)
    jumps = seam_jump(values, grid, connection=factors, periodic=periodic)
    fluxes = []
    for direction, jump in enumerate(jumps):
        flux = jump / float(spacings[direction])
        if conductivity is not None:
            flux = flux * np.asarray(conductivity)
        fluxes.append(flux)
    if axis is not None:
        return fluxes[int(axis)]
    return SeamFlux(grid=grid, values=tuple(fluxes), jumps=tuple(jumps),
                    factors=tuple(np.complex128(item) for item in factors))


def shift_origin(field, grid, phase=None, connection=None, shift=1, axis=0):
    """Read the same physical field from a unit cell with a shifted origin.

    The new local index ``j`` corresponds to the old index
    ``(j + shift) mod grid[axis]`` in the neighboring cell selected by the
    seam connection.  The returned values therefore describe exactly the
    same global physical field.

    Parameters
    ----------
    field : ndarray
        Local unit-cell field.
    grid : tuple of int
        Unit-cell dimensions.
    phase, connection : optional
        Seam description.
    shift : int
        Number of nodes by which the origin moves along ``axis``.
    axis : int
        Axis along which the origin moves.

    Returns
    -------
    ndarray
        Field in the shifted unit cell.

    """
    grid = tuple(int(size) for size in grid)
    original_shape = np.asarray(field).shape
    values = _reshape_field(field, grid).copy()
    axis = int(axis)
    if not 0 <= axis < len(grid):
        raise ValueError(f'Axis {axis} is out of range')
    factors = _axis_factors(phase, connection, len(grid))
    size = grid[axis]
    shift = int(shift)
    if shift == 0:
        return values
    old_indices = (np.arange(size) + shift) % size
    cells = np.floor_divide(np.arange(size) + shift, size)
    shape = [1] * values.ndim
    shape[axis] = size
    multiplier = (factors[axis] ** cells).reshape(shape)
    result = multiplier * np.take(values, old_indices, axis=axis)
    if original_shape == grid:
        return result
    return result.ravel()


def _shift_permutation(grid, factor, shift, axis):
    count = int(np.prod(grid))
    coords = _grid_coordinates(grid, count)
    shifted = coords[axis] + int(shift)
    cells, old_axis = np.divmod(shifted, grid[axis])
    old_coords = list(coords)
    old_coords[axis] = old_axis
    old_flat = np.ravel_multi_index(tuple(old_coords), grid)
    rows = np.arange(count, dtype=np.int64)
    data = np.complex128(factor) ** cells
    return sparse.coo_array((data, (rows, old_flat)),
                            shape=(count, count)).tocsr()


def shift_operator(matrix, grid, phase=None, connection=None, shift=1, axis=0):
    """Return the same physical operator in a cell with a shifted origin.

    Parameters
    ----------
    matrix : sparray
        Unit-cell operator in the current indexing.
    grid : tuple of int
        Unit-cell dimensions.
    phase, connection : optional
        Seam description.
    shift : int or sequence of int
        Number of nodes by which to move the origin.  A sequence applies
        one shift per axis.
    axis : int
        Axis used when ``shift`` is a scalar.

    Returns
    - ``sparray``
        Operator in the shifted local indexing.  Solving it with a source
        expressed in the same indexing gives the same global physical field.

    """
    grid = tuple(int(size) for size in grid)
    factors = _axis_factors(phase, connection, len(grid))
    shifts = _normalize_axis_value(shift, len(grid), 'shift', 0)
    active = [(int(axis), int(shift))] if np.ndim(shift) == 0 else [
        (direction, int(value)) for direction, value in enumerate(shifts)
    ]
    result = sparse.csr_array(matrix)
    for direction, value in active:
        if value == 0:
            continue
        forward = _shift_permutation(grid, factors[direction], value, direction)
        inverse = _shift_permutation(grid, factors[direction], -value, direction)
        result = (forward @ result @ inverse).tocsr()
    return result


quasi_periodic_laplacian = quasiperiodic_laplacian
bloch_laplacian = quasiperiodic_laplacian
