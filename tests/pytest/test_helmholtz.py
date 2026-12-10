import math
import gc

import pytest
from netgen.geom2d import unit_square
from netgen.occ import unit_cube
from ngsolve import *


def _potential(model, coef):
    gfp = GridFunction(model.potential_space)
    gfp.Set(coef)
    return gfp


def _rotational_coef():
    # divergence-free with vanishing normal component on the unit square:
    # orthogonal to all gradient fields, curl = 2 pi^2 sin(pi x) sin(pi y)
    return CF((pi * sin(pi * x) * cos(pi * y),
               -pi * cos(pi * x) * sin(pi * y)))


def _setup_2d(order=6, maxh=0.2):
    mesh = Mesh(unit_square.GenerateMesh(maxh=maxh))
    fes = HCurl(mesh, order=order)
    model = HCurlHelmholtzModel(fes)
    return mesh, fes, model


def test_pure_gradient_spurious_energy():
    # a pure gradient field in a high-order space must keep less than
    # 1e-10 relative spurious (non-physical) rotational energy
    mesh, fes, model = _setup_2d()
    gfp = _potential(model, x**5 * y - y**3 * x**2 + sin(x) * cos(y))
    gfE = GridFunction(fes)
    gfE.Set(grad(gfp))

    result = model.decompose(gfE)
    assert result.total_energy > 0
    assert result.relative_rotational_energy < 1e-10
    assert result.is_gradient_field()
    assert not result.is_rotational()
    assert result.curl_energy < 1e-10 * result.total_energy


def test_rotational_field_accuracy():
    # a field with true circulation: the recovered rotational part and
    # the curl energy must be accurate to 1e-7
    mesh, fes, model = _setup_2d()
    gfp = _potential(model, x**5 * y - y**3 * x**2 + sin(x) * cos(y))
    w = _rotational_coef()
    gfE = GridFunction(fes)
    gfE.Set(grad(gfp) + w)

    result = model.decompose(gfE)
    assert result.is_rotational()
    assert not result.is_gradient_field()

    # recovered rotational field vs the discrete representation of the truth
    w_true = GridFunction(fes)
    w_true.Set(w)
    diff = GridFunction(fes)
    diff.vec.data = result.rotational.vec - w_true.vec
    err = sqrt(Integrate(diff * diff, mesh)) / sqrt(Integrate(w_true * w_true, mesh))
    assert err < 1e-7

    # energies against the analytic values of the continuous field
    assert abs(result.rotational_energy - math.pi**2 / 2) / (math.pi**2 / 2) < 1e-7
    assert abs(result.curl_energy - math.pi**4) / math.pi**4 < 1e-7
    assert abs(result.circulation - math.pi**2) / math.pi**2 < 1e-7


def test_gradient_change_invariance():
    # adding a gradient field must not change the physical curl result
    mesh, fes, model = _setup_2d()
    gfp = _potential(model, x**5 * y - y**3 * x**2 + sin(x) * cos(y))
    gfq = _potential(model, x**3 * y**2 - cos(x * y))
    w = _rotational_coef()

    gfE1 = GridFunction(fes)
    gfE1.Set(grad(gfp) + w)
    gfE2 = GridFunction(fes)
    gfE2.Set(grad(gfp) + w + grad(gfq))

    res1 = model.decompose(gfE1)
    res2 = model.decompose(gfE2)

    diff = GridFunction(fes)
    diff.vec.data = res1.rotational.vec - res2.rotational.vec
    assert sqrt(Integrate(diff * diff, mesh)) < 1e-10
    assert abs(res1.curl_energy - res2.curl_energy) < 1e-10 * res1.curl_energy


def test_scale_invariance():
    # decidable, input-relative results across very different magnitudes
    mesh, fes, model = _setup_2d()
    gfp = _potential(model, x**5 * y - y**3 * x**2 + sin(x) * cos(y))
    w = _rotational_coef()
    gfE = GridFunction(fes)
    gfE.Set(grad(gfp) + w)

    reference = None
    for scale in (1e8, 1.0, 1e-8):
        scaled = GridFunction(fes)
        scaled.vec.data = scale * gfE.vec
        result = model.decompose(scaled)
        assert result.is_rotational()
        if reference is None:
            reference = result.relative_rotational_energy
        assert abs(result.relative_rotational_energy - reference) < 1e-12

    # and a scaled pure gradient field stays a gradient field
    gfp2 = _potential(model, x**4 * y + sin(x * y))
    gfg = GridFunction(fes)
    gfg.Set(grad(gfp2))
    for scale in (1e8, 1e-8):
        scaled = GridFunction(fes)
        scaled.vec.data = scale * gfg.vec
        result = model.decompose(scaled)
        assert result.is_gradient_field()
        assert result.relative_rotational_energy < 1e-10


def test_repeated_reads_preserve_field():
    # repeated decompositions and reads must not modify the input field
    mesh, fes, model = _setup_2d()
    gfp = _potential(model, x**5 * y - y**3 * x**2 + sin(x) * cos(y))
    w = _rotational_coef()
    gfE = GridFunction(fes)
    gfE.Set(grad(gfp) + w)
    before = Norm(gfE.vec)

    results = [model.decompose(gfE) for _ in range(3)]
    for result in results:
        assert result.rotational_energy == results[0].rotational_energy
        assert result.curl_energy == results[0].curl_energy
        # repeated reads of the same result are stable as well
        assert result.relative_rotational_energy == result.relative_rotational_energy
        assert result.report() == result.report()
    assert Norm(gfE.vec) == before


def test_component_energies():
    # circulation and directional components are preserved separately
    mesh, fes, model = _setup_2d()
    w = _rotational_coef()
    gfE = GridFunction(fes)
    gfE.Set(w)

    result = model.decompose(gfE)
    comps = result.rotational_component_energies
    assert len(comps) == 2
    # each component matches the analytic value pi^2/4
    for comp in comps:
        assert abs(comp - math.pi**2 / 4) / (math.pi**2 / 4) < 1e-7
    # and the components sum up to the total rotational energy
    assert abs(sum(comps) - result.rotational_energy) < 1e-10 * result.rotational_energy


def test_model_create_release():
    # continuously creating and releasing models must be safe and stable
    mesh = Mesh(unit_square.GenerateMesh(maxh=0.2))
    energies = []
    for _ in range(10):
        fes = HCurl(mesh, order=4)
        model = HCurlHelmholtzModel(fes)
        gfp = _potential(model, x**3 * y - sin(x) * cos(y))
        gfE = GridFunction(fes)
        gfE.Set(grad(gfp))
        result = model.decompose(gfE)
        assert result.relative_rotational_energy < 1e-10
        energies.append(result.total_energy)
        del model, fes, result
        gc.collect()
    for energy in energies:
        assert energy == pytest.approx(energies[0], rel=1e-12)


def test_memory_footprint():
    # the model must stay within twice the native same-order work
    # (native reference: mass matrix of the space plus its factorization)
    mesh, fes, model = _setup_2d(order=4)
    footprint = model.memory_footprint()

    u, v = fes.TnT()
    mass = BilinearForm(fes)
    mass += u * v * dx
    mass.Assemble()
    mass_inv = mass.mat.Inverse(fes.FreeDofs(), inverse="sparsecholesky")
    native = mass.mat.nze + mass_inv.nze

    assert footprint["total_nze"] <= 2 * native


def test_helmholtz_decomposition_oneshot():
    mesh, fes, model = _setup_2d(order=4)
    gfp = _potential(model, x**3 * y - sin(x) * cos(y))
    gfE = GridFunction(fes)
    gfE.Set(grad(gfp))
    result = helmholtz_decomposition(gfE)
    assert result.is_gradient_field()
    assert result.relative_rotational_energy < 1e-10


def test_zero_field():
    mesh, fes, model = _setup_2d(order=4)
    gfE = GridFunction(fes)
    gfE.Set((0.0, 0.0))
    result = model.decompose(gfE)
    assert result.total_energy == 0.0
    assert result.relative_rotational_energy == 0.0
    assert result.is_gradient_field()
    assert result.circulation == 0.0


def test_3d():
    mesh = Mesh(unit_cube.GenerateMesh(maxh=0.35))
    fes = HCurl(mesh, order=4)
    model = HCurlHelmholtzModel(fes)

    gfp = _potential(model, x**4 * y * z - y**3 * x + sin(x) * cos(y) * z)
    gfE = GridFunction(fes)
    gfE.Set(grad(gfp))
    result = model.decompose(gfE)
    assert result.relative_rotational_energy < 1e-10

    # divergence-free polynomial field, exactly representable in the space,
    # normal component vanishes on the boundary of the unit cube
    fx = x * (1 - x)
    fy = y * (1 - y)
    w = CF((fx * (1 - 2 * y), -fy * (1 - 2 * x), 0))
    gfE2 = GridFunction(fes)
    gfE2.Set(grad(gfp) + w)
    result2 = model.decompose(gfE2)
    assert result2.is_rotational()

    w_true = GridFunction(fes)
    w_true.Set(w)
    diff = GridFunction(fes)
    diff.vec.data = result2.rotational.vec - w_true.vec
    err = sqrt(Integrate(diff * diff, mesh)) / sqrt(Integrate(w_true * w_true, mesh))
    assert err < 1e-7
    assert abs(result2.rotational_energy - 1 / 45) * 45 < 1e-7
    assert abs(result2.curl_energy - 22 / 45) / 22 * 45 < 1e-7
    assert len(result2.rotational_component_energies) == 3


if __name__ == "__main__":
    test_pure_gradient_spurious_energy()
    test_rotational_field_accuracy()
    test_gradient_change_invariance()
    test_scale_invariance()
    test_repeated_reads_preserve_field()
    test_component_energies()
    test_model_create_release()
    test_memory_footprint()
    test_helmholtz_decomposition_oneshot()
    test_zero_field()
    test_3d()
