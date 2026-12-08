# Thermal trial/accept sample (serial PyMFEM)

`examples/thermal_hotspot_trial.py` is a serial heat-conduction sample with a
small Gaussian hot spot and an adiabatic outer boundary (no essential DOFs; the
natural zero-flux condition is the boundary condition).  The conductivity is
temperature dependent with a steep transition at the heating front
(`k(T) = k_lo + (k_hi-k_lo)*sigmoid((T-Tf)/w)`).

It demonstrates the trial/accepted-solution contract required for rapidly
changing front coefficients:

- Every step is solved on a **private candidate vector** copied from the last
  accepted state.  The accepted vector and accepted time are untouched until
  the candidate passes the gate.
- A candidate is rejected when it is non-finite, violates the physical
  temperature envelope, perturbs the adiabatic boundary beyond a sanity bound,
  crosses too much of the conductivity contrast in one step, or changes the
  peak by more than the configured fraction of the hot range.
- Rejected trials are kept in the observable event log (`kind="rejected"`) but
  never appended to the formal trajectory.  The controller restarts from the
  previous accepted time with the safe step.
- Each accepted trajectory point records the time, the full temperature
  profile and the heat content `Q = ∫ T dΩ` computed from the **same** vector,
  so temperature and heat at a time always correspond.

In the default run the first coarse trial uses `--dt-big 0.02` from `t=0` and
is rejected (the front coefficient jumps by ~0.99 of the contrast).  The safe
grid (`--dt-safe 0.001`) later reaches the same time `t=0.02` as an accepted
point (trajectory index 20).  The run therefore visits `t=0.02` twice: the
first visit is the failed trial and is absent from the formal trajectory; the
second is the accepted grid point.

## Runs performed by the script

1. `guided` — one rejected coarse trial followed by the safe schedule.
2. `reference` — the same safe schedule with no coarse trial; the guided
   accepted trajectory matches it to machine precision (relative L2 and
   per-DOF max difference `0.0` in the verified configuration).
3. `high_precision` — order-3 / half-step reference on the same mesh, projected
   to the production Q2 space; final relative L2 error is about `1e-4`, below
   the required `1e-3`.
4. `constant_k` — constant-property normal path: exactly one ODE solve per
   interval (`solve_calls == intervals`, zero rejections); no fixed extra
   repeated solves.
5. `rejection_stress` — adaptive halving after several coarse rejections; the
   peak number of concurrent trials is `1` and no rejected candidate/profile is
   retained.

The script writes `thermal_trial_output/thermal_trial_report.json` (full event
log, summaries and per-check results), `thermal_trajectory_guided.npz`,
`thermal_trajectory_reference.npz` and `thermal_high_precision_projected.npy`.
It prints `ALL CHECKS PASSED` and exits non-zero if any check fails.

## Commands

```bash
# Full calibrated sample (about a minute in the emulated verification guest)
python3 -B examples/thermal_hotspot_trial.py

# Fast configuration used by the pytest suite
python3 -B examples/thermal_hotspot_trial.py --quick --out /tmp/thermal_out

# Python acceptance tests (run inside the prepared mfem guest with the
# prebuilt bindings overlaid onto this checkout)
PYTHONPATH=$PWD:$HOME/gsb-wheels python3 -B -m pytest test/test_thermal_trial.py -q

# Include the C++ ASan/UBSan lifetime harness in the pytest run
THERMAL_RUN_ASAN=1 PYTHONPATH=$PWD:$HOME/gsb-wheels \
  python3 -B -m pytest test/test_thermal_trial.py -q -k cpp_asan

# Standalone C++ ASan check for temporary operator/vector release
bash test/cpp/run_asan.sh data/thermal-hotspot-quad.mesh
```

The reusable bookkeeping lives in `mfem/trial_trace.py` (pure Python:
`TrialTrace`, `TrialHandle`, `CandidateMetrics`, `compare_profiles`) and the
PyMFEM integration in `mfem/thermal_trial.py` (`ThermalConfig`,
`ThermalModel`, `AcceptanceGate`, `TrialStepper`).
