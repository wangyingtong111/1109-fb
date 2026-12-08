"""Multi-material 1D diffusion model with an insulated small cavity.

Mesh layout (12 nodes, 11 linear elements, unit spacing)::

    cavity            weak wall                      fixed boundary
   0-----1-----2     3-----4-----5-----6-----7-----8-----9----10----11
   |<- P0 ->|  wall                                     u_11 = u_b
            kappa=eps

The cavity wall element (2, 3) has an extremely small conductivity ``eps``.
The cavity patch ``P0`` is assembled as a *local Neumann operator* over the
internal cavity edges only, so it has an exact constant null vector and no
unique local solve.  The global free-DOF matrix stays symmetric positive
definite because the weak wall is a finite coupling and the right region
carries a Dirichlet boundary, hence the full problem is uniquely solvable.

Normal patches use principal sub-matrices of the global matrix (the standard
restricted Schwarz construction).  The cavity patch differs only at the wall,
which is deliberately excluded from its local assembly; the missing constant
mode is recovered through overlap with ``P1``/``P2`` plus a one-dimensional
coarse correction over the cavity null space.
"""

from dataclasses import dataclass

import numpy as np


N_NODES = 12
DIRICHLET_NODE = 11
DIRICHLET_VALUE = 2.5

# Conductivity of each element e = (e, e + 1).  Element 2 is the weak wall.
DEFAULT_KAPPA = (2.0, 2.0, 1.0e-3, 3.0, 3.0, 3.0, 1.5, 1.5, 1.5, 4.0, 4.0)

# Optional Robin anchor (grounding) on cavity node 0.  Zero by default; the
# weak wall already keeps the global system SPD.
DEFAULT_ANCHOR = 0.0

# Nodal source values (scaled by the unit element length during assembly).
DEFAULT_SOURCE = (0.3, 0.1, 0.8, 0.2, 0.5, 0.9, 0.4, 0.6, 0.7, 0.2, 0.5, 0.3)


@dataclass(frozen=True)
class DiffusionProblem:
    """Assembled diffusion problem plus the overlapping patch decomposition."""

    kappa: np.ndarray
    source: np.ndarray
    dirichlet_value: float
    anchor: float
    A: np.ndarray
    b: np.ndarray
    free_nodes: np.ndarray
    patches: dict
    cavity_nodes: np.ndarray
    wall_edge: tuple

    @property
    def n_free(self) -> int:
        return self.A.shape[0]

    def direct_solve(self) -> np.ndarray:
        """Reference solution of the full free-DOF SPD system."""
        return np.linalg.solve(self.A, self.b)

    def expand_with_boundary(self, u_free: np.ndarray) -> np.ndarray:
        """Append the fixed boundary value, returning a full mesh vector."""
        return np.concatenate([np.asarray(u_free, dtype=float),
                               [self.dirichlet_value]])

    def residual(self, u_free: np.ndarray) -> np.ndarray:
        """Free-DOF residual r = b - A u."""
        return self.b - self.A @ np.asarray(u_free, dtype=float)

    def boundary_flux(self, u_full: np.ndarray) -> float:
        """Outward discrete flux through the fixed boundary node 11.

        With unit spacing this is kappa_10 * (u_11 - u_10), i.e. the amount
        of material that has to be supplied at the Dirichlet node.  It is the
        scalar boundary quantity that a corrupted cavity patch must not move.
        """
        k_wall = float(self.kappa[-1])
        return k_wall * (float(u_full[-1]) - float(u_full[-2]))

    def local_operator(self, patch: str) -> np.ndarray:
        """Local Schwarz matrix for a patch.

        The insulated-cavity patch is locally assembled from its internal
        Neumann edges and is exactly singular; every other patch is the
        principal sub-matrix of the globally assembled operator.
        """
        nodes = self.patches[patch]
        if tuple(nodes.tolist()) == tuple(self.cavity_nodes.tolist()):
            return self._cavity_neumann_operator(nodes)
        return self.A[np.ix_(nodes, nodes)]

    def _cavity_neumann_operator(self, nodes: np.ndarray) -> np.ndarray:
        size = len(nodes)
        operator = np.zeros((size, size))
        for local_index, global_node in enumerate(nodes[:-1]):
            if nodes[local_index + 1] != global_node + 1:
                continue
            conductivity = float(self.kappa[global_node])
            operator[local_index, local_index] += conductivity
            operator[local_index + 1, local_index + 1] += conductivity
            operator[local_index, local_index + 1] -= conductivity
            operator[local_index + 1, local_index] -= conductivity
        return operator

    def cavity_coarse_basis(self) -> np.ndarray:
        """Orthonormal constant basis over the cavity (one free-DOF column)."""
        basis = np.zeros((self.n_free, 1))
        basis[self.cavity_nodes, 0] = 1.0 / np.sqrt(len(self.cavity_nodes))
        return basis


def _assemble(kappa, source, dirichlet_value, anchor):
    n_nodes = len(kappa) + 1
    stiffness = np.zeros((n_nodes, n_nodes))
    for edge, conductivity in enumerate(kappa):
        element = conductivity * np.array([[1.0, -1.0], [-1.0, 1.0]])
        stiffness[edge:edge + 2, edge:edge + 2] += element
    # Robin grounding on the cavity's first node.
    stiffness[0, 0] += anchor

    rhs_full = np.asarray(source, dtype=float).copy()
    free_nodes = np.arange(0, n_nodes - 1)
    fixed = n_nodes - 1
    A = stiffness[np.ix_(free_nodes, free_nodes)]
    b = (rhs_full[free_nodes]
         - stiffness[np.ix_(free_nodes, [fixed])].reshape(-1) * dirichlet_value)
    return A, b, free_nodes


def build_problem(kappa=DEFAULT_KAPPA, source=DEFAULT_SOURCE,
                  dirichlet_value=DIRICHLET_VALUE,
                  anchor=DEFAULT_ANCHOR) -> DiffusionProblem:
    """Assemble the problem and attach a fixed overlapping patch cover.

    Patch properties exercised by the test suite:

    * ``P0`` is fully inside the insulated cavity and is rank deficient.
    * Node 0 is covered only by the singular patch ``P0``.
    * ``P1`` and ``P2`` are nearly coincident (differ by one node).
    * ``P0`` shares nodes 1 and 2 with ``P1``/``P2`` at the cavity edge.
    * Together the patches cover every free degree of freedom.
    """
    kappa = np.asarray(kappa, dtype=float)
    source = np.asarray(source, dtype=float)
    if len(source) != len(kappa) + 1:
        raise ValueError("source must have one entry per mesh node")

    A, b, free_nodes = _assemble(kappa, source, dirichlet_value, anchor)
    patches = {
        "P0": np.array([0, 1, 2]),
        "P1": np.array([1, 2, 3, 4]),
        "P2": np.array([1, 2, 3, 4, 5]),
        "P3": np.array([4, 5, 6, 7]),
        "P4": np.array([7, 8, 9, 10]),
        "P5": np.array([9, 10]),
    }
    return DiffusionProblem(
        kappa=kappa,
        source=source,
        dirichlet_value=float(dirichlet_value),
        anchor=float(anchor),
        A=A,
        b=b,
        free_nodes=free_nodes,
        patches=patches,
        cavity_nodes=np.array([0, 1, 2]),
        wall_edge=(2, 3),
    )
