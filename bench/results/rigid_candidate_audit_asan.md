# Rigid-candidate retention audit

PyAMG `5.4.2.dev18+gd2afa8f`; Python 3.12.14; overall passed: **True**.

## Reconstruction and convergence

| scale | nodes | fine DOFs | retained coarse DOFs | max rigid recon | smoothed recon | C++ recon | rigid iters / final rel | general iters / final rel | dead-neighbor final rel |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| small | 7 | 14 | 8 | 1.709e-11 | 6.042e-12 | 0.000e+00 | 120 / 2.808e-04 | 120 / 8.263e-10 | 1.520e-06 |
| refined_one_level | 20 | 40 | 11 | 1.505e-10 | 8.268e-11 | 1.140e-17 | 120 / 4.151e-04 | 120 / 4.936e-01 | 4.937e-01 |

## Per-aggregate retention

| scale | role | nodes | rank | singular ratios | status | error |
|---|---|---:|---:|---|---|---:|
| small | degenerate | 1 | 2 | 1.00e+00, 1.00e+00 | dimension_limited | 0.00e+00 |
| small | near_degenerate | 2 | 3 | 1.00e+00, 8.00e-01, 4.47e-08 | full_candidate_rank | 2.97e-11 |
| small | regular | 4 | 3 | 1.00e+00, 3.71e-01, 1.03e-01 | full_candidate_rank | 4.92e-17 |
| small | empty_sentinel | 0 | 0 | - | empty_aggregate | 0.00e+00 |
| refined_one_level | degenerate | 1 | 2 | 1.00e+00, 1.00e+00 | dimension_limited | 0.00e+00 |
| refined_one_level | near_degenerate | 3 | 3 | 1.00e+00, 8.00e-01, 3.65e-08 | full_candidate_rank | 3.62e-10 |
| refined_one_level | regular | 9 | 3 | 1.00e+00, 3.75e-01, 8.61e-02 | full_candidate_rank | 8.38e-17 |
| refined_one_level | connector | 7 | 3 | 1.00e+00, 7.07e-01, 3.10e-01 | full_candidate_rank | 1.72e-16 |
| refined_one_level | empty_sentinel | 0 | 0 | - | empty_aggregate | 0.00e+00 |

## Invariants and invalid directions

- `small` renumbering ok=True, scaling ok=True, invalid explanation ok=True.
  - quadratic direction residual=6.547e-01; NaN selector error=RigidCandidateError.
- `refined_one_level` renumbering ok=True, scaling ok=True, invalid explanation ok=True.
  - quadratic direction residual=6.544e-01; NaN selector error=RigidCandidateError.

## Regular-grid performance

- Stock C++ median: 0.000968 s; compact selector median: 0.030122 s; ratio=31.11.
- Reconstruction error=3.529e-16; retained coarse DOFs=75 vs padded 75.

## Acceptance checks

- [PASS] small: legal rigid reconstruction < 1e-8
- [PASS] small: smoothed transfer rigid reconstruction < 1e-8
- [PASS] small: C++ fit reconstruction < 1e-8
- [PASS] small: renumbering and scaling preserve reconstruction
- [PASS] small: invalid directions are explained
- [PASS] small: rigid solve finite and no Inf/NaN
- [PASS] small: general solve finite and no Inf/NaN
- [PASS] small: dead_aggregate solve finite and no Inf/NaN
- [PASS] small: degenerate/near/regular roles retain bases
- [PASS] small: dead aggregate leaves neighbors active
- [PASS] small: storage follows retained rank and sparse pattern
- [PASS] refined_one_level: legal rigid reconstruction < 1e-8
- [PASS] refined_one_level: smoothed transfer rigid reconstruction < 1e-8
- [PASS] refined_one_level: C++ fit reconstruction < 1e-8
- [PASS] refined_one_level: renumbering and scaling preserve reconstruction
- [PASS] refined_one_level: invalid directions are explained
- [PASS] refined_one_level: rigid solve finite and no Inf/NaN
- [PASS] refined_one_level: general solve finite and no Inf/NaN
- [PASS] refined_one_level: dead_aggregate solve finite and no Inf/NaN
- [PASS] refined_one_level: degenerate/near/regular roles retain bases
- [PASS] refined_one_level: dead aggregate leaves neighbors active
- [PASS] refined_one_level: storage follows retained rank and sparse pattern
- [PASS] regular grid remains fast and accurate
