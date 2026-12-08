"""Finite-volume heat-diffusion model with a thresholded gate segment.

The domain is a rectangular grid of cell-centred unknowns.  A vertical
cut at the middle of the domain separates a hot left chamber (Dirichlet
``T_hot`` on the left edge) from a cold right chamber (Dirichlet
``T_cold`` on the right edge); the only connection across the cut is a
narrow horizontal *gate* of ``gate_rows`` faces.  A small interior patch
carries the repeatedly tuned segment coefficient ``seg_k``.

The gate material conductivity is driven by a control parameter ``gate_q``
through a steep tanh threshold law centred at ``q_c``.  A tiny change of
``gate_q`` across ``q_c`` swings the gate from ``k_open`` (conducting) to
``k_closed`` (near-insulating), which is a genuine connectivity change of
the discrete conduction graph even though the parameter edit itself is
minute.

All matrices are assembled in float64 as symmetric CSR matrices (vectorised
COO construction); the steady correction solves ``A T = b``.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from hashlib import sha256
from typing import Any

import numpy as np
import scipy.sparse as sp
from scipy.sparse.csgraph import connected_components


#: Edges whose *material* conductivity is below this value are treated as
#: inactive by the connectivity signature (the gate crosses this band).
CONNECTIVITY_K_THRESHOLD = 1.0e-3


class InvalidCoefficientError(ValueError):
    """Raised when a round proposes a non-finite or non-positive coefficient."""

    def __init__(self, round_id: str, violations: list[str]):
        self.round_id = round_id
        self.violations = violations
        super().__init__(
            f"round {round_id!r} rejected: illegal material coefficient(s): "
            + "; ".join(violations)
        )


def gate_conductivity(
    q: float,
    q_c: float = 0.5,
    eps: float = 5.0e-6,
    k_open: float = 1.0,
    k_closed: float = 1.0e-8,
) -> float:
    """Sharp threshold law mapping a gate control to conductivity.

    ``0.5*(1+tanh((q-q_c)/eps))`` is a smoothed step; with ``eps`` small
    the two plateau values are exactly ``k_open`` and ``k_closed`` in
    float64.
    """
    q = float(q)
    if not np.isfinite(q):
        raise InvalidCoefficientError(
            "<unknown>", [f"gate control q={q!r} is not finite"]
        )
    shape = 0.5 * (1.0 + np.tanh((q - q_c) / eps))
    return float(k_closed + (k_open - k_closed) * shape)


@dataclass(frozen=True)
class RoundParams:
    """Material parameters proposed for one correction round.

    ``gate_q`` drives the thresholded gate law.  ``seg_k`` is the
    conductivity of the small tuned patch.  ``gate_k_override`` optionally
    supplies the gate conductivity directly (used by the illegal-round
    case to inject a bad coefficient).
    """

    round_id: str
    gate_q: float = 0.5003
    seg_k: float = 1.0
    gate_k_override: float | None = None
    note: str = ""

    def validate(self) -> None:
        """Validate every coefficient that enters the discrete system."""
        violations: list[str] = []
        if not np.isfinite(self.gate_q):
            violations.append(f"gate_q={self.gate_q!r} is not finite")
        if not np.isfinite(self.seg_k) or self.seg_k <= 0.0:
            violations.append(
                f"segment conductivity seg_k={self.seg_k!r} must be finite and > 0"
            )
        if self.gate_k_override is not None:
            value = float(self.gate_k_override)
            if not np.isfinite(value) or value <= 0.0:
                violations.append(
                    f"gate conductivity gate_k_override={self.gate_k_override!r} "
                    "must be finite and > 0"
                )
        if violations:
            raise InvalidCoefficientError(self.round_id, violations)

    def gate_k(self) -> float:
        if self.gate_k_override is not None:
            return float(self.gate_k_override)
        return gate_conductivity(self.gate_q)

    def to_json(self) -> dict[str, Any]:
        return {
            "round_id": self.round_id,
            "gate_q": self.gate_q,
            "seg_k": self.seg_k,
            "gate_k_override": self.gate_k_override,
            "note": self.note,
            "derived_gate_k": self.gate_k(),
        }


@dataclass
class DiscreteSystem:
    """A assembled double-precision steady system and its geometry."""

    A: sp.csr_matrix
    b: np.ndarray
    geom: dict[str, Any]
    coeff: np.ndarray
    params: RoundParams
    fingerprint: str
    connectivity: dict[str, Any] = field(default_factory=dict)

    @property
    def n_dof(self) -> int:
        return int(self.A.shape[0])


def matrix_fingerprint(A: sp.spmatrix, b: np.ndarray | None = None) -> str:
    """Deterministic SHA-256 over the exact CSR storage of ``A`` (and ``b``)."""
    csr = A.tocsr()
    digest = sha256()
    digest.update(str(csr.shape).encode("ascii"))
    digest.update(np.ascontiguousarray(csr.indptr).view(np.uint8))
    digest.update(np.ascontiguousarray(csr.indices).view(np.uint8))
    digest.update(np.ascontiguousarray(csr.data).view(np.uint8))
    if b is not None:
        digest.update(np.ascontiguousarray(b, dtype=np.float64).view(np.uint8))
    return digest.hexdigest()


def key_heat_flux(x: np.ndarray, system: DiscreteSystem | dict[str, Any]) -> float:
    """Total heat transfer through the controlled gate plane.

    The gate is the only path across the central cut, so this scalar is the
    device's key heat-transfer rate.  It is summed from internal face
    gradients (large local temperature differences even in the
    near-insulating regime), avoiding cancellation in boundary temperature
    drops.

    Accepts either a :class:`DiscreteSystem` or its ``geom`` dictionary
    (used by the archive re-check path).
    """
    geom = system.geom if isinstance(system, DiscreteSystem) else system
    total = 0.0
    for node_left, node_right, conductance in geom["gate_flux"]:
        total += float(conductance) * (float(x[node_left]) - float(x[node_right]))
    return total


def _harmonic(a: np.ndarray, c: np.ndarray) -> np.ndarray:
    return 2.0 * a * c / (a + c)


class ThermalGridModel:
    """Cell-centred finite-volume thermal diffusion on a cut rectangular grid."""

    def __init__(
        self,
        nx: int = 120,
        ny: int = 80,
        gate_rows: tuple[int, int] | None = None,
        seg_patch: tuple[int, int, int, int] | None = None,
        t_hot: float = 100.0,
        t_cold: float = 0.0,
        k_base: float = 1.0,
        connectivity_threshold: float = CONNECTIVITY_K_THRESHOLD,
    ) -> None:
        if nx < 8 or ny < 8:
            raise ValueError("grid must have at least 8 cells per dimension")
        self.nx = int(nx)
        self.ny = int(ny)
        self.dx = 1.0 / self.nx
        self.dy = 1.0 / self.ny
        self.i_left = self.nx // 2 - 1
        self.i_right = self.nx // 2
        if gate_rows is None:
            center = self.ny // 2
            gate_rows = (center - 4, center + 3)
        self.gate_rows = (int(gate_rows[0]), int(gate_rows[1]))
        if seg_patch is None:
            i0 = max(2, self.nx // 6)
            j0 = max(2, self.ny // 5)
            seg_patch = (i0, i0 + 5, j0, j0 + 5)
        self.seg_patch = tuple(int(v) for v in seg_patch)
        self.t_hot = float(t_hot)
        self.t_cold = float(t_cold)
        self.k_base = float(k_base)
        self.connectivity_threshold = float(connectivity_threshold)

    def node_index_grid(self) -> np.ndarray:
        """``I[i, j] = i*ny + j`` index grid."""
        return np.arange(self.nx * self.ny, dtype=np.int64).reshape(
            self.nx, self.ny
        )

    def coordinate_arrays(self) -> tuple[np.ndarray, np.ndarray]:
        """Normalised ``(x, y)`` coordinates for every DOF (index ``i*ny+j``)."""
        n = self.nx * self.ny
        ix = np.arange(n) // self.ny
        iy = np.arange(n) % self.ny
        return (ix + 0.5) * self.dx, (iy + 0.5) * self.dy

    def coefficient_field(self, params: RoundParams) -> np.ndarray:
        """Build the ``(nx, ny)`` material conductivity field."""
        params.validate()
        k = np.full((self.nx, self.ny), self.k_base, dtype=np.float64)
        i0, i1, j0, j1 = self.seg_patch
        k[i0:i1 + 1, j0:j1 + 1] = float(params.seg_k)
        jg0, jg1 = self.gate_rows
        kg = float(params.gate_k())
        # Gate cells on both sides of the central cut carry the gate law.
        k[self.i_left, jg0:jg1 + 1] = kg
        k[self.i_right, jg0:jg1 + 1] = kg
        return k

    def _face_conductivities(
        self, k: np.ndarray, params: RoundParams
    ) -> tuple[np.ndarray, np.ndarray, float]:
        """Geometric face conductances ``g = k_face * (dy/dx or dx/dy)``."""
        gx = self.dy / self.dx
        gy = self.dx / self.dy
        kf_x = _harmonic(k[:-1, :], k[1:, :])
        # Central cut face index i_left exists only at the gate opening.
        kf_x[self.i_left, :] = 0.0
        kg = float(params.gate_k())
        jg0, jg1 = self.gate_rows
        kf_x[self.i_left, jg0:jg1 + 1] = kg
        g_x = kf_x * gx
        kf_y = _harmonic(k[:, :-1], k[:, 1:])
        g_y = kf_y * gy
        return g_x, g_y, kg

    def _connectivity(self, k: np.ndarray, kg: float) -> dict[str, Any]:
        """Connected components of the graph of faces with active conductivity."""
        n = self.nx * self.ny
        index_grid = self.node_index_grid()
        threshold = self.connectivity_threshold
        jg0, jg1 = self.gate_rows

        kf_x = _harmonic(k[:-1, :], k[1:, :])
        kf_x[self.i_left, :] = 0.0
        kf_x[self.i_left, jg0:jg1 + 1] = kg
        active_x = kf_x >= threshold
        kf_y = _harmonic(k[:, :-1], k[:, 1:])
        active_y = kf_y >= threshold

        px = index_grid[:-1, :][active_x]
        qx = index_grid[1:, :][active_x]
        py = index_grid[:, :-1][active_y]
        qy = index_grid[:, 1:][active_y]
        edge_rows = np.concatenate((px, py))
        edge_cols = np.concatenate((qx, qy))
        adjacency = sp.coo_matrix(
            (np.ones(edge_rows.size, dtype=np.int8), (edge_rows, edge_cols)),
            shape=(n, n),
        ).tocsr()
        n_components, _labels = connected_components(
            adjacency, directed=False, connection="weak"
        )
        n_active_edges = int(active_x.sum() + active_y.sum())
        gate_active = bool(kg >= threshold)
        return {
            "gate_active": gate_active,
            "n_components": int(n_components),
            "n_active_edges": n_active_edges,
            "threshold_k": threshold,
            "signature": [int(gate_active), int(n_components), n_active_edges],
        }

    def assemble(self, params: RoundParams) -> DiscreteSystem:
        """Assemble the float64 steady system ``A T = b`` for ``params``."""
        params.validate()
        k = self.coefficient_field(params)
        index_grid = self.node_index_grid()
        n_dof = self.nx * self.ny
        g_x, g_y, kg = self._face_conductivities(k, params)
        jg0, jg1 = self.gate_rows

        row_parts: list[np.ndarray] = []
        col_parts: list[np.ndarray] = []
        val_parts: list[np.ndarray] = []

        def add_quad(p: np.ndarray, q: np.ndarray, g: np.ndarray) -> None:
            row_parts.append(np.concatenate((p, p, q, q)))
            col_parts.append(np.concatenate((p, q, p, q)))
            val_parts.append(np.concatenate((g, -g, -g, g)))

        fx_i, fx_j = np.nonzero(g_x > 0.0)
        add_quad(index_grid[fx_i, fx_j], index_grid[fx_i + 1, fx_j],
                 g_x[fx_i, fx_j])

        fy_i, fy_j = np.nonzero(g_y > 0.0)
        add_quad(index_grid[fy_i, fy_j], index_grid[fy_i, fy_j + 1],
                 g_y[fy_i, fy_j])

        b = np.zeros(n_dof, dtype=np.float64)
        g_left = k[0, :] * self.dy / (self.dx / 2.0)
        g_right = k[self.nx - 1, :] * self.dy / (self.dx / 2.0)
        left_nodes = index_grid[0, :]
        right_nodes = index_grid[self.nx - 1, :]
        row_parts.append(left_nodes)
        col_parts.append(left_nodes)
        val_parts.append(g_left)
        b[left_nodes] += g_left * self.t_hot
        row_parts.append(right_nodes)
        col_parts.append(right_nodes)
        val_parts.append(g_right)
        b[right_nodes] += g_right * self.t_cold

        A = sp.coo_matrix(
            (np.concatenate(val_parts),
             (np.concatenate(row_parts).astype(np.int64),
              np.concatenate(col_parts).astype(np.int64))),
            shape=(n_dof, n_dof),
        ).tocsr()
        A.sum_duplicates()
        A.eliminate_zeros()

        gate_flux = [
            (
                int(index_grid[self.i_left, j]),
                int(index_grid[self.i_right, j]),
                float(kg * (self.dy / self.dx)),
            )
            for j in range(jg0, jg1 + 1)
        ]
        connectivity = self._connectivity(k, kg)
        geom: dict[str, Any] = {
            "nx": self.nx,
            "ny": self.ny,
            "i_left": self.i_left,
            "i_right": self.i_right,
            "gate_rows": list(self.gate_rows),
            "dx": self.dx,
            "dy": self.dy,
            "gate_k": kg,
            "gate_flux": gate_flux,
            "t_hot": self.t_hot,
            "t_cold": self.t_cold,
            "seg_patch": list(self.seg_patch),
        }
        fingerprint = matrix_fingerprint(A, b)
        return DiscreteSystem(
            A=A, b=b, geom=geom, coeff=k, params=params,
            fingerprint=fingerprint, connectivity=connectivity,
        )

    def hot_boundary_flux(self, x: np.ndarray, system: DiscreteSystem) -> float:
        """Heat input at the hot Dirichlet edge (conservation cross-check)."""
        total = 0.0
        for j in range(self.ny):
            conductance = system.coeff[0, j] * self.dy / (self.dx / 2.0)
            total += conductance * (self.t_hot - x[j])
        return float(total)

    def node_index(self, i: int, j: int) -> int:
        return i * self.ny + j
