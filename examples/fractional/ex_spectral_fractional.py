"""Coherent integer / near-integer / fractional order comparison.

Common Python entry point for the fractional-order study.  It uses one small
1-D mesh with a single boundary definition and a single set of degrees of
freedom, and compares:

* the two near-first-order points on either side (1-eps, 1+eps);
* the exact integer order alpha = 1;
* an ordinary, more distant fractional order alpha = 1/2.

A high-accuracy discrete reference is built on a substantially finer mesh
(same weak form, same forcing rule) and every comparable solution is measured
against it at shared nodal dofs.  Each row reports the native work (CG
iterations and sparse matrix-vector products) actually spent reaching the
reported residual, so a change in solve effort is visible independently of
the residual itself.

Typical use::

    python ex_spectral_fractional.py
    python ex_spectral_fractional.py --max-iter 3
    python ex_spectral_fractional.py --max-iter 1000
    python ex_spectral_fractional.py --asan
"""
from __future__ import annotations

import argparse
import os
import sys

import numpy as np

# Allow running both as a module and directly as a script.
if __package__ in (None, ""):
    sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    from fractional.fractional_driver import FractionalStudy
else:
    from .fractional_driver import FractionalStudy


HERE = os.path.dirname(os.path.abspath(__file__))
DEFAULT_MESH = os.path.join(HERE, "..", "..", "data", "inline-segment.mesh")

# Near-integer points on both sides, the integer itself, and a distant half
# order.  A repeated ordinary fractional order is inserted mid-sequence.
DEFAULT_ORDERS = [0.5, 0.95, 0.99, 1.0, 1.01, 1.05]
SWEEP_ORDERS = [0.5, 0.95, 0.99, 1.0, 0.5, 1.01, 1.05]


def parse_args(argv=None):
    parser = argparse.ArgumentParser(
        description="Spectral fractional Laplacian: integer / near-integer / "
                    "fractional order comparison with native work accounting.")
    parser.add_argument("-m", "--mesh", default=DEFAULT_MESH,
                        help="1-D segment mesh (default: inline-segment.mesh).")
    parser.add_argument("-r", "--refine", type=int, default=2,
                        help="Uniform refinements of the small study mesh.")
    parser.add_argument("-o", "--order", type=int, default=2,
                        help="H1 finite element polynomial order.")
    parser.add_argument("--ref-refine", type=int, default=5,
                        help="Refinements for the high-accuracy reference "
                             "mesh (255 interior P2 dofs at the default).")
    parser.add_argument("--rel-tol", type=float, default=1e-10,
                        help="Target relative CG residual.")
    parser.add_argument("--max-iter", type=int, default=1000,
                        help="Per-solve native CG iteration budget.")
    parser.add_argument("--asan", action="store_true",
                        help="Use the AddressSanitizer build of the native kernel.")
    parser.add_argument("--early-exit", type=int, default=None,
                        help="Stop the sweep after this many orders (memory test).")
    parser.add_argument("--near-tol", type=float, default=1e-4,
                        help="Required relative error for near-integer points.")
    return parser.parse_args(argv)


def continuity_check(study, rel_tol, max_iter):
    """Solutions must converge to the integer-order solution as alpha -> 1."""
    center = study.solve_order(1.0, rel_tol=rel_tol, max_iter=max_iter)
    rows = []
    for delta in (0.2, 0.1, 0.01, 0.001):
        for alpha in (1.0 - delta, 1.0 + delta):
            res = study.solve_order(alpha, rel_tol=rel_tol, max_iter=max_iter)
            gap = float(np.linalg.norm(res.solution - center.solution))
            rows.append((alpha, gap))
    return center, rows


def main(argv=None):
    args = parse_args(argv)
    meshfile = os.path.abspath(args.mesh)

    print("=" * 78)
    print("Spectral fractional-Laplacian study")
    print(f"mesh={os.path.basename(meshfile)}  FE order={args.order}  "
          f"study refinements={args.refine}  reference refinements="
          f"{args.ref_refine}")
    print(f"relative tolerance={args.rel_tol:g}  iteration budget="
          f"{args.max_iter}")
    print("=" * 78)

    # High-accuracy discrete reference on a much finer grid.
    ref_study = FractionalStudy(meshfile, refinements=args.ref_refine,
                                fe_order=args.order, asan=args.asan)
    print(f"reference: {ref_study.interior_dofs} interior dofs "
          f"({ref_study.total_dofs} nodal dofs)")

    # The small, comparable study grid.
    study = FractionalStudy(meshfile, refinements=args.refine,
                            fe_order=args.order, asan=args.asan)
    node_map = study.shared_nodes_with(ref_study)
    backend_name = ("ASan native" if args.asan and
                    getattr(study.backend, "native", False)
                    else "native" if getattr(study.backend, "native", False)
                    else "python-fallback")
    print(f"resolved solver backend: {backend_name}")
    print(f"study:     {study.interior_dofs} interior dofs "
          f"({study.total_dofs} nodal dofs), shared boundary definition and "
          f"dof layout for every order\n")

    # Sequential sweep with an optional mid-stream repeated order.
    print("Sequential parameter sweep (one resident system at a time)")
    print("-" * 78)
    sweep = study.run_sweep(SWEEP_ORDERS, rel_tol=args.rel_tol,
                            max_iter=args.max_iter,
                            stop_after=args.early_exit)
    for result in sweep:
        print(result.summary_line())
    print()

    # Verifiable not-met result under a deliberately small budget.
    print("Budget behaviour")
    print("-" * 78)
    tiny = study.solve_order(1.0, rel_tol=args.rel_tol, max_iter=2)
    print("tiny budget (max_iter=2): " + tiny.summary_line())
    if tiny.converged:
        print("  WARNING: tiny budget unexpectedly converged.")
    else:
        print("  -> returned a verifiable not-yet-converged result "
              "(residual and work reported, no exception raised).")
    relaxed = study.solve_order(1.0, rel_tol=args.rel_tol,
                                max_iter=args.max_iter)
    print("relaxed budget:           " + relaxed.summary_line())
    print()

    # Accuracy against the fine reference.
    print("Accuracy versus the high-accuracy discrete reference (shared nodes)")
    print("-" * 78)
    near_pass = True
    for alpha in DEFAULT_ORDERS:
        coarse = study.solve_order(alpha, rel_tol=args.rel_tol,
                                   max_iter=args.max_iter)
        reference = ref_study.solve_order(alpha, rel_tol=1e-12,
                                          max_iter=200000)
        err = study.relative_nodal_error(coarse, reference, node_map)
        is_near = abs(alpha - 1.0) <= 0.06
        tag = "near-integer" if is_near else "distant"
        ok = (not is_near) or (err < args.near_tol)
        near_pass = near_pass and ok
        verdict = "pass" if ok else "info"
        print(f"alpha={alpha:5.2f} ({tag:12s}) rel_err={err:10.3e} "
              f"[<{args.near_tol:g} required for near points: {verdict}]")
    print()

    # Continuity as the order approaches the integer.
    print("Continuity as alpha -> 1 (||u(alpha) - u(1)|| must vanish)")
    print("-" * 78)
    center, rows = continuity_check(study, args.rel_tol, args.max_iter)
    for alpha, gap in rows:
        print(f"alpha={alpha:7.3f}  gap={gap:10.3e}")
    gaps = np.array([gap for _, gap in rows])
    # Rows alternate below/above the integer order at four shrinking deltas.
    # The gap at each smaller delta must be below the previous same-side gap.
    below = [gap for (alpha, gap) in rows if alpha < 1.0]
    above = [gap for (alpha, gap) in rows if alpha > 1.0]
    monotone = (all(below[i] > below[i + 1] for i in range(len(below) - 1))
                and all(above[i] > above[i + 1] for i in range(len(above) - 1)))
    print(f"smallest gap={gaps.min():.3e}; solutions approach the integer "
          f"solution: {monotone}\n")

    # Repeat-parameter consistency.
    print("Repeat-order consistency (reinserted ordinary fractional order)")
    print("-" * 78)
    first = study.solve_order(0.5, rel_tol=args.rel_tol, max_iter=args.max_iter)
    second = study.solve_order(0.5, rel_tol=args.rel_tol, max_iter=args.max_iter)
    repeat_gap = float(np.linalg.norm(first.solution - second.solution))
    same_work = (first.iterations == second.iterations and
                 first.native_matvec == second.native_matvec)
    print(f"two independent alpha=0.5 solves: solution gap={repeat_gap:.3e}, "
          f"identical native work={same_work}")
    loose = study.solve_order(0.5, rel_tol=1e-6, max_iter=args.max_iter)
    loose_gap = float(np.linalg.norm(loose.solution - first.solution))
    print(f"alpha=0.5 at looser target 1e-6: relres="
          f"{loose.achieved_rel_residual:.3e}, gap to tight solve="
          f"{loose_gap:.3e} (same {loose.interior_dofs} dofs, same mesh)\n")

    success = bool(near_pass and monotone and relaxed.converged)
    print("=" * 78)
    print("SUMMARY: " + ("PASS" if success else "CHECK"))
    print(f"  near-integer points below {args.near_tol:g}: {near_pass}")
    print(f"  continuity toward integer order:          {monotone}")
    print(f"  relaxed-budget solve converged:           {relaxed.converged}")
    print(f"  tiny-budget run reported honestly:        {not tiny.converged}")
    print("=" * 78)
    return 0 if success else 1


if __name__ == "__main__":
    raise SystemExit(main())
