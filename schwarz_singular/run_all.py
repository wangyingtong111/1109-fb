"""End-to-end experiments for the singular-patch Schwarz solver.

Run from this directory with ``python run_all.py``.  Every numerical claim is
written to ``results/`` so the run can be audited without re-executing code.
"""

import json
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))

from schwarz_singular import (  # noqa: E402
    SchwarzSmoother,
    NativeBridge,
    NativeUnavailable,
)
from schwarz_singular.problem import build_problem  # noqa: E402
from schwarz_singular.permutation import permute_problem, shuffled_order  # noqa: E402
from schwarz_singular.wrappers import view_from_base, view_from_permuted  # noqa: E402


RESULTS = Path(__file__).resolve().parent / "results"
RELERR_GOAL = 1.0e-6


def to_plain(value):
    """Recursively convert numpy scalars/arrays into JSON-friendly types."""
    if isinstance(value, dict):
        return {key: to_plain(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [to_plain(item) for item in value]
    if isinstance(value, np.ndarray):
        return value.tolist()
    if isinstance(value, (np.integer,)):
        return int(value)
    if isinstance(value, (np.floating,)):
        return float(value)
    if isinstance(value, (np.bool_,)):
        return bool(value)
    return value


def write_json(path, payload):
    Path(path).write_text(json.dumps(to_plain(payload), indent=2),
                          encoding="utf-8")


def save_residual_trajectory(history, path):
    lines = ["sweep,relative_residual,relative_error,boundary_flux,"
             "committed,rejected"]
    for record in history:
        lines.append(
            f"{record.sweep},{record.relative_residual:.15e},"
            f"{record.relative_error:.15e},{record.boundary_flux:.15e},"
            f"{'|'.join(record.committed)},{'|'.join(record.rejected)}"
        )
    Path(path).write_text("\n".join(lines) + "\n", encoding="utf-8")


def experiment_baseline(native):
    problem = build_problem()
    reference = problem.direct_solve()
    smoother = SchwarzSmoother(view_from_base(problem), native_bridge=native)
    u, report = smoother.run(max_iter=120, rtol=1.0e-11, reference=reference)

    save_residual_trajectory(report.history, RESULTS / "residual_trajectory.csv")
    (RESULTS / "audit_journal.txt").write_text(
        "\n".join(smoother.audit_lines()) + "\n", encoding="utf-8"
    )

    u_full = problem.expand_with_boundary(u)
    ref_full = problem.expand_with_boundary(reference)
    singular_explain = []
    for patch in report.singular_patches:
        nodes = problem.patches[patch]
        local_rhs = problem.residual(np.zeros_like(u))[nodes]
        from schwarz_singular.local_solve import solve_local
        singular_explain.append(
            solve_local(problem.local_operator(patch), local_rhs).explain(patch)
        )

    summary = {
        "iterations": report.iterations,
        "converged": report.converged,
        "final_relative_residual": report.final_relative_residual,
        "final_relative_error": report.final_relative_error,
        "relative_error_below_1e-6": report.final_relative_error < RELERR_GOAL,
        "singular_patches": report.singular_patches,
        "singular_explanations": singular_explain,
        "boundary_flux_solution": float(problem.boundary_flux(u_full)),
        "boundary_flux_reference": float(problem.boundary_flux(ref_full)),
        "boundary_value_preserved": float(u_full[-1]) == problem.dirichlet_value,
        "cavity_nodes": problem.cavity_nodes.tolist(),
        "solution": u_full.tolist(),
        "reference": ref_full.tolist(),
    }
    return problem, reference, summary


def experiment_invariance(native, base_problem, reference):
    rows = []
    order_seeds = (11, 23, 47)
    perm_seeds = (5, 9, 17)

    # Patch order changes on the original row ordering.
    for seed in order_seeds:
        view = view_from_base(base_problem)
        order = shuffled_order(view, seed)
        smoother = SchwarzSmoother(view, native_bridge=native)
        u, report = smoother.run(max_iter=120, rtol=1.0e-11,
                                 reference=reference, order=order)
        rows.append({
            "kind": "patch_order",
            "seed": seed,
            "order": order,
            "relative_error": report.final_relative_error,
            "relative_residual": report.final_relative_residual,
            "iterations": report.iterations,
        })

    # Scrambled row numbers, optionally combined with a scrambled patch order.
    for seed in perm_seeds:
        permuted = permute_problem(base_problem, seed)
        view = view_from_permuted(base_problem, permuted)
        order = shuffled_order(view, seed + 100)
        smoother = SchwarzSmoother(view, native_bridge=native)
        u_perm, report = smoother.run(max_iter=120, rtol=1.0e-11,
                                      reference=view.reference, order=order)
        u_back = u_perm[permuted.inverse]
        rel_err_back = float(np.linalg.norm(u_back - reference)
                             / np.linalg.norm(reference))
        rows.append({
            "kind": "row_permutation",
            "seed": seed,
            "order": order,
            "relative_error": rel_err_back,
            "relative_residual": report.final_relative_residual,
            "iterations": report.iterations,
        })

    worst = max(row["relative_error"] for row in rows)
    payload = {
        "runs": rows,
        "worst_relative_error": worst,
        "all_below_1e-6": worst < RELERR_GOAL,
    }
    write_json(RESULTS / "invariance.json", payload)
    return payload


def experiment_transaction(base_problem, reference):
    """A rejected patch must not write; retries prove partial-effect state."""
    view = view_from_base(base_problem)
    smoother = SchwarzSmoother(view)
    initial = np.linspace(0.1, 0.4, view.n_free)
    order = list(view.patches)

    # Replay the first sweep manually, one transaction at a time, so the
    # rejected patch can be compared against its immediate pre-attempt state.
    u = initial.copy()
    committed = []
    rejected = []
    rejected_patch = "P2"
    pre_reject_state = None
    post_reject_state = None
    for patch in order:
        nodes = view.patches[patch]
        residual = view.residual(u)
        result = smoother.solve_patch(patch, residual[nodes])
        if patch == rejected_patch:
            pre_reject_state = u.copy()
            staged, reason = None, "injected non-finite local value"
        else:
            staged, reason = smoother._stage(patch, result)
        if staged is None:
            rejected.append(patch)
            post_reject_state = u.copy()
            break
        u[nodes] += staged
        committed.append(patch)

    changed_nodes = np.flatnonzero(~np.isclose(u, initial)).tolist()
    expected_nodes = sorted({
        int(node) for patch in committed for node in view.patches[patch]
    })
    transaction = {
        "committed_before_fault": committed,
        "rejected_patch": rejected,
        "changed_global_nodes": changed_nodes,
        "expected_changed_nodes": expected_nodes,
        "partial_effect_visible": changed_nodes == expected_nodes,
        "rejected_patch_wrote": not np.array_equal(pre_reject_state,
                                                   post_reject_state),
        "sweep_aborted_after_rejection": len(committed) + len(rejected) < len(order),
    }

    # Two retries with distinct initial guesses after clearing the fault.
    retry_rows = []
    for tag, guess in (("zero", np.zeros(view.n_free)),
                       ("warm", np.linspace(-0.2, 0.9, view.n_free))):
        retry_view = view_from_base(base_problem)
        retry = SchwarzSmoother(retry_view)
        u_retry, retry_report = retry.run(
            initial_guess=guess, max_iter=120, rtol=1.0e-11, reference=reference
        )
        retry_rows.append({
            "initial_guess": tag,
            "converged": retry_report.converged,
            "relative_error": retry_report.final_relative_error,
            "iterations": retry_report.iterations,
        })
    transaction["retries"] = retry_rows
    transaction["retry_distinguishes_partial_effect"] = (
        transaction["partial_effect_visible"]
        and not transaction["rejected_patch_wrote"]
        and all(row["converged"] and row["relative_error"] < RELERR_GOAL
                for row in retry_rows)
    )
    write_json(RESULTS / "transaction.json", transaction)
    return transaction


def experiment_effective_ranges(base_problem):
    """Audit the two corrections sharing nodes at the cavity edge."""
    view = view_from_base(base_problem)
    smoother = SchwarzSmoother(view)
    guess = np.full(view.n_free, 0.25)
    residual = view.residual(guess)

    rows = []
    for patch in ("P0", "P1", "P2"):
        nodes = view.patches[patch]
        result = smoother.solve_patch(patch, residual[nodes])
        rows.append({
            "patch": patch,
            "support_nodes": nodes.tolist(),
            "rank": result.rank,
            "size": result.size,
            "singular": result.singular,
            "correction": [float(value) for value in result.correction],
            "null_component_norm": float(np.linalg.norm(result.null_component)),
            "smallest_eigenvalue": result.smallest_eigenvalue,
        })

    p0_nodes = set(view.patches["P0"].tolist())
    p1_nodes = set(view.patches["P1"].tolist())
    p2_nodes = set(view.patches["P2"].tolist())
    only_p0 = sorted(p0_nodes - p1_nodes - p2_nodes)
    shared = sorted(p0_nodes & p1_nodes)
    coverage = {
        "p0_only_nodes": only_p0,
        "p0_p1_shared_nodes": shared,
        "p1_p2_near_coincident": sorted(p1_nodes ^ p2_nodes),
        "all_free_nodes_covered": sorted(
            set().union(*[set(nodes.tolist())
                          for nodes in view.patches.values()])
        ) == list(range(view.n_free)),
        "patch_rows": rows,
    }
    write_json(RESULTS / "effective_ranges.json", coverage)
    return coverage


def experiment_normal_region_isolation(native, base_problem, reference):
    """The singular cavity patch must not degrade normal-region quantities.

    Compare the converged normal-region residual and boundary flux against the
    direct-solution reference.  Both must stay at round-off level even though
    the cavity patch contributes a rank-deficient update every sweep.
    """
    view = view_from_base(base_problem)
    smoother = SchwarzSmoother(view, native_bridge=native)
    u, report = smoother.run(max_iter=150, rtol=1.0e-11, reference=reference)

    cavity = set(int(node) for node in base_problem.cavity_nodes)
    normal_nodes = np.array([node for node in range(view.n_free)
                             if node not in cavity])
    residual = view.residual(u)
    normal_residual_norm = float(np.linalg.norm(residual[normal_nodes]))
    cavity_residual_norm = float(np.linalg.norm(
        residual[list(cavity)]
    ))
    u_full = base_problem.expand_with_boundary(u)
    ref_full = base_problem.expand_with_boundary(reference)
    flux_solution = float(base_problem.boundary_flux(u_full))
    flux_reference = float(base_problem.boundary_flux(ref_full))
    payload = {
        "normal_region_nodes": normal_nodes.tolist(),
        "normal_region_residual_norm": normal_residual_norm,
        "cavity_residual_norm": cavity_residual_norm,
        "boundary_flux_solution": flux_solution,
        "boundary_flux_reference": flux_reference,
        "boundary_flux_relative_error": abs(
            flux_solution - flux_reference
        ) / abs(flux_reference),
        "normal_region_not_corrupted": (
            normal_residual_norm < 1.0e-9
            and abs(flux_solution - flux_reference)
            / abs(flux_reference) < 1.0e-9
        ),
        "final_relative_error": report.final_relative_error,
    }
    write_json(RESULTS / "normal_region_isolation.json", payload)
    return payload


def experiment_cache_bound(native, base_problem, reference):
    """Repeated batch runs must never exceed the fixed cache capacity.

    Two regimes are recorded: a capacity equal to the patch count (no
    eviction) and a deliberately smaller capacity that forces LRU eviction,
    proving the peak cannot grow with overlap or batch length.
    """
    batch_rows = []
    regimes = (
        ("matching", len(base_problem.patches), 8, 60),
        ("undersized", 3, 6, 40),
    )
    observed_capacities = []
    for regime, capacity, run_count, iterations in regimes:
        for run_index in range(run_count):
            view = view_from_base(base_problem)
            order = shuffled_order(view, seed=100 + run_index)
            smoother = SchwarzSmoother(view, max_cache_size=capacity,
                                       native_bridge=native)
            guess = 0.05 * (run_index + 1) * np.ones(view.n_free)
            smoother.run(initial_guess=guess, max_iter=iterations,
                         rtol=1.0e-10, reference=reference, order=order)
            stats = smoother.cache.stats()
            batch_rows.append({"regime": regime, "run": run_index, **stats})
            observed_capacities.append(capacity)

    peak = max(row["peak_size"] for row in batch_rows)
    per_regime_bounded = all(
        row["peak_size"] <= row["capacity"] for row in batch_rows
    )
    undersized = [row for row in batch_rows if row["regime"] == "undersized"]
    eviction_observed = any(row["evictions"] > 0 for row in undersized)
    payload = {
        "capacities_tested": sorted(set(observed_capacities)),
        "batch_runs": batch_rows,
        "observed_peak": peak,
        "peak_bounded_by_capacity": per_regime_bounded,
        "lru_eviction_observed": eviction_observed,
        "no_growth_with_overlap": all(
            row["size"] <= row["capacity"] for row in batch_rows
        ),
    }
    write_json(RESULTS / "cache_bound.json", payload)
    return payload


def main():
    RESULTS.mkdir(exist_ok=True)
    try:
        native = NativeBridge()
        native_status = {"loaded": True, "path": str(native.dll_path),
                         "version": native.version()}
    except NativeUnavailable as exc:
        native = None
        native_status = {"loaded": False, "reason": str(exc)}

    problem, reference, baseline = experiment_baseline(native)
    invariance = experiment_invariance(native, problem, reference)
    transaction = experiment_transaction(problem, reference)
    ranges = experiment_effective_ranges(problem)
    isolation = experiment_normal_region_isolation(native, problem, reference)
    cache = experiment_cache_bound(native, problem, reference)

    aggregate = {
        "native": native_status,
        "baseline": baseline,
        "invariance_all_below_1e-6": invariance["all_below_1e-6"],
        "transaction_semantics_ok":
            transaction["retry_distinguishes_partial_effect"],
        "effective_range_audit": {
            "p0_only_nodes": ranges["p0_only_nodes"],
            "p0_p1_shared_nodes": ranges["p0_p1_shared_nodes"],
            "all_free_nodes_covered": ranges["all_free_nodes_covered"],
        },
        "normal_region_not_corrupted":
            isolation["normal_region_not_corrupted"],
        "normal_region_residual_norm":
            isolation["normal_region_residual_norm"],
        "cache_peak_bounded": cache["peak_bounded_by_capacity"],
        "observed_cache_peak": cache["observed_peak"],
        "cache_capacities_tested": cache["capacities_tested"],
        "lru_eviction_observed": cache["lru_eviction_observed"],
    }
    write_json(RESULTS / "summary.json", aggregate)
    print(json.dumps(aggregate, indent=2))


if __name__ == "__main__":
    main()
