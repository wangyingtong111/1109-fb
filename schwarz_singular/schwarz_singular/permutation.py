"""Deterministic row/column permutations for invariance testing.

The physical problem is unchanged when the free-DOF ordering is permuted.
This module simultaneously permutes the rows and columns of ``A``, the rows of
``b`` and every patch index list, so the same physics is expressed with
scrambled row numbers.  Applying the inverse permutation to the result must
recover the reference solution.
"""

from dataclasses import dataclass

import numpy as np


@dataclass
class PermutedProblem:
    A: np.ndarray
    b: np.ndarray
    patches: dict
    forward: np.ndarray
    inverse: np.ndarray


def permute_problem(problem, seed: int):
    """Return a row/column-permuted but physically identical problem."""
    rng = np.random.default_rng(seed)
    n = problem.n_free
    forward = rng.permutation(n)
    inverse = np.empty_like(forward)
    inverse[forward] = np.arange(n)

    permuted_A = problem.A[np.ix_(forward, forward)]
    permuted_b = problem.b[forward]
    permuted_patches = {
        name: np.asarray([int(np.where(forward == node)[0][0]) for node in nodes])
        for name, nodes in problem.patches.items()
    }
    return PermutedProblem(
        A=permuted_A,
        b=permuted_b,
        patches=permuted_patches,
        forward=forward,
        inverse=inverse,
    )


def shuffled_order(problem, seed: int):
    """Return a scrambled patch visit order containing every patch once."""
    rng = np.random.default_rng(seed)
    order = list(problem.patches)
    rng.shuffle(order)
    return order
