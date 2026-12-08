"""PyMFEM serial wrapper around the fast-sweeping distance field.

The NumPy sweep works on the Cartesian *backbone* grid.  This module turns
that backbone into a genuine MFEM serial mesh, stores the distance in an
order-one H1 :class:`GridFunction` and projects it onto higher-order H1
spaces when requested.  All heavy objects live on the solver object so that
:meth:`DistanceSolver.release` can drop every Python and C++ holder in a
single, reviewable place -- reusing the solver for another resolution must
not leave the previous large vectors resident.
"""

from __future__ import annotations

from dataclasses import dataclass
import gc
import weakref

import numpy as np

from .geometry import Probe, StructuredGeometry2D
from .solver import SweepResult, fast_sweeping_distance


@dataclass
class ProbeSample:
    probe: Probe
    value: float
    absolute_error: float


@dataclass
class DistanceReport:
    geometry_name: str
    resolution: tuple[int, int]
    order: int
    sweep: SweepResult
    boundary_max: float
    interior_min: float
    worst_error: float
    rms_error: float
    samples: list[ProbeSample]

    def summary(self) -> str:
        return (
            f"{self.geometry_name} {self.resolution[0]}x{self.resolution[1]} "
            f"order={self.order} | {self.sweep.summary()} | "
            f"boundary|u|max={self.boundary_max:.2e} interior_min={self.interior_min:.2e} "
            f"worst={self.worst_error:.2e} rms={self.rms_error:.2e}"
        )


def import_serial_mfem():
    """Import serial MFEM in one place so tests can stub it if needed."""

    import mfem.ser as mfem  # noqa: WPS433 - deferred import keeps native dep local

    return mfem


class DistanceSolver:
    """Serial, single-threaded entry point for boundary-distance computations."""

    def __init__(self, order: int = 1):
        self._mfem = import_serial_mfem()
        self.order = int(order)
        if self.order < 1:
            raise ValueError("H1 order must be at least one")
        self.mesh = None
        self._fec = None
        self._fes = None
        self.grid_function = None
        self._backbone_fec = None
        self._backbone_fes = None
        self._backbone_gf = None
        self._geometry = None
        self._vertex_index = None
        self._tracked: list[weakref.ref] = []

    # ------------------------------------------------------------------ mesh
    def _build_mesh(self, geometry: StructuredGeometry2D):
        mfem = self._mfem
        cell_in = geometry.cell_mask()
        active = np.zeros((geometry.ny + 1, geometry.nx + 1), dtype=bool)
        active[:-1, :-1] |= cell_in
        active[1:, :-1] |= cell_in
        active[:-1, 1:] |= cell_in
        active[1:, 1:] |= cell_in

        vertex_index = np.full(active.shape, -1, dtype=np.int64)
        coords = []
        nv = 0
        for j in range(geometry.ny + 1):
            for i in range(geometry.nx + 1):
                if not active[j, i]:
                    continue
                vertex_index[j, i] = nv
                coords.append((float(geometry.x[i]), float(geometry.y[j]), 0.0))
                nv += 1

        quads = []
        for j in range(geometry.ny):
            for i in range(geometry.nx):
                if not cell_in[j, i]:
                    continue
                quads.append(
                    (
                        int(vertex_index[j, i]),
                        int(vertex_index[j, i + 1]),
                        int(vertex_index[j + 1, i + 1]),
                        int(vertex_index[j + 1, i]),
                    )
                )

        mesh = mfem.Mesh(2, nv, len(quads), 0, 3)
        for coord in coords:
            mesh.AddVertex(list(coord))
        for quad in quads:
            mesh.AddQuad(list(quad))
        mesh.FinalizeQuadMesh(1, 0, True)
        return mesh, vertex_index

    # ----------------------------------------------------------------- solve
    def solve(
        self,
        geometry: StructuredGeometry2D,
        *,
        max_iterations: int = 100,
        tol: float = 1.0e-12,
    ) -> DistanceReport:
        """Run the sweep on a fresh mesh/space and return quality diagnostics."""

        self.release()
        self._geometry = geometry
        sweep = fast_sweeping_distance(geometry, max_iterations=max_iterations, tol=tol)

        self.mesh, self._vertex_index = self._build_mesh(geometry)
        mfem = self._mfem

        self._backbone_fec = mfem.H1_FECollection(1, self.mesh.Dimension())
        self._backbone_fes = mfem.FiniteElementSpace(self.mesh, self._backbone_fec)
        self._backbone_gf = mfem.GridFunction(self._backbone_fes)

        backbone = self._backbone_gf.GetDataArray()
        flat_values = sweep.values
        for j in range(geometry.ny + 1):
            for i in range(geometry.nx + 1):
                vid = self._vertex_index[j, i]
                if vid >= 0:
                    backbone[vid] = flat_values[j, i]

        if self.order == 1:
            self._fec = self._backbone_fec
            self._fes = self._backbone_fes
            self.grid_function = self._backbone_gf
        else:
            self._fec = mfem.H1_FECollection(self.order, self.mesh.Dimension())
            self._fes = mfem.FiniteElementSpace(self.mesh, self._fec)
            self.grid_function = mfem.GridFunction(self._fes)
            # Continuous projection: the order-p field interpolates the
            # order-one distance, keeping boundary dofs at zero.
            self.grid_function.ProjectGridFunction(self._backbone_gf)

        self._track_holder(self.mesh)
        self._track_holder(self.grid_function)
        return self._build_report(geometry, sweep)

    def _track_holder(self, obj) -> None:
        self._tracked.append(weakref.ref(obj))

    # -------------------------------------------------------------- sampling
    def sample(self, point: tuple[float, float]) -> float:
        """Evaluate the continuous distance field at a physical point."""

        if self.grid_function is None:
            raise RuntimeError("call solve() before sample()")
        element_id, ref = self._locate(point)
        mfem = self._mfem
        ip = mfem.IntegrationPoint()
        ip.Set2(ref[0], ref[1])
        return float(self.grid_function.GetValue(element_id, ip))

    def sample_probes(self, probes: list[Probe]) -> list[ProbeSample]:
        samples = []
        for probe in probes:
            value = self.sample(probe.point)
            samples.append(
                ProbeSample(probe=probe, value=value, absolute_error=abs(value - probe.exact))
            )
        return samples

    def _locate(self, point: tuple[float, float]) -> tuple[int, tuple[float, float]]:
        """Locate a point using the Cartesian backbone geometry."""

        geometry = self._geometry
        px, py = float(point[0]), float(point[1])
        fx = (px - geometry.x0) / geometry.dx
        fy = (py - geometry.y0) / geometry.dy
        i = int(np.clip(np.floor(fx), 0, geometry.nx - 1))
        j = int(np.clip(np.floor(fy), 0, geometry.ny - 1))
        cell_in = geometry.cell_mask()
        if not cell_in[j, i]:
            # Boundary points can sit on an edge shared with a removed cell
            # (the re-entrant notch).  Snap to the nearest active neighbour.
            for dj, di in (
                (0, -1), (-1, 0), (0, 1), (1, 0),
                (-1, -1), (1, -1), (-1, 1), (1, 1),
            ):
                nj, ni = j + dj, i + di
                if 0 <= nj < geometry.ny and 0 <= ni < geometry.nx and cell_in[nj, ni]:
                    j, i = nj, ni
                    break
            else:
                raise ValueError(f"point {point} lies outside the physical domain")
        ref_x = float(np.clip(fx - i, 0.0, 1.0))
        ref_y = float(np.clip(fy - j, 0.0, 1.0))
        # Map the Cartesian (j, i) cell to the MFEM element index: elements
        # were appended in the same row-major active-cell order.
        element_id = int(np.count_nonzero(cell_in[:j, :]) + np.count_nonzero(cell_in[j, :i]))
        return element_id, (ref_x, ref_y)

    # --------------------------------------------------------------- report
    def _build_report(self, geometry: StructuredGeometry2D, sweep: SweepResult) -> DistanceReport:
        active = np.isfinite(sweep.values)
        boundary = geometry.boundary_vertex_mask() & active
        interior = active & ~boundary
        boundary_max = float(np.max(np.abs(sweep.values[boundary])))
        interior_min = float(np.min(sweep.values[interior]))

        xx, yy = np.meshgrid(geometry.x, geometry.y)
        points = np.column_stack(
            [xx.ravel(), yy.ravel()]
        )
        exact = geometry.exact_distance(points).reshape(active.shape)
        valid = active & np.isfinite(exact)
        errors = np.abs(sweep.values[valid] - exact[valid])
        samples = self.sample_probes(geometry.probes())
        return DistanceReport(
            geometry_name=geometry.name,
            resolution=(geometry.nx, geometry.ny),
            order=self.order,
            sweep=sweep,
            boundary_max=boundary_max,
            interior_min=interior_min,
            worst_error=float(errors.max()),
            rms_error=float(np.sqrt(np.mean(errors ** 2))),
            samples=samples,
        )

    # ------------------------------------------------------------- teardown
    def release(self) -> None:
        """Drop every MFEM/Python holder; safe to call repeatedly."""

        for name in (
            "grid_function",
            "_backbone_gf",
            "_backbone_fes",
            "_backbone_fec",
            "_fes",
            "_fec",
            "mesh",
        ):
            setattr(self, name, None)
        self._geometry = None
        self._vertex_index = None
        gc.collect()

    def live_native_holders(self) -> int:
        """Count tracked native objects still alive (for memory tests)."""

        self._tracked = [ref for ref in self._tracked if ref() is not None]
        return len(self._tracked)
