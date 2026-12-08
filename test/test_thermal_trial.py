"""Acceptance tests for the observable trial/accept thermal entry.

These tests run against the serial PyMFEM build in the verification guest
(the prebuilt mfem 4.10.0.3 bindings are overlaid onto this checkout, exactly
as in the packaged guest run).  They cover:

* the pure-Python trial/event/trajectory contract (rejected trial never enters
  the formal trajectory; the duplicated time point is observable);
* one rejected coarse trial followed by the safe schedule matching a reference
  that never attempted the coarse step (profiles, times, heat, step-end times);
* heat conservation / adiabatic boundary compatibility;
* final temperature within 1e-3 of a higher-order/smaller-step reference;
* exactly one solve per interval on the constant-property normal path;
* bounded active-trial state after multiple rejections;
* the end-to-end ``examples/thermal_hotspot_trial.py --quick`` sample;
* the C++ ASan lifetime harness (opt-in via THERMAL_RUN_ASAN=1).
"""

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import numpy as np
import pytest

REPO = Path(__file__).resolve().parents[1]
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))

from mfem.trial_trace import CandidateMetrics, TrialTrace, compare_profiles
from mfem.thermal_trial import (
    ThermalConfig,
    TrialStepper,
    project_profile_to,
    run_high_precision_reference,
)


def quick_config(**overrides):
    """Fast calibrated configuration (same physics/margins as --quick)."""
    cfg = ThermalConfig(
        mesh_file=None,
        mesh_nx=12,
        mesh_ny=12,
        order=2,
        t_final=0.02,
        dt_safe=0.001,
        dt_big=0.01,
        adaptive_start_dt=0.03,
        spot_radius=0.12,
        t_ambient=1.0,
        t_hot=3.0,
        k_lo=0.25,
        k_hi=1.80,
        k_transition_t=1.75,
        k_width=0.06,
        max_coeff_jump=0.85,
        max_peak_change=0.40,
        boundary_tol=0.02,
        retain_profiles=True,
    )
    for key, value in overrides.items():
        setattr(cfg, key, value)
    return cfg


def run_guided_and_reference(cfg):
    guided_trace = TrialTrace(run_id="guided", retain_profiles=True)
    guided = TrialStepper(cfg, trace=guided_trace, verbose=False)
    guided.run(forced_first_dt=cfg.dt_big)

    ref_cfg = cfg.with_overrides(dt_big=None)
    ref_trace = TrialTrace(run_id="reference", retain_profiles=True)
    reference = TrialStepper(ref_cfg, trace=ref_trace, verbose=False)
    reference.run()
    return guided, guided_trace, reference, ref_trace


# ---------------------------------------------------------------------------
# Pure bookkeeping contract (no numerical backend beyond the trace module)
# ---------------------------------------------------------------------------

def test_trace_records_rejection_and_excludes_it_from_trajectory(tmp_path):
    trace = TrialTrace(run_id="unit", retain_profiles=True)
    trace.record_initial(0.0, 1.0, profile=[1.0, 1.0], t_min=1.0, t_max=1.0)

    # A failed coarse trial targeting t = 0.02.
    with trace.trial(0.0, 0.02, attempt=1) as handle:
        handle.set_metrics(CandidateMetrics(t=0.02, dt=0.02, heat=0.9,
                                            t_min=-0.1, t_max=4.0,
                                            coefficient_jump=0.99))
        handle.reject("front jump")

    # The safe grid reaches the same time 0.02 via twenty 0.001 steps.
    for i in range(1, 21):
        t = i * 0.001
        with trace.trial(t - 0.001, 0.001, attempt=1) as handle:
            handle.set_metrics(CandidateMetrics(t=t, dt=0.001, heat=1.0,
                                                t_min=1.0, t_max=2.0))
            handle.accept(profile=[1.0 + 1e-6 * i, 1.0])

    assert trace.rejected_count == 1
    assert trace.accepted_count == 20
    assert len(trace.trajectory) == 21  # initial + 20 accepted
    assert trace.time_is_monotonic()
    assert trace.trajectory_excludes_rejected()

    visits = trace.duplicate_time_visits()
    assert len(visits) == 1
    assert visits[0]["t"] == pytest.approx(0.02)
    assert visits[0]["rejected_reason"] == "front jump"
    assert visits[0]["accepted_index"] == 20

    summary = trace.summary()
    assert summary["peak_active_trials"] == 1
    assert summary["active_trials_now"] == 0
    trace.write_json(tmp_path / "trace.json")
    loaded = json.loads((tmp_path / "trace.json").read_text(encoding="utf-8"))
    assert loaded["summary"]["rejected_count"] == 1
    assert len(loaded["events"]) == 22  # initial + rejected + 20 accepted


# ---------------------------------------------------------------------------
# End-to-end serial thermal behavior
# ---------------------------------------------------------------------------

def test_one_rejection_recovers_to_match_reference():
    cfg = quick_config()
    guided, guided_trace, reference, ref_trace = run_guided_and_reference(cfg)

    assert guided_trace.rejected_count == 1
    rejected = guided_trace.rejected_events()[0]
    assert rejected.t_start == pytest.approx(0.0)
    assert rejected.dt == pytest.approx(cfg.dt_big)
    assert rejected.t_end == pytest.approx(cfg.dt_big)
    assert "front" in (rejected.reason or "")

    visits = [d for d in guided_trace.duplicate_time_visits()
              if abs(d["t"] - cfg.dt_big) < 1e-9]
    assert len(visits) == 1
    assert visits[0]["accepted_index"] == int(round(cfg.dt_big / cfg.dt_safe))

    assert guided_trace.trajectory_excludes_rejected()
    assert guided_trace.time_is_monotonic()

    assert np.allclose(guided_trace.accepted_times(),
                       ref_trace.accepted_times(), atol=1e-12)
    final_error = compare_profiles(reference.final_profile(),
                                    guided.final_profile())
    assert final_error["relative_l2"] < 1e-10
    assert final_error["max_abs"] < 1e-9

    guided_profiles = np.asarray([p.profile for p in guided_trace.trajectory])
    ref_profiles = np.asarray([p.profile for p in ref_trace.trajectory])
    assert guided_profiles.shape == ref_profiles.shape
    assert np.max(np.abs(guided_profiles - ref_profiles)) < 1e-9

    q0 = guided_trace.initial_heat
    qf = guided_trace.final_point().heat
    assert abs(qf - q0) / abs(q0) < 1.0e-6

    row_sum = guided.model.diffusion_row_sum()
    assert row_sum["relative"] < 1.0e-8

    assert abs(guided.t - cfg.t_final) < 1.0e-9
    expected_times = [i * cfg.dt_safe
                      for i in range(int(round(cfg.t_final / cfg.dt_safe)) + 1)]
    actual = [round(t, 12) for t in guided_trace.accepted_times()]
    assert len(actual) == len(expected_times)
    assert all(abs(a - b) <= 1e-9 for a, b in zip(actual, expected_times))

    boundary = np.asarray(guided.final_profile())[guided.model.boundary_dofs]
    boundary_drift = float(np.max(np.abs(boundary - cfg.t_ambient)))
    assert boundary_drift < cfg.boundary_tol


def test_final_profile_within_one_per_thousand_of_high_precision():
    cfg = quick_config()
    guided, _gt, _ref, _rt = run_guided_and_reference(cfg)
    _hp_trace, hp_model, hp_final = run_high_precision_reference(cfg, verbose=False)
    projected = project_profile_to(hp_model, hp_final, guided.model)
    error = compare_profiles(projected, guided.final_profile())
    assert error["relative_l2"] <= 1.0e-3, error


def test_constant_property_normal_path_has_one_solve_per_step():
    cfg = quick_config(constant_k=0.6, t_final=0.01, dt_safe=0.002,
                       dt_big=None, max_peak_change=0.9)
    trace = TrialTrace(run_id="constant_k", retain_profiles=False)
    stepper = TrialStepper(cfg, trace=trace, verbose=False)
    stepper.run()
    intervals = len(trace.trajectory) - 1
    assert intervals == 5
    assert trace.solve_calls == intervals
    assert trace.trial_count == intervals
    assert trace.rejected_count == 0


def test_multiple_rejections_keep_active_states_bounded():
    cfg = quick_config(t_final=0.012, dt_safe=0.001,
                       adaptive_start_dt=0.03, max_attempts=12)
    trace = TrialTrace(run_id="stress", retain_profiles=False)
    stepper = TrialStepper(cfg, trace=trace, verbose=False)
    stepper.run(forced_first_dt=cfg.adaptive_start_dt, adaptive=True)

    assert trace.rejected_count >= 3
    assert trace.peak_active_trials <= 1
    assert trace.active_trials == 0
    assert len(trace.trajectory) == trace.accepted_count + 1
    assert abs(stepper.t - cfg.t_final) < 1.0e-9
    # Every rejection is observable with a reason but no retained candidate.
    assert all(event.reason for event in trace.rejected_events())


def test_sample_quick_end_to_end(tmp_path):
    out_dir = tmp_path / "thermal_out"
    env = os.environ.copy()
    proc = subprocess.run(
        [sys.executable, "-B",
         str(REPO / "examples" / "thermal_hotspot_trial.py"),
         "--quick", "--out", str(out_dir)],
        cwd=str(REPO), env=env, capture_output=True, text=True, timeout=240)
    assert proc.returncode == 0, (
        proc.stdout[-4000:] + "\n--- STDERR ---\n" + proc.stderr[-4000:])
    report_path = out_dir / "thermal_trial_report.json"
    assert report_path.is_file()
    report = json.loads(report_path.read_text(encoding="utf-8"))
    assert report["status"] == "passed"
    assert len(report["checks"]) >= 10
    for name, check in report["checks"].items():
        assert check["passed"], f"check {name} failed: {check['detail']}"
    assert (out_dir / "thermal_trajectory_guided.npz").is_file()
    assert (out_dir / "thermal_high_precision_projected.npy").is_file()


@pytest.mark.skipif(os.environ.get("THERMAL_RUN_ASAN") != "1",
                    reason="set THERMAL_RUN_ASAN=1 to build/run the C++ ASan harness")
def test_cpp_asan_lifetime_harness():
    script = REPO / "test" / "cpp" / "run_asan.sh"
    assert script.is_file()
    if shutil.which("bash") is None:
        pytest.skip("bash not available")
    proc = subprocess.run(["bash", str(script)], cwd=str(REPO),
                          capture_output=True, text=True, timeout=900,
                          env=os.environ.copy())
    assert proc.returncode == 0, proc.stdout[-5000:] + proc.stderr[-5000:]
    assert "ASAN_TRIAL_LIFETIME_OK" in proc.stdout


if __name__ == "__main__":
    raise SystemExit(pytest.main([__file__, "-v", "-s"]))
