"""Tests for pure-Neumann (full-flux) solves on disconnected meshes."""

import numpy as np
import pytest
from scipy import sparse

from pyamg import amg_core, solve
from pyamg.gallery import poisson
from pyamg.graph import connected_components
from pyamg.neumann import (
    NeumannCompatibilityError,
    NeumannStructureError,
    check_compatibility,
    neumann_components,
    solve_neumann,
)

TOL = 1e-8


def neumann1d(n):
    """1D Laplacian with full-flux boundaries (zero row sums)."""
    A = poisson((n,), format='csr').tolil()
    A[0, 0] = 1.0
    A[-1, -1] = 1.0
    return A.tocsr()


def neumann2d(n):
    """2D Poisson operator with full-flux boundaries (zero row sums)."""
    A = poisson((n, n), format='csr').tolil()
    boundary_edges = np.zeros(n * n)
    boundary_edges[:n] += 1.0          # top row
    boundary_edges[-n:] += 1.0         # bottom row
    boundary_edges[::n] += 1.0         # left column
    boundary_edges[n - 1::n] += 1.0    # right column
    for idx, count in enumerate(boundary_edges):
        A[idx, idx] -= count
    return A.tocsr()


def block_system(blocks):
    """Block-diagonal operator built from disconnected component matrices."""
    A = sparse.block_diag(tuple(blocks), format='csr')
    A.eliminate_zeros()
    return A


def compatible_rhs(labels, seed=0):
    """Random right-hand side projected onto the compatible subspace."""
    rng = np.random.default_rng(seed)
    b = rng.standard_normal(len(labels))
    sizes = np.bincount(labels)
    means = np.bincount(labels, weights=b) / sizes
    return b - means[labels]


@pytest.mark.parametrize('blocks', [
    [neumann1d(40)],                                  # one connected component
    [neumann1d(60), neumann1d(25)],                   # two disconnected parts
    [neumann2d(6), neumann1d(17), np.array([[0.0]])],  # small isolated part
])
def test_wellposed_components_are_reference_invariant(blocks):
    A = block_system(blocks)
    labels = connected_components(A)
    num_components = labels.max() + 1
    b = compatible_rhs(labels, seed=1234)

    reference_solutions = []
    for seed in (0, 1, 2):
        rng = np.random.default_rng(seed)
        x0 = rng.standard_normal(A.shape[0]) * (10.0 ** (3 * seed))
        x, info = solve_neumann(A, b, x0=x0, tol=1e-12, maxiter=800)

        assert info['num_components'] == num_components
        assert np.array_equal(info['labels'], labels)
        assert info['status'] == 0
        np.testing.assert_array_less(info['component_residuals'], TOL)
        np.testing.assert_array_less(np.abs(info['component_means']), TOL)

        for component in range(num_components):
            mask = labels == component
            residual = b[mask] - (A @ x)[mask]
            scale = max(np.linalg.norm(b[mask]), 1e-300)
            assert np.linalg.norm(residual) / scale < TOL
            assert abs(x[mask].mean()) < TOL
        reference_solutions.append(x)

    for other in reference_solutions[1:]:
        np.testing.assert_allclose(other, reference_solutions[0], atol=TOL)


def test_component_permutation_and_order_swap():
    blocks = [neumann2d(5), neumann1d(33), neumann1d(9)]
    A = block_system(blocks)
    labels = connected_components(A)
    b = compatible_rhs(labels, seed=4321)

    x_ref, _ = solve_neumann(A, b, tol=1e-12, maxiter=800)

    # Permute unknowns so component blocks appear in a different order.
    permutation = np.r_[
        np.arange(25 + 33, 25 + 33 + 9),
        np.arange(25, 25 + 33),
        np.arange(25),
    ]
    P = sparse.csr_array(
        (np.ones(A.shape[0]), (np.arange(A.shape[0]), permutation)))
    A_perm = P @ A @ P.T
    b_perm = P @ b

    x_perm, info = solve_neumann(A_perm, b_perm, tol=1e-12, maxiter=800)
    np.testing.assert_array_less(info['component_residuals'], TOL)
    np.testing.assert_array_less(np.abs(info['component_means']), TOL)
    np.testing.assert_allclose(P.T @ x_perm, x_ref, atol=TOL)


def test_incompatible_sources_are_reported_per_component():
    A = block_system([neumann1d(40), neumann1d(20), np.array([[0.0]])])
    labels = connected_components(A)
    b = compatible_rhs(labels, seed=99)

    # Globally balanced, but components 0 and 1 do not balance individually.
    imbalance0 = 3.0
    b[:40] += imbalance0 / 40.0
    b[40:60] -= imbalance0 / 20.0
    assert abs(b.sum()) < 1e-12

    with pytest.raises(NeumannCompatibilityError) as excinfo:
        solve_neumann(A, b)
    message = str(excinfo.value)
    assert 'component 0' in message
    assert 'component 1' in message
    assert 'component 2' not in message

    # The check helper reports the same components.
    with pytest.raises(NeumannCompatibilityError):
        check_compatibility(b, labels, labels.max() + 1)


def test_survives_bad_rhs_and_accepts_a_legal_rhs_afterwards():
    A = block_system([neumann1d(45), neumann1d(15)])
    labels = connected_components(A)
    b_good = compatible_rhs(labels, seed=7)

    x_first, info = solve_neumann(A, b_good, tol=1e-12, maxiter=800)
    ml = info['solver']

    b_bad = b_good.copy()
    b_bad[:45] += 1.0 / 45.0
    b_bad[45:] -= 1.0 / 15.0
    with pytest.raises(NeumannCompatibilityError):
        solve_neumann(A, b_bad, existing_solver=ml)

    # The previously built solver is still usable for a legal right-hand side.
    x_again, info_again = solve_neumann(A, b_good, existing_solver=ml,
                                        tol=1e-12, maxiter=800)
    np.testing.assert_allclose(x_again, x_first, atol=TOL)
    np.testing.assert_array_less(info_again['component_residuals'], TOL)
    np.testing.assert_array_less(np.abs(info_again['component_means']), TOL)


def test_blackbox_reference_path_and_default_semantics():
    A = block_system([neumann1d(35), neumann1d(18)])
    labels = connected_components(A)
    b = compatible_rhs(labels, seed=55)

    x = solve(A, b, x0=777.0 * np.ones(A.shape[0]), verb=False,
              tol=1e-12, maxiter=800, reference='zero-mean')
    for component in np.unique(labels):
        assert abs(x[labels == component].mean()) < TOL

    x_reuse, ml = solve(A, b, verb=False, return_solver=True,
                        reference='zero-mean')
    assert hasattr(ml, 'levels')
    x_reuse = solve(A, b, existing_solver=ml, verb=False,
                    reference='zero-mean')
    np.testing.assert_allclose(x_reuse, x, atol=TOL)

    # Without the opt-in flag, the legacy path keeps its original behavior.
    x_legacy = solve(A, b, x0=777.0 * np.ones(A.shape[0]), verb=False,
                     tol=1e-10, maxiter=800)
    assert np.linalg.norm(b - A @ x_legacy) / np.linalg.norm(b) < 1e-8


def test_zero_source_component_keeps_its_own_zero_reference():
    A = block_system([neumann1d(40), neumann1d(12)])
    labels = connected_components(A)
    b = compatible_rhs(labels, seed=31)
    b[labels == 1] = 0.0  # the second component carries no source

    for shift in (0.0, 42.0, -300.0):
        x0 = np.zeros(A.shape[0])
        x0[labels == 1] = shift  # bias only the disconnected component
        x, info = solve_neumann(A, b, x0=x0, tol=1e-12, maxiter=800)
        np.testing.assert_allclose(x[labels == 1], 0.0, atol=TOL)
        assert abs(info['component_means'][1]) < TOL
        np.testing.assert_array_less(info['component_residuals'], TOL)


def test_only_linear_extra_space_and_no_dense_global_matrix():
    A = block_system([neumann1d(1500), np.array([[0.0]]), neumann1d(2)])
    labels = connected_components(A)
    b = compatible_rhs(labels, seed=5)

    _, info = solve_neumann(A, b, tol=1e-12, maxiter=800)
    n = A.shape[0]
    for level in info['solver'].levels:
        matrix = level.A
        # Every hierarchy level stays sparse; a dense level would be quadratic.
        assert sparse.issparse(matrix)
        assert matrix.nnz <= 10 * n

    # The diagnostics themselves are component- or unknown-sized arrays.
    assert len(info['labels']) == n
    assert len(info['component_means']) == info['num_components']


def test_structure_error_when_row_sums_are_nonzero():
    A = block_system([neumann1d(30), neumann1d(10)])
    broken = A.tolil()
    broken[0, 0] += 1.0  # first component loses its constant null-space mode
    broken = broken.tocsr()

    with pytest.raises(NeumannStructureError) as excinfo:
        neumann_components(broken)
    assert 'component 0' in str(excinfo.value)


def test_unknown_reference_is_rejected():
    A = neumann1d(10)
    b = np.zeros(10)
    with pytest.raises(ValueError, match='reference'):
        solve_neumann(A, b, reference='pin-to-first-node')


def test_amg_core_connected_components_kernel_on_neumann_blocks():
    # Exercise the C++ coarse-layer kernel directly, including isolated
    # unknowns, so the layer stays covered under sanitizer builds.
    A = block_system([neumann1d(20), np.array([[0.0]]),
                      np.array([[0.0]]), neumann1d(3)])
    components = np.empty(A.shape[0], dtype=A.indptr.dtype)
    num_components = amg_core.connected_components(
        A.shape[0], A.indptr, A.indices, components)
    assert num_components == 4
    np.testing.assert_array_equal(connected_components(A), components)
    assert len(np.unique(components[20:22])) == 2


def test_zero_right_hand_side_and_isolated_singletons():
    # Three disconnected, edge-free unknowns plus a regular zero-source part.
    A = block_system([neumann1d(12), np.zeros((3, 3))])
    labels, num_components = neumann_components(A)
    assert num_components == 4
    assert np.array_equal(np.bincount(labels), [12, 1, 1, 1])

    x, info = solve_neumann(A, np.zeros(A.shape[0]),
                            x0=np.concatenate((4.0 * np.ones(12),
                                               [9.0, -8.0, 7.0])))
    np.testing.assert_allclose(x, 0.0, atol=TOL)
    np.testing.assert_array_less(np.abs(info['component_means']), TOL)
    np.testing.assert_array_equal(info['component_residuals'], 0.0)


def test_complex_data_keeps_the_zero_mean_gauge():
    A = block_system([neumann1d(24), neumann1d(8)]).astype(complex)
    labels = connected_components(A)
    rng = np.random.default_rng(2024)
    b = rng.standard_normal(32) + 1j * rng.standard_normal(32)
    means = np.bincount(labels, weights=np.real(b)) + 1j * np.bincount(
        labels, weights=np.imag(b))
    b -= (means / np.bincount(labels))[labels]

    x, info = solve_neumann(A, b, x0=(3 - 4j) * np.ones(32),
                            tol=1e-12, maxiter=400)
    np.testing.assert_array_less(np.abs(info['component_means']), TOL)
    np.testing.assert_array_less(info['component_residuals'], TOL)


def test_explicit_zero_entries_do_not_connect_components():
    # block_diag keeps explicit zeros, which must not act as graph edges.
    raw = sparse.block_diag(
        (neumann1d(10), np.zeros((2, 2))), format='csr')
    assert raw.nnz != raw.count_nonzero()

    labels, num_components = neumann_components(raw)
    assert num_components == 3
    np.testing.assert_array_equal(np.bincount(labels), [10, 1, 1])

    b = np.zeros(raw.shape[0])
    x, info = solve_neumann(raw, b)
    np.testing.assert_allclose(x, 0.0, atol=TOL)
    assert info['num_components'] == 3
