"""Serial command-line entry point for the boundary-distance study.

Example
-------
``python -m distance.run_study --resolutions 32 64 --orders 1 2`` runs the
rectangle and the re-entrant-corner shape at both resolutions, evaluates
geometrically reviewable probes and prints one quality block per case.
"""

from __future__ import annotations

import argparse
import json

import numpy as np

from .geometry import LShapedGeometry, make_geometry
from .mfem_wrapper import DistanceSolver
from .quality import compare_with_reference, discrete_eikonal_residual, ridge_slope_change
from .solver import SolverBudgetError


def _case_block(solver: DistanceSolver, geometry, *, refinement: int) -> dict:
    report = solver.solve(geometry)
    values = report.sweep.values
    reference = compare_with_reference(geometry, values, refinement=refinement)
    block = {
        "geometry": report.geometry_name,
        "resolution": list(report.resolution),
        "order": report.order,
        "iterations": report.sweep.iterations,
        "converged": report.sweep.converged,
        "boundary_abs_max": report.boundary_max,
        "interior_min": report.interior_min,
        "worst_error": report.worst_error,
        "rms_error": report.rms_error,
        "reference_worst": reference["worst_abs"],
        "eikonal_residual": discrete_eikonal_residual(values, geometry.dx, geometry.dy),
        "probes": [
            {
                "name": sample.probe.name,
                "kind": sample.probe.kind,
                "point": list(sample.probe.point),
                "exact": sample.probe.exact,
                "value": sample.value,
                "abs_error": sample.absolute_error,
            }
            for sample in report.samples
        ],
    }
    if isinstance(geometry, LShapedGeometry):
        ridge = ridge_slope_change(geometry, values)
        block["ridge"] = {
            "kink_detected": ridge.kink_detected,
            "kink_arc": ridge.kink_arc,
            "expected_arc": ridge.expected_arc,
            "arc_error": abs(ridge.kink_arc - ridge.expected_arc),
            "incoming_slope": ridge.incoming_slope,
            "corner_slope": ridge.corner_slope,
        }
    return block


def run_study(
    resolutions: tuple[int, ...],
    orders: tuple[int, ...],
    *,
    refinement: int = 4,
    shapes: tuple[str, ...] = ("rectangle", "l-shape"),
) -> list[dict]:
    """Run every shape/resolution/order combination through one solver."""

    blocks: list[dict] = []
    solver = DistanceSolver(order=orders[0])
    try:
        for order in orders:
            solver.order = order
            for shape in shapes:
                for resolution in resolutions:
                    geometry = make_geometry(shape, resolution)
                    blocks.append(_case_block(solver, geometry, refinement=refinement))
                    # Explicit teardown between repeats: the previous mesh and
                    # its large vectors must not survive into the next case.
                    solver.release()
    finally:
        solver.release()
    return blocks


def _format_block(block: dict) -> str:
    lines = [
        f"[{block['geometry']} {block['resolution'][0]}x{block['resolution'][1]} "
        f"order={block['order']}]",
        f"  sweep: iterations={block['iterations']} converged={block['converged']}",
        f"  boundary |u|max={block['boundary_abs_max']:.2e} "
        f"interior min={block['interior_min']:.2e} "
        f"eikonal residual={block['eikonal_residual']:.2e}",
        f"  analytic: worst={block['worst_error']:.3e} rms={block['rms_error']:.3e} "
        f"reference worst={block['reference_worst']:.3e}",
    ]
    for probe in block["probes"]:
        lines.append(
            f"  probe {probe['name']:<18} kind={probe['kind']:<12} "
            f"u={probe['value']:.6f} exact={probe['exact']:.6f} "
            f"|err|={probe['abs_error']:.2e}"
        )
    if "ridge" in block:
        ridge = block["ridge"]
        lines.append(
            "  ridge: kink="
            f"{ridge['kink_arc']:.4f} expected={ridge['expected_arc']:.4f} "
            f"shift={ridge['arc_error']:.2e} slopes "
            f"+{ridge['incoming_slope']:.2f} -> {ridge['corner_slope']:.2f}"
        )
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--resolutions", nargs="+", type=int, default=(32, 64), metavar="N")
    parser.add_argument("--orders", nargs="+", type=int, default=(1, 2), metavar="P")
    parser.add_argument("--refinement", type=int, default=4)
    parser.add_argument("--json", dest="json_path", default=None)
    args = parser.parse_args(argv)

    try:
        blocks = run_study(
            tuple(args.resolutions), tuple(args.orders), refinement=args.refinement
        )
    except SolverBudgetError as exc:
        parser.exit(2, f"iteration budget exhausted: {exc}\n")

    for block in blocks:
        print(_format_block(block))
    if args.json_path:
        with open(args.json_path, "w", encoding="utf-8") as handle:
            json.dump(blocks, handle, indent=2, default=_json_default)
    return 0


def _json_default(value):
    if isinstance(value, (np.floating, np.integer)):
        return value.item()
    if isinstance(value, np.ndarray):
        return value.tolist()
    raise TypeError(f"cannot serialise {type(value).__name__}")


if __name__ == "__main__":
    raise SystemExit(main())
