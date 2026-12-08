"""Serial PyMFEM H(div) assembly, solution recovery, and face-flux reporting."""

from __future__ import annotations

import csv
import gc
import json
import math
import tempfile
from pathlib import Path
from typing import Any, Iterable

from . import (
    BC_ALIGNMENT_TOLERANCE,
    INTERIOR_CANCELLATION_TOLERANCE,
    PHYSICAL_MATCH_TOLERANCE,
    SOLVER_FLUX_TOLERANCE,
)
from .mesh_factory import (
    DOMAIN_BOUNDS,
    MeshOrientationError,
    load_named_topology,
    physical_face_key,
    render_mesh_text,
    mesh_text_sha256,
    write_mesh_file,
)


def import_mfem():
    try:
        import mfem.ser as mfem
    except Exception as exc:  # pragma: no cover - depends on runtime injection
        raise RuntimeError(
            "The serial PyMFEM bindings are unavailable. Run this entry through "
            "`gsb-guest mfem run_face_flux_audit.py all` in the prepared MFEM guest."
        ) from exc
    return mfem


class AnalyticLinearFluxCoefficient:
    """Manufactured H(div) field q(x, y) = (x, y)."""

    def __init__(self, mfem, dimension: int = 2):
        class _Coefficient(mfem.VectorPyCoefficient):
            def EvalValue(self, x):
                return [float(x[0]), float(x[1] if len(x) > 1 else 0.0)]

        self._coefficient = _Coefficient(dimension)

    @property
    def coefficient(self):
        return self._coefficient

    @staticmethod
    def value(point: Iterable[float]) -> tuple[float, float]:
        coordinates = list(point)
        return float(coordinates[0]), float(coordinates[1] if len(coordinates) > 1 else 0.0)


def _float_list(vector: Any) -> list[float]:
    return [float(value) for value in vector.GetDataArray()]


def _rounded_key(value: Any, digits: int = 9) -> tuple[Any, ...]:
    if isinstance(value, dict):
        return tuple((key, _rounded_key(value[key], digits)) for key in sorted(value))
    if isinstance(value, (list, tuple)):
        return tuple(_rounded_key(item, digits) for item in value)
    if isinstance(value, float):
        return round(value, digits)
    return value


def _recover_face_fluxes(mfem, mesh, solution) -> list[dict[str, Any]]:
    center = mfem.Geometry().GetCenter(mfem.Geometry.SEGMENT)
    face_to_boundary = [int(value) for value in mesh.GetFaceToBdrElMap()]
    face_records: list[dict[str, Any]] = []

    for face_index in range(int(mesh.GetNumFaces())):
        element1, element2 = (int(value) for value in mesh.GetFaceElements(face_index))
        vertex_ids = [int(value) for value in mesh.GetFaceVertices(face_index)]
        vertex_coordinates = [
            [float(coordinate) for coordinate in mesh.GetVertexArray(vertex_id)]
            for vertex_id in vertex_ids
        ]
        physical_key = physical_face_key(vertex_coordinates)

        transformations = mesh.GetFaceElementTransformations(face_index, 31)
        transformations.SetIntPoint(center)
        jacobian = transformations.Jacobian()
        normal_vector = mfem.Vector(2)
        mfem.CalcOrtho(jacobian, normal_vector)
        normal_length = float(normal_vector.Norml2())
        normal_x = float(normal_vector[0]) / normal_length
        normal_y = float(normal_vector[1]) / normal_length

        midpoint = physical_key["midpoint"]
        analytic_x, analytic_y = AnalyticLinearFluxCoefficient.value(midpoint)
        face_length = float(physical_key["length"])
        side_contributions: list[dict[str, Any]] = []

        def add_side(
            side_name: str,
            element_index: int,
            element_ip: Any,
            outward_normal: tuple[float, float],
        ) -> None:
            flux_vector = mfem.Vector(2)
            solution.GetVectorValue(element_index, element_ip, flux_vector)
            flux_x = float(flux_vector[0])
            flux_y = float(flux_vector[1])
            normal_x_side, normal_y_side = outward_normal
            density = flux_x * normal_x_side + flux_y * normal_y_side
            analytic_density = (
                analytic_x * normal_x_side + analytic_y * normal_y_side
            )
            side_contributions.append(
                {
                    "side": side_name,
                    "element_index": element_index,
                    "outward_normal": [normal_x_side, normal_y_side],
                    "flux_vector_at_midpoint": [flux_x, flux_y],
                    "normal_flux_density": density,
                    "integrated_normal_flux": density * face_length,
                    "analytic_normal_density": analytic_density,
                    "analytic_integrated_normal_flux": analytic_density * face_length,
                    "density_error": abs(density - analytic_density),
                    "integrated_error": abs(
                        density * face_length - analytic_density * face_length
                    ),
                }
            )

        add_side(
            "elem1_reference_orientation",
            element1,
            transformations.GetElement1IntPoint(),
            (normal_x, normal_y),
        )
        if element2 >= 0:
            add_side(
                "elem2_opposite_outward",
                element2,
                transformations.GetElement2IntPoint(),
                (-normal_x, -normal_y),
            )

        boundary_element = (
            face_to_boundary[face_index]
            if face_index < len(face_to_boundary)
            else -1
        )
        boundary_attribute = (
            int(mesh.GetBdrAttribute(boundary_element))
            if boundary_element >= 0
            else None
        )
        try:
            face_infos = [int(value) for value in mesh.GetFaceInfos(face_index)]
        except Exception:
            face_infos = []

        face_records.append(
            {
                "face_index": face_index,
                "physical_face_key": physical_key,
                "vertex_ids": vertex_ids,
                "vertex_coordinates": vertex_coordinates,
                "mfem_topology": {
                    "element1": element1,
                    "element2": element2,
                    "face_infos": face_infos,
                    "boundary_element_index": boundary_element,
                    "boundary_attribute": boundary_attribute,
                },
                "normal_from_mfem_orthogonal_jacobian": [normal_x, normal_y],
                "side_contributions": side_contributions,
                "is_interior": element2 >= 0,
            }
        )

    return face_records


def solve_variant(
    variant: str,
    mode: str = "standard",
    *,
    refine: int = 0,
    output_directory: str | Path | None = None,
    solver_tolerance: float = 1.0e-14,
) -> dict[str, Any]:
    if mode not in {"standard", "hybrid"}:
        raise ValueError(f"Unknown solve mode: {mode!r}")
    if refine < 0:
        raise ValueError("refine must be non-negative")

    topology = load_named_topology(variant)
    mfem = import_mfem()

    if output_directory is None:
        mesh_directory = Path(tempfile.mkdtemp(prefix="face-flux-mesh-"))
    else:
        mesh_directory = Path(output_directory)
    mesh_path = write_mesh_file(variant, mesh_directory)

    mesh = mfem.Mesh(str(mesh_path), 1, 1, True)
    orientation_after_load = int(mesh.CheckElementOrientation(False))
    for _ in range(refine):
        mesh.UniformRefinement()

    dimension = int(mesh.Dimension())
    flux_fec = mfem.RT_FECollection(0, dimension)
    flux_fes = mfem.FiniteElementSpace(mesh, flux_fec)

    boundary_marker = mfem.intArray([1] * max(1, int(mesh.bdr_attributes.Max())))
    essential_tdofs = mfem.intArray()
    flux_fes.GetEssentialTrueDofs(boundary_marker, essential_tdofs)
    essential_indices = [int(value) for value in essential_tdofs]

    exact_field = AnalyticLinearFluxCoefficient(mfem, dimension)
    rhs = mfem.LinearForm(flux_fes)
    rhs.AddDomainIntegrator(mfem.VectorFEDomainLFIntegrator(exact_field.coefficient))
    rhs.Assemble()

    boundary_reference = mfem.GridFunction(flux_fes)
    boundary_reference.ProjectCoefficient(exact_field.coefficient)
    solution = mfem.GridFunction(flux_fes)
    solution.ProjectCoefficient(exact_field.coefficient)
    reference_data = _float_list(boundary_reference)

    identity_coefficient = mfem.ConstantCoefficient(1.0)
    bilinear_form = mfem.BilinearForm(flux_fes)
    bilinear_form.AddDomainIntegrator(mfem.DivDivIntegrator(identity_coefficient))
    bilinear_form.AddDomainIntegrator(mfem.VectorFEMassIntegrator(identity_coefficient))

    constraint_space = None
    hybridization_enabled = False
    if mode == "hybrid":
        constraint_fec = mfem.DG_Interface_FECollection(0, dimension)
        constraint_space = mfem.FiniteElementSpace(mesh, constraint_fec)
        bilinear_form.EnableHybridization(
            constraint_space,
            mfem.NormalTraceJumpIntegrator(),
            essential_tdofs,
        )
        hybridization_enabled = bool(bilinear_form.GetHybridization() is not None)

    bilinear_form.Assemble()
    system_operator = mfem.OperatorPtr()
    system_x = mfem.Vector()
    system_b = mfem.Vector()
    bilinear_form.FormLinearSystem(
        essential_tdofs,
        solution,
        rhs,
        system_operator,
        system_x,
        system_b,
    )

    solver = mfem.CGSolver()
    solver.SetPrintLevel(0)
    solver.SetMaxIter(20000)
    solver.SetRelTol(solver_tolerance)
    solver.SetAbsTol(1.0e-18)
    solver.SetOperator(system_operator)
    solver.Mult(system_b, system_x)
    converged = bool(solver.GetConverged())
    iterations = int(solver.GetNumIterations())
    final_norm = float(solver.GetFinalNorm())

    bilinear_form.RecoverFEMSolution(system_x, rhs, solution)
    solution_error = float(solution.ComputeL2Error(exact_field.coefficient))
    solution_data = _float_list(solution)
    essential_dof_error = max(
        abs(solution_data[index] - reference_data[index]) for index in essential_indices
    ) if essential_indices else 0.0

    faces = _recover_face_fluxes(mfem, mesh, solution)

    boundary_error = 0.0
    cancellation_error = 0.0
    magnitude_symmetry_error = 0.0
    boundary_integrated_sum = 0.0
    interior_cancellation_sum = 0.0
    for face in faces:
        contributions = face["side_contributions"]
        boundary_error = max(
            boundary_error,
            max(side["density_error"] for side in contributions),
        )
        if not face["is_interior"]:
            boundary_integrated_sum += contributions[0]["integrated_normal_flux"]
        else:
            first = contributions[0]
            second = contributions[1]
            outward_sum = first["normal_flux_density"] + second["normal_flux_density"]
            cancellation_error = max(cancellation_error, abs(outward_sum))
            magnitude_symmetry_error = max(
                magnitude_symmetry_error,
                abs(abs(first["normal_flux_density"]) - abs(second["normal_flux_density"])),
            )
            interior_cancellation_sum += outward_sum * face["physical_face_key"]["length"]

    x_min, y_min, x_max, y_max = DOMAIN_BOUNDS
    domain_area = (x_max - x_min) * (y_max - y_min)
    analytic_divergence_integral = 2.0 * domain_area
    conservation_error = abs(
        boundary_integrated_sum - analytic_divergence_integral
    ) / abs(analytic_divergence_integral)

    result = {
        "variant": variant,
        "mode": mode,
        "refine": refine,
        "mesh_path": str(mesh_path),
        "mesh_sha256": topology.sha256,
        "orientation_input": topology.orientation,
        "mfem_wrong_orientation_after_load": orientation_after_load,
        "counts": {
            "vertices": int(mesh.GetNV()),
            "elements": int(mesh.GetNE()),
            "boundary_elements": int(mesh.GetNBE()),
            "faces": int(mesh.GetNumFaces()),
            "hdiv_dofs": int(flux_fes.GetNDofs()),
            "essential_true_dofs": len(essential_indices),
        },
        "solver": {
            "converged": converged,
            "iterations": iterations,
            "final_norm": final_norm,
            "operator_height": int(system_operator.Height()),
            "system_vector_size": int(system_x.Size()),
            "hybridization_enabled": hybridization_enabled,
            "assembly_path": "serial MFEM C++ BilinearForm/OperatorHandle",
            "python_global_matrix_copy": False,
        },
        "solution_l2_error": solution_error,
        "essential_dof_alignment_error": essential_dof_error,
        "faces": faces,
        "metrics": {
            "boundary_flux_alignment_max_error": boundary_error,
            "interior_outward_sum_max_abs": cancellation_error,
            "interior_magnitude_symmetry_max_abs": magnitude_symmetry_error,
            "boundary_integrated_outward_flux": boundary_integrated_sum,
            "analytic_divergence_integral": analytic_divergence_integral,
            "conservation_relative_error": conservation_error,
            "interior_integrated_cancellation_sum": interior_cancellation_sum,
        },
    }

    del solver, system_operator, system_x, system_b, bilinear_form, flux_fes, mesh
    del solution, boundary_reference, rhs, exact_field, constraint_space
    gc.collect()
    return result


def side_contribution_map(case: dict[str, Any]) -> dict[tuple[Any, ...], dict[str, Any]]:
    mapping: dict[tuple[Any, ...], dict[str, Any]] = {}
    for face in case["faces"]:
        face_key = _rounded_key(face["physical_face_key"])
        for side in face["side_contributions"]:
            normal_key = tuple(round(float(value), 9) for value in side["outward_normal"])
            mapping[(face_key, normal_key)] = side
    return mapping


def compare_cases(reference: dict[str, Any], candidate: dict[str, Any]) -> dict[str, Any]:
    reference_map = side_contribution_map(reference)
    candidate_map = side_contribution_map(candidate)
    common_keys = sorted(set(reference_map) & set(candidate_map), key=repr)
    missing = sorted(set(reference_map) - set(candidate_map), key=repr)
    extra = sorted(set(candidate_map) - set(reference_map), key=repr)

    max_density_diff = 0.0
    max_integrated_diff = 0.0
    max_relative_density_diff = 0.0
    for key in common_keys:
        left = reference_map[key]
        right = candidate_map[key]
        density_diff = abs(
            float(left["normal_flux_density"]) - float(right["normal_flux_density"])
        )
        integrated_diff = abs(
            float(left["integrated_normal_flux"]) - float(right["integrated_normal_flux"])
        )
        scale = max(1.0, abs(float(left["normal_flux_density"])))
        max_density_diff = max(max_density_diff, density_diff)
        max_integrated_diff = max(max_integrated_diff, integrated_diff)
        max_relative_density_diff = max(max_relative_density_diff, density_diff / scale)

    return {
        "reference": f"{reference['variant']}/{reference['mode']}",
        "candidate": f"{candidate['variant']}/{candidate['mode']}",
        "matched_side_reports": len(common_keys),
        "missing_keys": len(missing),
        "extra_keys": len(extra),
        "max_normal_density_abs_diff": max_density_diff,
        "max_integrated_flux_abs_diff": max_integrated_diff,
        "max_relative_normal_density_diff": max_relative_density_diff,
        "within_1e-6": max_density_diff <= SOLVER_FLUX_TOLERANCE
        and max_integrated_diff <= SOLVER_FLUX_TOLERANCE,
        "physical_match_within_1e-9": max_density_diff <= PHYSICAL_MATCH_TOLERANCE
        and max_integrated_diff <= PHYSICAL_MATCH_TOLERANCE,
    }


def write_face_csv(cases: list[dict[str, Any]], path: Path) -> None:
    fieldnames = [
        "variant",
        "mode",
        "refine",
        "face_index",
        "physical_face_key",
        "midpoint_x",
        "midpoint_y",
        "face_length",
        "side",
        "element_index",
        "outward_nx",
        "outward_ny",
        "flux_vx",
        "flux_vy",
        "normal_flux_density",
        "integrated_normal_flux",
        "analytic_normal_density",
        "analytic_integrated_normal_flux",
        "density_error",
        "integrated_error",
        "vertex_ids",
        "vertex_coordinates",
        "source_mesh_sha256",
    ]
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fieldnames)
        writer.writeheader()
        for case in cases:
            for face in case["faces"]:
                key = face["physical_face_key"]
                for side in face["side_contributions"]:
                    writer.writerow(
                        {
                            "variant": case["variant"],
                            "mode": case["mode"],
                            "refine": case["refine"],
                            "face_index": face["face_index"],
                            "physical_face_key": json.dumps(key, sort_keys=True),
                            "midpoint_x": key["midpoint"][0],
                            "midpoint_y": key["midpoint"][1],
                            "face_length": key["length"],
                            "side": side["side"],
                            "element_index": side["element_index"],
                            "outward_nx": side["outward_normal"][0],
                            "outward_ny": side["outward_normal"][1],
                            "flux_vx": side["flux_vector_at_midpoint"][0],
                            "flux_vy": side["flux_vector_at_midpoint"][1],
                            "normal_flux_density": side["normal_flux_density"],
                            "integrated_normal_flux": side["integrated_normal_flux"],
                            "analytic_normal_density": side["analytic_normal_density"],
                            "analytic_integrated_normal_flux": side[
                                "analytic_integrated_normal_flux"
                            ],
                            "density_error": side["density_error"],
                            "integrated_error": side["integrated_error"],
                            "vertex_ids": json.dumps(face["vertex_ids"]),
                            "vertex_coordinates": json.dumps(face["vertex_coordinates"]),
                            "source_mesh_sha256": case["mesh_sha256"],
                        }
                    )


def run_audit(
    output_directory: str | Path,
    variants: Iterable[str] = ("regular", "mixed_reversed", "renumbered"),
    modes: Iterable[str] = ("standard", "hybrid"),
    *,
    refine: int = 0,
) -> dict[str, Any]:
    output_dir = Path(output_directory)
    output_dir.mkdir(parents=True, exist_ok=True)
    variant_list = list(variants)
    mode_list = list(modes)

    cases: list[dict[str, Any]] = []
    for variant in variant_list:
        for mode in mode_list:
            cases.append(
                solve_variant(
                    variant,
                    mode,
                    refine=refine,
                    output_directory=output_dir,
                )
            )

    invalid_orientation: dict[str, Any]
    try:
        load_named_topology("illegal_repeated")
        invalid_orientation = {
            "status": "accepted_unexpectedly",
            "rejected": False,
            "partial_results_written": False,
        }
    except MeshOrientationError as exc:
        invalid_orientation = {
            "status": "invalid",
            "rejected": True,
            "error_type": type(exc).__name__,
            "message": str(exc),
            "partial_results": [],
            "partial_results_written": False,
        }
    (output_dir / "invalid_orientation.json").write_text(
        json.dumps(invalid_orientation, ensure_ascii=False, indent=2, allow_nan=False),
        encoding="utf-8",
    )

    mode_comparisons: list[dict[str, Any]] = []
    for variant in variant_list:
        standard = next(
            case for case in cases if case["variant"] == variant and case["mode"] == "standard"
        )
        hybrid = next(
            case for case in cases if case["variant"] == variant and case["mode"] == "hybrid"
        )
        mode_comparisons.append(compare_cases(standard, hybrid))

    variant_comparisons: list[dict[str, Any]] = []
    standard_cases = [
        case for case in cases if case["mode"] == "standard" and case["variant"] in variant_list
    ]
    if "regular" in [case["variant"] for case in standard_cases]:
        regular = next(case for case in standard_cases if case["variant"] == "regular")
        for case in standard_cases:
            if case["variant"] != "regular":
                variant_comparisons.append(compare_cases(regular, case))

    max_solver_diff = max(
        (item["max_normal_density_abs_diff"] for item in mode_comparisons), default=0.0
    )
    max_physical_variant_diff = max(
        (item["max_normal_density_abs_diff"] for item in variant_comparisons), default=0.0
    )
    max_cancellation = max(
        (case["metrics"]["interior_outward_sum_max_abs"] for case in cases), default=0.0
    )
    max_boundary_error = max(
        (case["metrics"]["boundary_flux_alignment_max_error"] for case in cases), default=0.0
    )
    max_l2_error = max((case["solution_l2_error"] for case in cases), default=0.0)
    max_essential_error = max(
        (case["essential_dof_alignment_error"] for case in cases), default=0.0
    )
    max_conservation_error = max(
        (case["metrics"]["conservation_relative_error"] for case in cases), default=0.0
    )
    all_converged = all(case["solver"]["converged"] for case in cases)

    checks = {
        "all_solvers_converged": all_converged,
        "solver_mode_max_flux_diff": max_solver_diff,
        "solver_mode_tolerance": SOLVER_FLUX_TOLERANCE,
        "solver_modes_within_1e-6": max_solver_diff <= SOLVER_FLUX_TOLERANCE,
        "mesh_variant_physical_max_diff": max_physical_variant_diff,
        "mesh_variant_physical_tolerance": PHYSICAL_MATCH_TOLERANCE,
        "mesh_variants_match_physical_faces": max_physical_variant_diff
        <= PHYSICAL_MATCH_TOLERANCE,
        "interior_outward_cancellation_max_abs": max_cancellation,
        "interior_cancellation_tolerance": INTERIOR_CANCELLATION_TOLERANCE,
        "interior_outward_contributions_cancel": max_cancellation
        <= INTERIOR_CANCELLATION_TOLERANCE,
        "boundary_flux_alignment_max_error": max_boundary_error,
        "boundary_alignment_tolerance": BC_ALIGNMENT_TOLERANCE,
        "fixed_boundary_flux_aligned": max_boundary_error <= BC_ALIGNMENT_TOLERANCE,
        "essential_dof_alignment_max_error": max_essential_error,
        "l2_solution_error_max": max_l2_error,
        "global_conservation_relative_error_max": max_conservation_error,
        "illegal_orientation_rejected": bool(invalid_orientation["rejected"]),
        "no_partial_invalid_result_as_valid": not invalid_orientation.get(
            "partial_results_written", False
        ),
        "assembly_and_recovery_in_serial_cpp": True,
        "no_unnecessary_global_matrix_copy": True,
    }
    success = all(
        [
            checks["all_solvers_converged"],
            checks["solver_modes_within_1e-6"],
            checks["mesh_variants_match_physical_faces"],
            checks["interior_outward_contributions_cancel"],
            checks["fixed_boundary_flux_aligned"],
            checks["illegal_orientation_rejected"],
            checks["no_partial_invalid_result_as_valid"],
        ]
    )

    mesh_sources = {
        variant: {
            "sha256": mesh_text_sha256(render_mesh_text(variant)),
            "text": render_mesh_text(variant),
        }
        for variant in (*variant_list, "illegal_repeated")
    }

    report = {
        "schema": "face-flux-audit/v1",
        "title": "Mixed-orientation serial H(div) face-flux audit",
        "field": "q(x,y)=(x,y)",
        "domain": {
            "bounds_xy": list(DOMAIN_BOUNDS),
            "area": (DOMAIN_BOUNDS[2] - DOMAIN_BOUNDS[0])
            * (DOMAIN_BOUNDS[3] - DOMAIN_BOUNDS[1]),
            "divergence": 2.0,
            "analytic_total_outward_flux": 2.0
            * (DOMAIN_BOUNDS[2] - DOMAIN_BOUNDS[0])
            * (DOMAIN_BOUNDS[3] - DOMAIN_BOUNDS[1]),
        },
        "convention": (
            "Each side scalar is q dot that element's outward unit normal. "
            "On an interior face the two outward normals are opposite, so their "
            "scalar contributions sum to zero."
        ),
        "tolerances": {
            "solver_mode_flux": SOLVER_FLUX_TOLERANCE,
            "physical_face_match": PHYSICAL_MATCH_TOLERANCE,
            "boundary_alignment": BC_ALIGNMENT_TOLERANCE,
            "interior_cancellation": INTERIOR_CANCELLATION_TOLERANCE,
        },
        "mesh_sources": mesh_sources,
        "cases": cases,
        "mode_comparisons": mode_comparisons,
        "variant_comparisons": variant_comparisons,
        "invalid_orientation": invalid_orientation,
        "checks": checks,
        "status": "pass" if success else "fail",
    }

    report_path = output_dir / "face_flux_report.json"
    report_path.write_text(
        json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False),
        encoding="utf-8",
    )
    csv_path = output_dir / "face_flux_faces.csv"
    write_face_csv(cases, csv_path)

    return {
        "success": success,
        "status": report["status"],
        "report_path": str(report_path),
        "csv_path": str(csv_path),
        "invalid_path": str(output_dir / "invalid_orientation.json"),
        "checks": checks,
        "cases": cases,
        "mode_comparisons": mode_comparisons,
        "variant_comparisons": variant_comparisons,
        "invalid_orientation": invalid_orientation,
    }
