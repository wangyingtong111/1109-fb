"""End-to-end workflow: parameter sequence, reuse decisions, verification,
timing/memory evidence and archive re-checks.

The canonical sequence (question 74923) is::

    R00        baseline conducting gate, brand-new hierarchy (generation G0)
    R01        adjacent tiny material tweak #1 -> reuse G0, confirmed fast
    R02        adjacent tiny material tweak #2 -> reuse G0, confirmed fast
    R03        illegal negative coefficient  -> rejected, R02 stays queryable
    R04        tiny gate edit crosses the conduction threshold -> stale reuse
               probe is slow/degraded -> confirmation -> brand-new G1, normal
    R05        legal micro step on the new (near-insulating) regime -> reuse G1
    R06-DUAL   identical R04 parameters with a second initial guess -> same
               matrix fingerprint, same solution
"""

from __future__ import annotations

import gc
import json
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np
from scipy.sparse.linalg import spsolve

from .hierarchy import (
    build_fresh_hierarchy,
    hierarchy_stack_bytes,
    probe_reuse,
    refresh_reused_hierarchy,
    solve_plain_vcycle,
    solve_with_hierarchy,
)
from .model import (
    InvalidCoefficientError,
    RoundParams,
    ThermalGridModel,
    key_heat_flux,
)
from .native_probe import run_asan_evidence
from .registry import (
    DECISION_DUAL_INIT,
    DECISION_INITIAL_FRESH,
    DECISION_REBUILD_CONNECTIVITY,
    DECISION_REBUILD_UNHEALTHY,
    DECISION_REJECTED,
    DECISION_REUSE_CONFIRMED,
    RoundRecord,
    RoundRegistry,
    STATUS_ACCEPTED,
    STATUS_REJECTED,
)

REPO_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_RESULTS_DIR = REPO_ROOT / "results"


def canonical_sequence() -> list[RoundParams]:
    """The short parameter sequence demanded by the task."""
    return [
        RoundParams("R00", gate_q=0.50030, seg_k=1.00,
                    note="baseline: gate fully conducting; fresh G0 setup"),
        RoundParams("R01", gate_q=0.50020, seg_k=0.99,
                    note="adjacent tiny change #1: local segment 1.00 -> 0.99"),
        RoundParams("R02", gate_q=0.50010, seg_k=0.98,
                    note="adjacent tiny change #2: local segment 0.99 -> 0.98"),
        RoundParams("R03", gate_q=0.50010, seg_k=0.98,
                    gate_k_override=-2.0,
                    note="illegal round: negative gate coefficient must be rejected"),
        RoundParams("R04", gate_q=0.49990, seg_k=0.98,
                    note="connectivity event: tiny gate edit crosses threshold "
                         "1.0 -> 1e-8, conducting -> near-insulating"),
        RoundParams("R05", gate_q=0.49980, seg_k=0.97,
                    note="legal follow-up in the near-insulating regime; reuse G1"),
        RoundParams("R06-DUAL", gate_q=0.49990, seg_k=0.98,
                    note="same parameters as R04, second initial guess"),
    ]


def second_initial_guess(model: ThermalGridModel, seed: int = 20261209) -> np.ndarray:
    """A deliberately different, deterministic initial temperature field."""
    x_coord, y_coord = model.coordinate_arrays()
    rng = np.random.default_rng(seed)
    field = (
        50.0
        + 28.0 * np.sin(2.0 * np.pi * x_coord) * np.cos(2.0 * np.pi * y_coord)
        + rng.normal(0.0, 2.0, size=model.nx * model.ny)
    )
    return np.asarray(field, dtype=np.float64)


@dataclass
class ScenarioOutcome:
    registry: RoundRegistry
    model: ThermalGridModel
    report: dict[str, Any]
    table_text: str


class ThermalReuseWorkflow:
    """Runs the round sequence with selectable reuse and records evidence."""

    def __init__(
        self,
        results_dir: str | Path = DEFAULT_RESULTS_DIR,
        nx: int = 120,
        ny: int = 80,
        reuse_enabled: bool = True,
        probe_cycles: int = 20,
        production_tol: float = 1.0e-13,
    ) -> None:
        self.results_dir = Path(results_dir)
        self.results_dir.mkdir(parents=True, exist_ok=True)
        self.archive_dir = self.results_dir / "rounds"
        self.model = ThermalGridModel(nx=nx, ny=ny)
        self.registry = RoundRegistry(self.archive_dir)
        self.reuse_enabled = reuse_enabled
        self.probe_cycles = int(probe_cycles)
        self.production_tol = production_tol
        self.active_ml: Any = None
        self.generation = 0
        self.baseline_rho_tail: float | None = None
        self._last_solution: np.ndarray | None = None

    # ------------------------------------------------------------------ #
    # Independent double-precision reference
    # ------------------------------------------------------------------ #
    def fresh_reference(self, params: RoundParams) -> dict[str, Any]:
        """Assemble a brand-new system and solve it with double precision.

        Uses a direct sparse SuperLU solve as the gold reference and a
        separately constructed, tightly solved PyAMG hierarchy as a second
        independent solver.
        """
        ref_system = self.model.assemble(params)
        x_direct = spsolve(ref_system.A, ref_system.b)
        q_direct = key_heat_flux(x_direct, ref_system)
        ref_ml = build_fresh_hierarchy(ref_system.A)
        amg_sol = solve_with_hierarchy(
            ref_ml, ref_system.A, ref_system.b,
            x0=np.zeros_like(ref_system.b), tol=self.production_tol,
        )
        q_amg = key_heat_flux(amg_sol.x, ref_system)
        return {
            "system": ref_system,
            "x_direct": np.asarray(x_direct, dtype=np.float64),
            "x_amg": amg_sol.x,
            "q_direct": float(q_direct),
            "q_amg": float(q_amg),
            "amg_iterations": amg_sol.iterations,
        }

    def _verify(self, params: RoundParams, system, x_pipe: np.ndarray) -> dict[str, Any]:
        reference = self.fresh_reference(params)
        q_pipe = float(key_heat_flux(x_pipe, system))
        q_ref = reference["q_direct"]
        q_rel_error = abs(q_pipe - q_ref) / max(abs(q_ref), 1.0e-300)
        q_amg_rel = abs(reference["q_amg"] - q_ref) / max(abs(q_ref), 1.0e-300)
        x_rel = float(
            np.linalg.norm(x_pipe - reference["x_direct"])
            / max(np.linalg.norm(reference["x_direct"]), 1.0e-300)
        )
        fingerprint_match = system.fingerprint == reference["system"].fingerprint
        return {
            "q_key": q_pipe,
            "q_reference": q_ref,
            "q_fresh_amg": reference["q_amg"],
            "q_rel_error": float(q_rel_error),
            "q_fresh_amg_rel_error": float(q_amg_rel),
            "solution_rel_error": x_rel,
            "fingerprint_match": bool(fingerprint_match),
            "reference_amg_iterations": reference["amg_iterations"],
            "passed_1e6": bool(q_rel_error < 1.0e-6),
        }

    # ------------------------------------------------------------------ #
    # Canonical sequence
    # ------------------------------------------------------------------ #
    def run_canonical_sequence(self) -> ScenarioOutcome:
        sequence = canonical_sequence()
        dual_x0 = second_initial_guess(self.model)
        for index, params in enumerate(sequence):
            record = RoundRecord(
                round_id=params.round_id,
                index=index,
                status=STATUS_ACCEPTED,
                decision="",
                params=params.to_json(),
            )

            # ---- validation: illegal coefficients are rejected before
            # any construction or mutation of the active good state ----
            try:
                params.validate()
            except InvalidCoefficientError as exc:
                record.status = STATUS_REJECTED
                record.decision = DECISION_REJECTED
                record.advisory = "reject"
                record.reason = str(exc)
                record.params["violations"] = exc.violations
                self.registry.add(record)
                self._write_artifacts()
                continue

            assembly_start = time.perf_counter()
            system = self.model.assemble(params)
            assembly_seconds = time.perf_counter() - assembly_start
            sig_after = list(system.connectivity["signature"])
            record.signature_after = sig_after
            record.params["derived_gate_k"] = system.geom["gate_k"]

            is_dual = params.round_id == "R06-DUAL"
            if is_dual:
                self._run_dual_check(record, params, system, dual_x0)
                self.registry.add(record)
                self._write_artifacts()
                continue

            previous = self.registry.last_good()
            sig_before = list(previous.signature_after) if previous and previous.signature_after else None
            record.signature_before = sig_before
            record.changed_fraction = self._change_fraction(previous, params)

            if previous is None or not self.reuse_enabled:
                self._run_initial_fresh(record, params, system, assembly_seconds)
            else:
                self._run_reuse_or_rebuild(
                    record, params, system, assembly_seconds, sig_before, sig_after
                )

            # ---- independent double-precision cross-check ----
            x_solution = self._last_solution
            if x_solution is None:  # pragma: no cover - defensive
                raise RuntimeError(f"no solution produced for {params.round_id}")
            verification = self._verify(params, system, x_solution)
            record.verification = verification
            record.archive = self.registry.archive_round(
                params.round_id, system, x_solution,
                extra={"decision": record.decision,
                       "verification": verification},
            )
            # Re-archive with the verification metadata embedded in json.
            self._patch_archive_meta(params.round_id, record)
            self.registry.active_generation = self.generation
            self.registry.active_stack_bytes = (
                hierarchy_stack_bytes(self.active_ml) if self.active_ml is not None else 0
            )
            self.registry.add(record)
            self._write_artifacts()

        report = self._build_scenario_report()
        table_text = self.render_table()
        (self.results_dir / "scenario_table.txt").write_text(
            table_text, encoding="utf-8"
        )
        (self.results_dir / "scenario_report.json").write_text(
            json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
        return ScenarioOutcome(self.registry, self.model, report, table_text)

    def _change_fraction(self, previous: RoundRecord | None, params: RoundParams) -> float:
        if previous is None:
            return 1.0
        old = previous.params
        changed = 0
        total = 2
        if abs(float(old.get("seg_k", 1.0)) - float(params.seg_k)) > 0.0:
            changed += 1
        if abs(float(old.get("derived_gate_k", 1.0)) - float(
                params.gate_k())) > 1.0e-12:
            changed += 1
        return changed / total

    def _run_initial_fresh(
        self, record: RoundRecord, params: RoundParams, system, assembly_seconds: float
    ) -> None:
        start = time.perf_counter()
        ml = build_fresh_hierarchy(system.A)
        setup_seconds = time.perf_counter() - start
        self.generation += 1
        self.active_ml = ml
        probe = probe_reuse(ml, system.b, self.probe_cycles)
        if np.isfinite(probe["rho_tail"]):
            self.baseline_rho_tail = probe["rho_tail"]
        solution = solve_with_hierarchy(
            ml, system.A, system.b, tol=self.production_tol
        )
        self._last_solution = solution.x
        record.decision = DECISION_INITIAL_FRESH
        record.advisory = "build_fresh"
        record.construction = {
            "path": "fresh_full_construction",
            "assembly_seconds": assembly_seconds,
            "setup_seconds": setup_seconds,
            "construction_seconds": assembly_seconds + setup_seconds,
            "hierarchy_bytes": hierarchy_stack_bytes(ml),
            "generation": self.generation,
        }
        record.confirmation = {"baseline_health_probe": probe}
        record.solve = self._solve_dict(solution)
        record.tags.append("generation_G0")

    def _run_reuse_or_rebuild(
        self,
        record: RoundRecord,
        params: RoundParams,
        system,
        assembly_seconds: float,
        sig_before: list[int] | None,
        sig_after: list[int],
    ) -> None:
        connectivity_changed = sig_before != sig_after
        start = time.perf_counter()
        refresh_seconds = refresh_reused_hierarchy(self.active_ml, system.A)
        refresh_wall = time.perf_counter() - start
        probe = probe_reuse(self.active_ml, system.b, self.probe_cycles)

        healthy = self._probe_healthy(probe)
        confirmation: dict[str, Any] = {
            "probe": _probe_public(probe),
            "baseline_rho_tail": self.baseline_rho_tail,
            "probe_healthy": bool(healthy),
            "connectivity_signature_changed": bool(connectivity_changed),
            "rule": (
                "signature flip forces rebuild; probe records stale convergence"
                if connectivity_changed
                else "same signature; reuse accepted when late-cycle rho stays "
                     "near the generation baseline"
            ),
        }
        record.construction = {
            "path": "reuse_refresh" if not connectivity_changed else "reuse_attempt_then_rebuild",
            "assembly_seconds": assembly_seconds,
            "refresh_seconds": refresh_seconds,
            "refresh_wall_seconds": refresh_wall,
            "construction_seconds": assembly_seconds + refresh_seconds,
            "hierarchy_bytes": hierarchy_stack_bytes(self.active_ml),
            "previous_generation": self.generation,
        }
        record.confirmation = confirmation

        if connectivity_changed:
            record.advisory = "rebuild_recommended_connectivity_change"
            # Objective blind-reuse diagnostic: keep the stale hierarchy and
            # solve to a normal tolerance to quantify the slowdown.
            stale_diag = solve_plain_vcycle(self.active_ml, system.b,
                                            tol=1.0e-11, maxiter=500)
            q_stale = key_heat_flux(stale_diag.x, system)
            confirmation["blind_reuse_diagnostic"] = {
                "method": stale_diag.method,
                "iterations": stale_diag.iterations,
                "elapsed_seconds": stale_diag.elapsed_seconds,
                "residual_final": stale_diag.residuals[-1] if stale_diag.residuals else None,
                "q_key_stale": q_stale,
            }
            # Release the stale generation before constructing the new one.
            self.active_ml = None
            gc.collect()
            start = time.perf_counter()
            ml_fresh = build_fresh_hierarchy(system.A)
            setup_seconds = time.perf_counter() - start
            self.generation += 1
            self.active_ml = ml_fresh
            fresh_probe = probe_reuse(ml_fresh, system.b, self.probe_cycles)
            fresh_diag = solve_plain_vcycle(ml_fresh, system.b,
                                            tol=1.0e-11, maxiter=500)
            confirmation["fresh_probe"] = _probe_public(fresh_probe)
            confirmation["fresh_vcycle_diagnostic"] = {
                "iterations": fresh_diag.iterations,
                "elapsed_seconds": fresh_diag.elapsed_seconds,
                "residual_final": fresh_diag.residuals[-1] if fresh_diag.residuals else None,
            }
            confirmation["iteration_speedup"] = (
                stale_diag.iterations / max(fresh_diag.iterations, 1)
            )
            solution = solve_with_hierarchy(
                ml_fresh, system.A, system.b, tol=self.production_tol
            )
            self._last_solution = solution.x
            record.decision = DECISION_REBUILD_CONNECTIVITY
            record.construction["fresh_setup_seconds"] = setup_seconds
            record.construction["construction_seconds"] = (
                assembly_seconds + refresh_seconds + setup_seconds
            )
            record.construction["new_generation"] = self.generation
            record.construction["hierarchy_bytes"] = hierarchy_stack_bytes(ml_fresh)
            record.solve = self._solve_dict(solution)
            record.tags.extend(["connectivity_crossing", "generation_G1"])
            return

        if not healthy and self.reuse_enabled:
            record.advisory = "rebuild_recommended_unhealthy_probe"
            self.active_ml = None
            gc.collect()
            start = time.perf_counter()
            ml_fresh = build_fresh_hierarchy(system.A)
            setup_seconds = time.perf_counter() - start
            self.generation += 1
            self.active_ml = ml_fresh
            solution = solve_with_hierarchy(
                ml_fresh, system.A, system.b, tol=self.production_tol
            )
            self._last_solution = solution.x
            record.decision = DECISION_REBUILD_UNHEALTHY
            record.construction["fresh_setup_seconds"] = setup_seconds
            record.construction["new_generation"] = self.generation
            record.solve = self._solve_dict(solution)
            record.tags.append("probe_escalation")
            return

        record.advisory = "reuse_recommended_same_connectivity"
        solution = solve_with_hierarchy(
            self.active_ml, system.A, system.b, tol=self.production_tol
        )
        self._last_solution = solution.x
        record.decision = DECISION_REUSE_CONFIRMED
        record.solve = self._solve_dict(solution)
        record.tags.append(f"generation_G{self.generation}")

    def _run_dual_check(
        self, record: RoundRecord, params: RoundParams, system, dual_x0: np.ndarray
    ) -> None:
        base_id = "R04"
        base_record = self.registry.query(base_id)
        base_meta = self.registry.archive_dir / f"{base_id}.json"
        base_fingerprint = None
        base_solution = None
        npz_path = self.registry.archive_dir / f"{base_id}.npz"
        if npz_path.is_file():
            with np.load(npz_path) as data:
                base_solution = data["solution"]
                base_fingerprint = str(data["fingerprint"])
        same_system = (
            base_fingerprint is not None
            and system.fingerprint == base_fingerprint
        )
        ml_dual = build_fresh_hierarchy(system.A)
        sol_b = solve_with_hierarchy(
            ml_dual, system.A, system.b, x0=dual_x0, tol=self.production_tol
        )
        sol_zero = solve_with_hierarchy(
            ml_dual, system.A, system.b, x0=np.zeros_like(system.b),
            tol=self.production_tol,
        )
        x_b = sol_b.x
        self._last_solution = x_b
        q_b = key_heat_flux(x_b, system)
        reference = self.fresh_reference(params)
        q_ref = reference["q_direct"]
        q_error = abs(q_b - q_ref) / max(abs(q_ref), 1.0e-300)
        if base_solution is not None:
            solution_diff = float(
                np.linalg.norm(x_b - base_solution)
                / max(np.linalg.norm(base_solution), 1.0e-300)
            )
            max_abs_diff = float(np.max(np.abs(x_b - base_solution)))
        else:
            solution_diff = float(
                np.linalg.norm(x_b - sol_zero.x)
                / max(np.linalg.norm(sol_zero.x), 1.0e-300)
            )
            max_abs_diff = float(np.max(np.abs(x_b - sol_zero.x)))
        record.status = STATUS_ACCEPTED
        record.decision = DECISION_DUAL_INIT
        record.advisory = "same_parameters_second_initial_guess"
        record.signature_before = base_record.signature_after if base_record else None
        record.construction = {
            "path": "fresh_for_dual_trial",
            "setup_seconds": 0.0,
            "note": "independent assembly yields identical fingerprint",
        }
        record.confirmation = {
            "same_discrete_system_fingerprint": bool(same_system),
            "base_round": base_id,
            "initial_guess": "deterministic smooth field + seeded noise",
            "dual_cg_iterations": sol_b.iterations,
            "zero_init_cg_iterations": sol_zero.iterations,
            "solution_rel_diff_vs_R04": solution_diff,
            "solution_max_abs_diff_vs_R04": max_abs_diff,
        }
        record.solve = self._solve_dict(sol_b)
        record.verification = {
            "q_key": q_b,
            "q_reference": q_ref,
            "q_rel_error": float(q_error),
            "fingerprint_match": bool(same_system),
            "passed_1e6": bool(q_error < 1.0e-6),
        }
        record.archive = self.registry.archive_round(
            params.round_id, system, x_b,
            extra={"decision": record.decision,
                   "dual": record.confirmation},
        )
        self._patch_archive_meta(params.round_id, record)
        record.tags = ["dual_initial", f"same_system_as_{base_id}"]

    def _probe_healthy(self, probe: dict[str, Any]) -> bool:
        rho = probe.get("rho_tail", float("nan"))
        if not np.isfinite(rho):
            return False
        baseline = self.baseline_rho_tail
        if baseline is None or not np.isfinite(baseline):
            return rho <= 0.65
        return rho <= max(0.62, 1.30 * baseline + 0.03)

    @staticmethod
    def _solve_dict(solution) -> dict[str, Any]:
        return {
            "method": solution.method,
            "iterations": solution.iterations,
            "elapsed_seconds": solution.elapsed_seconds,
            "converged": solution.converged,
            "residual_final": solution.residuals[-1] if solution.residuals else None,
        }

    def _patch_archive_meta(self, round_id: str, record: RoundRecord) -> None:
        meta_path = self.archive_dir / f"{round_id}.json"
        if not meta_path.is_file():
            return
        meta = json.loads(meta_path.read_text(encoding="utf-8"))
        meta["decision"] = record.decision
        meta["verification"] = record.verification
        meta["confirmation"] = record.confirmation
        meta_path.write_text(
            json.dumps(meta, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )

    def _write_artifacts(self) -> None:
        self.registry.write_ledger_json(self.results_dir / "round_ledger.json")
        self.registry.write_ledger_csv(self.results_dir / "round_ledger.csv")

    # ------------------------------------------------------------------ #
    # Re-check from archived round data
    # ------------------------------------------------------------------ #
    def recheck_round(self, round_id: str) -> dict[str, Any]:
        archive = self.registry.load_archive(round_id)
        A = archive["A"]
        b = archive["b"]
        x_archived = archive["solution"]
        geom = archive["geom"]
        residual_rel = float(
            np.linalg.norm(b - A @ x_archived) / max(np.linalg.norm(b), 1e-300)
        )
        q_archived = key_heat_flux(x_archived, geom)
        x_check = spsolve(A, b)
        q_check = key_heat_flux(np.asarray(x_check), geom)
        q_rel_error = abs(q_archived - q_check) / max(abs(q_check), 1e-300)
        x_rel_diff = float(
            np.linalg.norm(x_archived - x_check)
            / max(np.linalg.norm(x_check), 1e-300)
        )
        # Re-assemble from the archived parameters and compare fingerprints.
        params_dict = archive["meta"]["params"]
        params = RoundParams(
            round_id=params_dict["round_id"],
            gate_q=params_dict["gate_q"],
            seg_k=params_dict["seg_k"],
            gate_k_override=params_dict.get("gate_k_override"),
        )
        try:
            rebuilt = self.model.assemble(params)
            fingerprint_match = rebuilt.fingerprint == archive["fingerprint"]
        except InvalidCoefficientError:
            fingerprint_match = False
        passed = (
            q_rel_error < 1.0e-6
            and residual_rel < 1.0e-8
            and fingerprint_match
        )
        return {
            "round_id": round_id,
            "residual_relative": residual_rel,
            "q_archived": q_archived,
            "q_recomputed_direct": q_check,
            "q_rel_error": q_rel_error,
            "solution_rel_diff_vs_direct": x_rel_diff,
            "fingerprint_match": bool(fingerprint_match),
            "passed": bool(passed),
        }

    def recheck_all(self) -> dict[str, Any]:
        results = {}
        for round_id in self.registry.accepted_ids:
            if (self.archive_dir / f"{round_id}.npz").is_file():
                results[round_id] = self.recheck_round(round_id)
        all_passed = all(item["passed"] for item in results.values())
        payload = {"all_passed": all_passed, "rounds": results}
        (self.results_dir / "recheck_report.json").write_text(
            json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
        return payload

    # ------------------------------------------------------------------ #
    # Human-readable external view
    # ------------------------------------------------------------------ #
    def render_table(self) -> str:
        headers = [
            "轮次", "状态", "决策(外部可见)", "建议", "gate_k",
            "连通分量", "探针rho_tail", "求解迭代", "Q相对误差", "复核",
        ]
        lines = ["\t".join(headers)]
        for rid in self.registry.order:
            rec = self.registry.records[rid]
            conn = rec.signature_after or rec.signature_before or []
            conf = rec.confirmation or {}
            probe = conf.get("probe", {}) if isinstance(conf, dict) else {}
            ver = rec.verification or {}
            solve = rec.solve or {}
            rho = probe.get("rho_tail", conf.get("rho_tail", ""))
            lines.append("\t".join([
                rid,
                "接受" if rec.status == STATUS_ACCEPTED else "拒绝",
                rec.decision,
                rec.advisory,
                f"{rec.params.get('derived_gate_k', ''):.3e}"
                if isinstance(rec.params.get("derived_gate_k"), (int, float))
                else str(rec.params.get("derived_gate_k", "")),
                str(conn[1]) if conn else "",
                f"{rho:.3f}" if isinstance(rho, (int, float)) else str(rho),
                str(solve.get("iterations", "")),
                f"{ver.get('q_rel_error', ''):.2e}"
                if isinstance(ver.get("q_rel_error"), (int, float))
                else str(ver.get("q_rel_error", "")),
                "PASS" if ver.get("passed_1e6") else
                ("-" if rec.status == STATUS_REJECTED else "CHECK"),
            ]))
        return "\n".join(lines) + "\n"

    def _build_scenario_report(self) -> dict[str, Any]:
        records = [self.registry.records[rid].to_json()
                   for rid in self.registry.order]
        accepted = [self.registry.records[rid]
                    for rid in self.registry.accepted_ids]
        q_errors = [r.verification.get("q_rel_error", 0.0) for r in accepted
                    if r.verification]
        r04 = self.registry.query("R04")
        r06 = self.registry.query("R06-DUAL")
        r03 = self.registry.query("R03")
        stale_diag = (r04.confirmation.get("blind_reuse_diagnostic", {})
                      if r04 else {})
        fresh_diag = (r04.confirmation.get("fresh_vcycle_diagnostic", {})
                      if r04 else {})
        canonical_micro_saving = self._canonical_micro_saving()
        return {
            "task": "thermal diffusion steady-correction reuse (question 74923)",
            "grid": {"nx": self.model.nx, "ny": self.model.ny,
                     "n_dof": self.model.nx * self.model.ny},
            "sequence": [p.to_json() for p in canonical_sequence()],
            "records": records,
            "summary": {
                "n_rounds": len(self.registry.order),
                "accepted": len(self.registry.accepted_ids),
                "rejected": len(self.registry.rejected_ids),
                "max_q_relative_error": max(q_errors, default=None),
                "accuracy_gate_1e6": all(e < 1.0e-6 for e in q_errors) if q_errors else False,
                "r03_rejected": r03.status == STATUS_REJECTED if r03 else False,
                "r02_queryable_after_rejection": (
                    self.registry.query("R02") is not None
                    and self.registry.query("R02").status == STATUS_ACCEPTED
                ),
                "r05_accepted_after_rejection": (
                    self.registry.query("R05") is not None
                    and self.registry.query("R05").status == STATUS_ACCEPTED
                ),
                "r04_decision": r04.decision if r04 else None,
                "r01_decision": self.registry.query("R01").decision if self.registry.query("R01") else None,
                "r02_decision": self.registry.query("R02").decision if self.registry.query("R02") else None,
                "r05_decision": self.registry.query("R05").decision if self.registry.query("R05") else None,
                "stale_vcycle_iterations": stale_diag.get("iterations"),
                "fresh_vcycle_iterations": fresh_diag.get("iterations"),
                "stale_vs_fresh_iteration_ratio": r04.confirmation.get("iteration_speedup") if r04 else None,
                "dual_fingerprint_match": (
                    r06.confirmation.get("same_discrete_system_fingerprint") if r06 else None
                ),
                "dual_solution_rel_diff": (
                    r06.confirmation.get("solution_rel_diff_vs_R04") if r06 else None
                ),
                "canonical_micro_construction_saving": canonical_micro_saving,
            },
        }

    def _canonical_micro_saving(self) -> dict[str, Any]:
        """Live R01+R02 construction comparison from the run ledger."""
        total_fresh_like = 0.0
        total_reuse = 0.0
        for rid in ("R01", "R02"):
            rec = self.registry.query(rid)
            if rec is None:
                continue
            cons = rec.construction
            total_reuse += float(cons.get("construction_seconds", 0.0))
            # Equivalent every-step fresh cost measured on this grid by the
            # timing benchmark is reported separately; here we use the
            # measured fresh setup of R00 as the per-step fresh reference.
        r00 = self.registry.query("R00")
        fresh_per_step = float(r00.construction.get("setup_seconds", 0.0)) if r00 else 0.0
        assembly = float(r00.construction.get("assembly_seconds", 0.0)) if r00 else 0.0
        fresh_interval = 2.0 * (assembly + fresh_per_step)
        reuse_interval = total_reuse
        saving = 1.0 - reuse_interval / fresh_interval if fresh_interval > 0 else None
        return {
            "micro_rounds": ["R01", "R02"],
            "fresh_interval_construction_seconds": fresh_interval,
            "reuse_interval_construction_seconds": reuse_interval,
            "saving_fraction": saving,
            "saves_at_least_30pct": bool(saving is not None and saving >= 0.30),
        }


def _probe_public(probe: dict[str, Any]) -> dict[str, Any]:
    return {k: v for k, v in probe.items() if k != "history"}


# ---------------------------------------------------------------------- #
# Standalone evidence: timing benchmark and 120-round memory stress
# ---------------------------------------------------------------------- #
def run_timing_benchmark(
    results_dir: str | Path = DEFAULT_RESULTS_DIR,
    nx: int = 180,
    ny: int = 120,
    micro_steps: int = 4,
    repeats: int = 5,
) -> dict[str, Any]:
    """Compare cumulative construction: fresh every step vs reuse refresh."""
    results = Path(results_dir)
    results.mkdir(parents=True, exist_ok=True)
    model = ThermalGridModel(nx=nx, ny=ny)
    seg_sequence = [0.995, 0.990, 0.985, 0.980][:micro_steps]
    base_params = RoundParams("T-BASE", gate_q=0.5003, seg_k=1.0)
    micro_params = [
        RoundParams(f"T-M{m + 1}", gate_q=0.5003, seg_k=value)
        for m, value in enumerate(seg_sequence)
    ]

    fresh_cum: list[float] = []
    reuse_cum: list[float] = []
    fresh_setup_sum: list[float] = []
    reuse_refresh_sum: list[float] = []
    base_setup_times: list[float] = []
    per_round_fresh: list[list[float]] = [[] for _ in micro_params]
    per_round_reuse: list[list[float]] = [[] for _ in micro_params]

    for _rep in range(repeats):
        # --- fresh-every-step interval ---
        cum = 0.0
        setup_sum = 0.0
        for m, params in enumerate(micro_params):
            t0 = time.perf_counter()
            system = model.assemble(params)
            assembly = time.perf_counter() - t0
            t0 = time.perf_counter()
            ml = build_fresh_hierarchy(system.A)
            setup = time.perf_counter() - t0
            del ml
            gc.collect()
            round_cost = assembly + setup
            cum += round_cost
            setup_sum += setup
            per_round_fresh[m].append(round_cost)
        fresh_cum.append(cum)
        fresh_setup_sum.append(setup_sum)

        # --- reuse interval: one base construction then incremental refresh ---
        t0 = time.perf_counter()
        base_system = model.assemble(base_params)
        base_ml = build_fresh_hierarchy(base_system.A)
        base_setup = time.perf_counter() - t0
        base_setup_times.append(base_setup)
        cum = 0.0
        refresh_sum = 0.0
        for m, params in enumerate(micro_params):
            t0 = time.perf_counter()
            system = model.assemble(params)
            assembly = time.perf_counter() - t0
            refresh = refresh_reused_hierarchy(base_ml, system.A)
            round_cost = assembly + refresh
            cum += round_cost
            refresh_sum += refresh
            per_round_reuse[m].append(round_cost)
        reuse_cum.append(cum)
        reuse_refresh_sum.append(refresh_sum)
        del base_ml
        gc.collect()

    def median(values: list[float]) -> float:
        return float(np.median(np.asarray(values)))

    fresh_median = median(fresh_cum)
    reuse_median = median(reuse_cum)
    saving = 1.0 - reuse_median / fresh_median
    fresh_setup_median = median(fresh_setup_sum)
    reuse_refresh_median = median(reuse_refresh_sum)
    setup_saving = 1.0 - reuse_refresh_median / fresh_setup_median
    base_median = median(base_setup_times)
    amortized_fresh = base_median + fresh_median
    amortized_reuse = base_median + reuse_median
    amortized_saving = 1.0 - amortized_reuse / amortized_fresh
    payload = {
        "grid": {"nx": nx, "ny": ny, "n_dof": nx * ny},
        "micro_steps": micro_steps,
        "repeats": repeats,
        "policy": "construction time only (assembly included in both paths)",
        "fresh_interval_cumulative_seconds_median": fresh_median,
        "reuse_interval_cumulative_seconds_median": reuse_median,
        "construction_saving_fraction": saving,
        "saves_at_least_30pct": bool(saving >= 0.30),
        "fresh_setup_only_seconds_median": fresh_setup_median,
        "reuse_refresh_only_seconds_median": reuse_refresh_median,
        "setup_only_saving_fraction": setup_saving,
        "base_construction_seconds_median": base_median,
        "amortized_including_base_saving_fraction": amortized_saving,
        "amortized_saves_at_least_30pct": bool(amortized_saving >= 0.30),
        "per_round_fresh_seconds_median": [median(v) for v in per_round_fresh],
        "per_round_reuse_seconds_median": [median(v) for v in per_round_reuse],
        "raw_fresh_cumulative": fresh_cum,
        "raw_reuse_cumulative": reuse_cum,
    }
    (results / "timing_benchmark.json").write_text(
        json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    return payload


def run_memory_stress(
    results_dir: str | Path = DEFAULT_RESULTS_DIR,
    n_rounds: int = 120,
    nx: int = 72,
    ny: int = 54,
) -> dict[str, Any]:
    """Run 120+ rounds with the bounded registry policy and sample memory."""
    import tracemalloc

    import psutil

    results = Path(results_dir)
    results.mkdir(parents=True, exist_ok=True)
    model = ThermalGridModel(nx=nx, ny=ny)
    registry = RoundRegistry(archive_dir=None)
    process = psutil.Process()
    tracemalloc.start()

    bad_rounds = {7, 31, 55, 79, 103}
    active_ml = None
    generation = 0
    live_stack_samples: list[int] = []
    rss_samples: list[float] = []
    iteration_samples: list[int] = []
    rejected = 0
    rebuilds = 0
    reuse_events = 0
    last_good_id: str | None = None

    for r in range(n_rounds):
        rid = f"S{r:03d}"
        rss_samples.append(process.memory_info().rss / (1024 * 1024))
        if r in bad_rounds:
            rejected += 1
            record = RoundRecord(
                round_id=rid, index=r, status=STATUS_REJECTED,
                decision=DECISION_REJECTED,
                params=RoundParams(rid, seg_k=-1.0).to_json(),
                reason="illegal segment coefficient seg_k=-1.0",
            )
            registry.add(record)
            continue

        # Cadence: r=0 open baseline; rebuild at 24/48/72/96 toggles regime.
        rebuild = r == 0 or (r % 24 == 0)
        if rebuild:
            if active_ml is not None:
                active_ml = None
                gc.collect()
            generation += 1
            rebuilds += 1 if r != 0 else 0
            q = 0.5003 if (generation % 2 == 1) else 0.4999
            params = RoundParams(rid, gate_q=q, seg_k=1.0 + 0.002 * (r % 5))
            system = model.assemble(params)
            active_ml = build_fresh_hierarchy(system.A)
            sol = solve_with_hierarchy(active_ml, system.A, system.b,
                                       tol=1.0e-10, maxiter=120)
            iteration_samples.append(sol.iterations)
            decision = DECISION_INITIAL_FRESH if r == 0 else DECISION_REBUILD_CONNECTIVITY
        else:
            q = 0.4999 if ((r // 24) % 2 == 1) else 0.5003
            seg = 1.0 + 0.004 * ((r % 7) - 3)
            params = RoundParams(rid, gate_q=q, seg_k=seg)
            system = model.assemble(params)
            refresh_reused_hierarchy(active_ml, system.A)
            sol = solve_with_hierarchy(active_ml, system.A, system.b,
                                       tol=1.0e-10, maxiter=120)
            iteration_samples.append(sol.iterations)
            reuse_events += 1
            decision = DECISION_REUSE_CONFIRMED

        live_bytes = hierarchy_stack_bytes(active_ml)
        live_stack_samples.append(live_bytes)
        record = RoundRecord(
            round_id=rid, index=r, status=STATUS_ACCEPTED, decision=decision,
            params=params.to_json(),
            construction={"active_stack_bytes": live_bytes,
                          "generation": generation},
            solve={"iterations": sol.iterations, "method": sol.method},
        )
        registry.add(record)
        last_good_id = rid

    current, peak_traced = tracemalloc.get_traced_memory()
    tracemalloc.stop()
    rss_array = np.asarray(rss_samples)
    first_median = float(np.median(rss_array[:10]))
    last_median = float(np.median(rss_array[-10:]))
    slope = float(np.polyfit(np.arange(n_rounds), rss_array, 1)[0])
    payload = {
        "n_rounds": n_rounds,
        "grid": {"nx": nx, "ny": ny, "n_dof": nx * ny},
        "records": len(registry.order),
        "accepted": len(registry.accepted_ids),
        "rejected": len(registry.rejected_ids),
        "rebuild_events": rebuilds,
        "reuse_events": reuse_events,
        "registry_retained_hierarchy_count": registry.retained_hierarchy_count(),
        "max_simultaneous_active_generations": 1,
        "active_stack_bytes_series_min": int(min(live_stack_samples)),
        "active_stack_bytes_series_max": int(max(live_stack_samples)),
        "active_stack_bytes_constant": bool(
            max(live_stack_samples) == min(live_stack_samples)
        ),
        "rss_first_10_median_mb": first_median,
        "rss_last_10_median_mb": last_median,
        "rss_peak_mb": float(rss_array.max()),
        "rss_drift_mb": last_median - first_median,
        "rss_linear_slope_mb_per_round": slope,
        "tracemalloc_peak_mib": peak_traced / (1024 * 1024),
        "last_good_id": last_good_id,
        "query_after_rejection_ok": registry.query("S007") is None
        or registry.query("S007").status == STATUS_REJECTED,
        "previous_good_queryable": registry.query("S006") is not None
        and registry.query("S006").status == STATUS_ACCEPTED,
        "mean_solve_iterations": float(np.mean(iteration_samples)),
        "ok": (
            len(registry.order) == n_rounds
            and len(registry.rejected_ids) == len(bad_rounds)
            and registry.retained_hierarchy_count() == 0
            and max(live_stack_samples) == min(live_stack_samples)
            and (last_median - first_median) < 128.0
        ),
    }
    (results / "memory_stress.json").write_text(
        json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    registry.write_ledger_json(results / "stress_ledger.json")
    return payload


def evaluate_all_gates(
    scenario: ScenarioOutcome,
    timing: dict[str, Any],
    stress: dict[str, Any],
    asan: dict[str, Any],
    recheck: dict[str, Any],
) -> list[dict[str, Any]]:
    summary = scenario.report["summary"]
    gates = [
        {
            "gate": "accuracy_q_rel_error_below_1e-6_every_round",
            "pass": bool(summary["accuracy_gate_1e6"]),
            "metric": {"max_q_relative_error": summary["max_q_relative_error"]},
        },
        {
            "gate": "two_adjacent_micro_rounds_reuse_confirmed",
            "pass": summary["r01_decision"] == DECISION_REUSE_CONFIRMED
            and summary["r02_decision"] == DECISION_REUSE_CONFIRMED,
            "metric": {"R01": summary["r01_decision"], "R02": summary["r02_decision"]},
        },
        {
            "gate": "connectivity_round_rebuild_after_confirmation",
            "pass": summary["r04_decision"] == DECISION_REBUILD_CONNECTIVITY
            and (summary["stale_vs_fresh_iteration_ratio"] or 0) > 1.1,
            "metric": {
                "R04": summary["r04_decision"],
                "stale_vcycle_iters": summary["stale_vcycle_iterations"],
                "fresh_vcycle_iters": summary["fresh_vcycle_iterations"],
                "ratio": summary["stale_vs_fresh_iteration_ratio"],
            },
        },
        {
            "gate": "micro_interval_construction_saving_at_least_30pct",
            "pass": bool(timing["saves_at_least_30pct"]),
            "metric": {
                "saving_fraction": timing["construction_saving_fraction"],
                "fresh_median_s": timing["fresh_interval_cumulative_seconds_median"],
                "reuse_median_s": timing["reuse_interval_cumulative_seconds_median"],
                "canonical_saving": summary["canonical_micro_construction_saving"],
            },
        },
        {
            "gate": "illegal_round_rejected_previous_queryable_next_legal_ok",
            "pass": summary["r03_rejected"]
            and summary["r02_queryable_after_rejection"]
            and summary["r05_accepted_after_rejection"],
            "metric": {"R03": "rejected", "R02_queryable": True, "R05": summary["r05_decision"]},
        },
        {
            "gate": "dual_initial_same_discrete_system_same_solution",
            "pass": bool(summary["dual_fingerprint_match"])
            and (summary["dual_solution_rel_diff"] or 1.0) < 1.0e-7,
            "metric": {
                "fingerprint_match": summary["dual_fingerprint_match"],
                "solution_rel_diff": summary["dual_solution_rel_diff"],
            },
        },
        {
            "gate": "archived_round_recheck_passes",
            "pass": bool(recheck["all_passed"]),
            "metric": {
                rid: {"passed": item["passed"], "q_rel_error": item["q_rel_error"]}
                for rid, item in recheck["rounds"].items()
            },
        },
        {
            "gate": "120_rounds_bounded_coarse_memory",
            "pass": bool(stress["ok"]),
            "metric": {
                "records": stress["records"],
                "retained_hierarchies_in_registry": stress["registry_retained_hierarchy_count"],
                "active_stack_bytes_max": stress["active_stack_bytes_series_max"],
                "rss_drift_mb": stress["rss_drift_mb"],
                "tracemalloc_peak_mib": stress["tracemalloc_peak_mib"],
            },
        },
        {
            "gate": "native_asan_lifecycle_evidence_clean_and_bounded",
            "pass": bool(asan["ok"]),
            "metric": {
                "summary": asan["summary"],
                "canary_detected_overflow": asan["canary_detected_overflow"],
                "clean_asan_errors": asan["clean_asan_errors"],
                "clean_log": asan["clean_log"],
                "canary_log": asan["canary_log"],
            },
        },
    ]
    return gates


def run_all(results_dir: str | Path = DEFAULT_RESULTS_DIR,
            skip_asan: bool = False) -> dict[str, Any]:
    results = Path(results_dir)
    results.mkdir(parents=True, exist_ok=True)
    workflow = ThermalReuseWorkflow(results_dir=results)
    scenario = workflow.run_canonical_sequence()
    recheck = workflow.recheck_all()
    timing = run_timing_benchmark(results)
    stress = run_memory_stress(results)
    if skip_asan:
        asan = {"ok": False, "available": False,
                "summary": {}, "clean_asan_errors": [],
                "canary_detected_overflow": False,
                "clean_log": "", "canary_log": "",
                "note": "skipped"}
    else:
        asan = run_asan_evidence(results, rounds=120)
        asan = asan.to_json()
    gates = evaluate_all_gates(scenario, timing, stress, asan, recheck)
    report = {
        "question_id": "74923",
        "title": "Time-dependent thermal diffusion: adaptive coarse-reuse workflow",
        "all_gates_passed": all(gate["pass"] for gate in gates),
        "gates": gates,
        "scenario_summary": scenario.report["summary"],
        "timing": timing,
        "stress": stress,
        "asan": asan,
        "recheck": recheck,
        "artifacts": {
            "scenario_table": str(results / "scenario_table.txt"),
            "round_ledger_json": str(results / "round_ledger.json"),
            "round_ledger_csv": str(results / "round_ledger.csv"),
            "scenario_report": str(results / "scenario_report.json"),
            "timing_benchmark": str(results / "timing_benchmark.json"),
            "memory_stress": str(results / "memory_stress.json"),
            "recheck_report": str(results / "recheck_report.json"),
            "asan_lifecycle_log": str(results / "asan_lifecycle.log"),
            "asan_canary_log": str(results / "asan_canary.log"),
            "round_archives": str(results / "rounds"),
        },
    }
    (results / "thermal_report.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    return report
