import os
import sys

import numpy as np
import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "examples"))

import ex25


ROOT = os.path.join(os.path.dirname(__file__), "..")
MESH = os.path.join(ROOT, "data", "inline-quad.mesh")


def make_pml(sigma=None):
    import mfem.ser as mfem
    mesh = mfem.Mesh(MESH, 1, 1)
    length = np.full((2, 2), 0.25)
    return mfem, ex25.CartesianPML(mesh, length, sigma=sigma,
                                   omega=2.0 * np.pi * 5.0,
                                   epsilon=1.0, mu=1.0)


def test_strength_defaults_and_axis_override():
    values = ex25.resolve_pml_strength(
        2, [[2.0, 2.0], [4.0, 4.0]], {0: [0.0, 0.0]})
    assert values.tolist() == [[0.0, 0.0], [4.0, 4.0]]
    assert ex25.resolve_pml_strength(2).tolist() == [[1.0, 1.0],
                                                     [1.0, 1.0]]


def test_corner_keeps_both_stretch_factors():
    _, pml = make_pml([[1.0, 1.0], [1.0, 1.0]])
    corner = np.array([0.10, 0.10])
    both = pml.EvaluateStretch(corner)
    assert np.isfinite(both).all()
    assert both[0].imag > 0.0
    assert both[1].imag > 0.0

    y_only = ex25.CartesianPML(
        pml.mesh, pml.length, sigma=[[0.0, 0.0], [1.0, 1.0]],
        omega=pml.omega, epsilon=pml.epsilon, mu=pml.mu)
    value = y_only.EvaluateStretch(corner)
    assert abs(value[0] - 1.0) == 0.0
    assert value[1].imag > 0.0

    x_only = ex25.CartesianPML(
        pml.mesh, pml.length, sigma=[[1.0, 1.0], [0.0, 0.0]],
        omega=pml.omega, epsilon=pml.epsilon, mu=pml.mu)
    value = x_only.EvaluateStretch(corner)
    assert value[0].imag > 0.0
    assert abs(value[1] - 1.0) == 0.0


def test_parameter_update_is_atomic_and_validated():
    _, pml = make_pml()
    generation = pml.generation
    with pytest.raises(ValueError):
        pml.SetStrength([[-1.0, 1.0], [1.0, 1.0]])
    assert pml.generation == generation
    pml.SetStrength([[0.0, 0.0], [3.0, 3.0]])
    assert pml.generation == generation + 1
    point = np.array([0.10, 0.10])
    value = pml.EvaluateStretch(point)
    assert abs(value[0] - 1.0) == 0.0
    assert value[1].imag > 0.0


def test_native_pml_objects_are_released():
    import gc
    _, pml = make_pml()
    pml.SetMedium(omega=2.0 * np.pi * 6.0)
    pml.SetLength(np.full((2, 2), 0.2))
    point = np.array([0.05, 0.05])
    assert np.isfinite(pml.EvaluateStretch(point)).all()
    del pml
    gc.collect()


def test_self_check_controls_are_separate():
    report = ex25.run_self_check(meshfile=MESH, order=1, ref_levels=1)
    assert all(report["checks"].values())
    probes = report["cases"]["oblique_symmetric"]["probes"]
    x_off = report["cases"]["oblique_x_off"]["probes"]
    y_off = report["cases"]["oblique_y_off"]["probes"]
    assert x_off["edge_x"]["rel_l2"] > probes["edge_x"]["rel_l2"]
    assert y_off["edge_y"]["rel_l2"] > probes["edge_y"]["rel_l2"]
    assert np.isfinite(x_off["corner"]["rel_l2"])
    assert np.isfinite(y_off["corner"]["rel_l2"])
