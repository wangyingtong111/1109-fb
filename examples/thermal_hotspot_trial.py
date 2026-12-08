'''
Serial PyMFEM sample: small hot spot, adiabatic outer boundary, temperature
dependent conductivity with a steep front, and observable trial/accept stepping.

The script runs five pieces and checks them against each other:

  1. guided run   : one deliberately coarse first trial (dt_big) is rejected
                    by the physical/front gate; the controller restarts from the
                    last accepted time with dt_safe and marches to t_final;
  2. reference    : the same dt_safe schedule without ever attempting the big
                    step; the guided accepted trajectory must match it;
  3. high-precision reference : higher order / smaller step on the same mesh,
                    projected to the production space for the 1e-3 profile check;
  4. constant K   : normal constant-property path must use exactly one solve
                    per interval (no fixed extra repeated solves);
  5. rejection stress : several successive coarse trials are rejected and the
                    active-state/trial gauge stays bounded.

Artifacts (default under ``thermal_trial_output/``):
  thermal_trial_report.json      full event/summary report and check results
  thermal_trajectory_guided.npz  accepted times, heat and full profiles
  thermal_trajectory_reference.npz
  thermal_high_precision.npy     high-precision profile projected to Q2 DOFs

Usage:
  python thermal_hotspot_trial.py
  python thermal_hotspot_trial.py --quick
  python thermal_hotspot_trial.py --out /tmp/thermal_out --dt-big 0.02
'''

import argparse
import json
import os
import sys
import time
from os.path import dirname, join, abspath
from typing import Any

import numpy as np

from mfem.trial_trace import TrialTrace, compare_profiles
from mfem.thermal_trial import (
    ThermalConfig,
    TrialStepper,
    run_high_precision_reference,
    project_profile_to,
)


HERE = dirname(abspath(__file__))
DEFAULT_MESH = join(HERE, "..", "data", "thermal-hotspot-quad.mesh")


def build_config(args: argparse.Namespace, quick: bool) -> ThermalConfig:
    mesh = args.mesh or DEFAULT_MESH
    if quick:
        # Fast generated mesh for pytest/subprocess checks; same calibrated
        # narrow hot-spot / steep-front / adiabatic physics and gate margins.
        return ThermalConfig(
            mesh_file=None,
            mesh_nx=12, mesh_ny=12, order=2,
            t_final=0.02, dt_safe=0.001, dt_big=0.01,
            adaptive_start_dt=0.03,
            retain_profiles=True)
    return ThermalConfig(
        mesh_file=mesh if mesh and os.path.isfile(mesh) else None,
        t_final=args.t_final, dt_safe=args.dt_safe, dt_big=args.dt_big,
        adaptive_start_dt=args.stress_dt,
        max_coeff_jump=args.max_coeff_jump,
        max_peak_change=args.max_peak_change,
        retain_profiles=True)


def save_trajectory_npz(path: str, trace: TrialTrace) -> None:
    points = trace.trajectory
    times = np.array([p.t for p in points], dtype=float)
    heat = np.array([p.heat for p in points], dtype=float)
    tmin = np.array([p.t_min for p in points], dtype=float)
    tmax = np.array([p.t_max for p in points], dtype=float)
    profiles = []
    for point in points:
        if point.profile is not None:
            profiles.append(np.asarray(point.profile, dtype=float))
        else:
            profiles.append(np.full_like(profiles[0], np.nan) if profiles
                            else np.array([]))
    np.savez_compressed(path, times=times, heat=heat, t_min=tmin, t_max=tmax,
                        profiles=np.asarray(profiles, dtype=float))


def profile_matrix(trace: TrialTrace) -> np.ndarray:
    return np.asarray([np.asarray(p.profile, dtype=float)
                       for p in trace.trajectory], dtype=float)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Thermal trial/accept serial sample")
    parser.add_argument("-m", "--mesh", default=None, help="inline quad mesh file")
    parser.add_argument("--out", default="thermal_trial_output", help="output directory")
    parser.add_argument("--quick", action="store_true",
                        help="small/fast configuration for tests")
    parser.add_argument("--t-final", type=float, default=0.04)
    parser.add_argument("--dt-safe", type=float, default=0.001)
    parser.add_argument("--dt-big", type=float, default=0.02)
    parser.add_argument("--stress-dt", type=float, default=0.04)
    parser.add_argument("--max-coeff-jump", type=float, default=0.85)
    parser.add_argument("--max-peak-change", type=float, default=0.40)
    parser.add_argument("--hp-error-tol", type=float, default=1.0e-3)
    args = parser.parse_args(argv)

    out_dir = abspath(args.out)
    os.makedirs(out_dir, exist_ok=True)
    cfg = build_config(args, args.quick)
    started = time.perf_counter()
    checks: dict[str, dict[str, Any]] = {}

    def check(name: str, ok: bool, detail: Any) -> bool:
        checks[name] = {"passed": bool(ok), "detail": detail}
        print(f"CHECK {'PASS' if ok else 'FAIL'}: {name} :: {detail}", flush=True)
        return bool(ok)

    print("=" * 78, flush=True)
    print("Thermal hot-spot trial/accept sample", flush=True)
    print("config:", json.dumps(cfg.to_dict(), indent=1, sort_keys=True), flush=True)
    print("=" * 78, flush=True)

    # 1) Guided run: one coarse trial is rejected, then the safe schedule.
    guided_trace = TrialTrace(run_id="guided", retain_profiles=True)
    guided = TrialStepper(cfg, trace=guided_trace, run_id="guided")
    guided.run(forced_first_dt=cfg.dt_big)
    guided_final = guided.final_profile()
    save_trajectory_npz(join(out_dir, "thermal_trajectory_guided.npz"), guided_trace)

    # 2) Reference run: same safe schedule, no coarse trial.
    ref_cfg = cfg.with_overrides(dt_big=None)
    ref_trace = TrialTrace(run_id="reference", retain_profiles=True)
    reference = TrialStepper(ref_cfg, trace=ref_trace, run_id="reference")
    reference.run()
    ref_final = reference.final_profile()
    save_trajectory_npz(join(out_dir, "thermal_trajectory_reference.npz"), ref_trace)

    # 3) High-precision reference (higher order + smaller step), projected to Q2.
    hp_trace, hp_model, hp_u = run_high_precision_reference(cfg)
    hp_projected = project_profile_to(hp_model, hp_u, guided.model)
    np.save(join(out_dir, "thermal_high_precision_projected.npy"), hp_projected)
    hp_error = compare_profiles(hp_projected, guided_final)

    # 4) Constant-property normal path: exactly one solve per accepted interval.
    const_cfg = cfg.with_overrides(
        constant_k=0.6, dt_big=None, t_final=min(cfg.t_final, 0.02),
        dt_safe=0.0025, spot_radius=cfg.spot_radius)
    const_trace = TrialTrace(run_id="constant_k", retain_profiles=False)
    const = TrialStepper(const_cfg, trace=const_trace, run_id="constant_k")
    const.run()
    const_intervals = len(const_trace.trajectory) - 1
    const_one_solve_each = (const_trace.solve_calls == const_intervals
                            and const_trace.rejected_count == 0
                            and const_trace.trial_count == const_intervals)

    # 5) Multiple-rejection stress with adaptive halving.
    stress_cfg = cfg.with_overrides(
        dt_big=None, t_final=min(cfg.t_final, 0.02),
        dt_safe=cfg.dt_safe, max_attempts=12)
    stress_trace = TrialTrace(run_id="rejection_stress", retain_profiles=False)
    stress = TrialStepper(stress_cfg, trace=stress_trace, run_id="rejection_stress")
    stress.run(forced_first_dt=cfg.adaptive_start_dt, adaptive=True)

    elapsed = time.perf_counter() - started

    # ------------------------------------------------------------------
    # Verification assertions / evidence
    # ------------------------------------------------------------------
    all_ok = True

    rejected = guided_trace.rejected_events()
    all_ok &= check(
        "exactly_one_rejected_big_trial",
        guided_trace.rejected_count == 1 and len(rejected) == 1,
        {"rejected_count": guided_trace.rejected_count,
         "event": rejected[0].to_dict() if rejected else None})

    dup = guided_trace.duplicate_time_visits()
    target = round(cfg.dt_big, 12)
    dup_at_big = [d for d in dup if abs(d["t"] - target) < 1e-9]
    all_ok &= check(
        "same_time_visited_twice_rejected_then_accepted",
        len(dup_at_big) == 1,
        {"dt_big": cfg.dt_big, "duplicate_visits": dup})

    all_ok &= check(
        "rejected_trial_absent_from_formal_trajectory",
        guided_trace.trajectory_excludes_rejected() and guided_trace.time_is_monotonic(),
        {"accepted_times": guided_trace.accepted_times(),
         "trajectory_excludes_rejected": guided_trace.trajectory_excludes_rejected(),
         "monotonic": guided_trace.time_is_monotonic()})

    time_match = guided_trace.accepted_times() == ref_trace.accepted_times()
    eq_final = compare_profiles(ref_final, guided_final)
    guided_mat = profile_matrix(guided_trace)
    ref_mat = profile_matrix(ref_trace)
    per_step_max = float(np.max(np.abs(guided_mat - ref_mat))) if guided_mat.shape == ref_mat.shape \
        else float("inf")
    all_ok &= check(
        "recovered_matches_no_big_trial_reference",
        time_match and eq_final["relative_l2"] < 1e-10 and per_step_max < 1e-9,
        {"accepted_times_match": time_match,
         "final_relative_l2": eq_final["relative_l2"],
         "final_max_abs": eq_final["max_abs"],
         "trajectory_max_abs": per_step_max,
         "guided_times": guided_trace.accepted_times(),
         "reference_times": ref_trace.accepted_times()})

    q0 = guided_trace.initial_heat
    qf = guided_trace.final_point().heat
    q_drift = abs(qf - q0) / max(abs(q0), 1e-30)
    row_sum = guided.model.diffusion_row_sum()
    all_ok &= check(
        "heat_accumulation_conserved_adiabatic",
        q_drift < 1e-6 and row_sum["relative"] < 1e-8,
        {"Q_initial": q0, "Q_final": qf, "relative_drift": q_drift,
         "diffusion_K_times_ones": row_sum})

    expected_times = [round(i * cfg.dt_safe, 12)
                      for i in range(int(round(cfg.t_final / cfg.dt_safe)) + 1)]
    actual_times = [round(t, 12) for t in guided_trace.accepted_times()]
    # The guided run's accepted grid is dt_safe from t=0 (the big trial is not a
    # trajectory point); allow floating rounding at the final clamp.
    times_ok = len(actual_times) == len(expected_times) and all(
        abs(a - b) <= 1e-9 for a, b in zip(actual_times, expected_times))
    all_ok &= check(
        "step_end_times_on_safe_grid",
        times_ok and abs(guided.t - cfg.t_final) < 1e-9,
        {"expected": expected_times, "actual": actual_times,
         "final_time": guided.t, "t_final": cfg.t_final})

    boundary_final = float(np.max(np.abs(guided_final[guided.model.boundary_dofs]
                                         - cfg.t_ambient))) if guided.model.boundary_dofs else float("nan")
    all_ok &= check(
        "outer_boundary_remains_adiabatic_and_untouched",
        boundary_final < cfg.boundary_tol,
        {"boundary_max_abs_T_minus_ambient": boundary_final,
         "tolerance": cfg.boundary_tol,
         "n_boundary_dofs": len(guided.model.boundary_dofs)})

    all_ok &= check(
        "final_profile_within_1e-3_of_high_precision_reference",
        hp_error["relative_l2"] <= args.hp_error_tol,
        {"relative_l2": hp_error["relative_l2"],
         "max_abs": hp_error["max_abs"],
         "tolerance": args.hp_error_tol,
         "hp_order": 3, "hp_dt_safe": cfg.dt_safe / 2.0})

    all_ok &= check(
        "constant_property_normal_path_no_extra_solves",
        const_one_solve_each,
        {"intervals": const_intervals, "solve_calls": const_trace.solve_calls,
         "trials": const_trace.trial_count, "rejected": const_trace.rejected_count})

    stress_bounded = (stress_trace.rejected_count >= 3
                      and stress_trace.peak_active_trials <= 1
                      and stress_trace.active_trials == 0
                      and abs(stress.t - stress_cfg.t_final) < 1e-9)
    all_ok &= check(
        "multiple_rejections_keep_active_states_bounded",
        stress_bounded,
        {"rejected_count": stress_trace.rejected_count,
         "reject_reasons": stress_trace.reject_reasons,
         "peak_active_trials": stress_trace.peak_active_trials,
         "active_trials_now": stress_trace.active_trials,
         "accepted_count": stress_trace.accepted_count,
         "final_time": stress.t})

    report = {
        "status": "passed" if all_ok else "failed",
        "elapsed_seconds": elapsed,
        "config": cfg.to_dict(),
        "checks": checks,
        "guided": guided_trace.to_dict(include_profiles=False),
        "reference": ref_trace.summary(),
        "high_precision": {"error_vs_production": hp_error},
        "constant_k": const_trace.summary(),
        "rejection_stress": stress_trace.summary(),
        "artifacts": {
            "guided_npz": "thermal_trajectory_guided.npz",
            "reference_npz": "thermal_trajectory_reference.npz",
            "hp_projected_npy": "thermal_high_precision_projected.npy",
        },
    }
    report_path = join(out_dir, "thermal_trial_report.json")
    with open(report_path, "w", encoding="utf-8") as handle:
        json.dump(report, handle, indent=2, default=str)
    print("=" * 78, flush=True)
    print(f"Report written to {report_path}", flush=True)
    print(f"Elapsed {elapsed:.1f}s; overall status: {report['status']}", flush=True)
    if all_ok:
        print("ALL CHECKS PASSED", flush=True)
        return 0
    print("SOME CHECKS FAILED", flush=True)
    return 1

if __name__ == "__main__":
    sys.exit(main())
