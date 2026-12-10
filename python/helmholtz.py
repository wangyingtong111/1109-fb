"""
Helmholtz decomposition of HCurl fields
========================================

Splits a field E given in an HCurl space into

    E = grad phi + w,      curl (grad phi) = 0,

where the potential phi lives in an H1 space of one order higher, so
that grad phi is exactly representable in the original HCurl space
(exact sequence property).  The gradient part is the L2-projection of
E onto the discrete gradient fields, i.e. phi solves

    (grad phi, grad psi) = (E, grad psi)   for all psi in H1.

All energies are measured with the mass matrix of the same HCurl space
the input lives in, and the curl (circulation) component is measured in
an L2-type space of matching order.  Because the projection removes
exactly the discrete gradients, a pure gradient field keeps only a
spurious rotational energy at solver roundoff level, while any
physically rotational content of the input is preserved: adding an
arbitrary gradient field to the input does not change the recovered
rotational part.

Typical use:

    model = HCurlHelmholtzModel(fes)        # fes is an HCurl space
    result = model.decompose(gfu)           # gfu is a GridFunction in fes
    print(result.report())

or, as a one-shot convenience,

    result = helmholtz_decomposition(gfu)
"""

import math

from ngsolve.fem import *
from ngsolve.comp import *
from ngsolve.bla import InnerProduct
from ngsolve.utils import grad, curl, dx

__all__ = ["HCurlHelmholtzModel", "HelmholtzDecomposition", "helmholtz_decomposition"]


class HelmholtzDecomposition:
    """Result of a Helmholtz decomposition of one HCurl field.

    Attributes
    ----------
    potential : GridFunction
        Scalar potential phi in the H1 space of one order higher.
    gradient : GridFunction
        Gradient part grad phi, living in the input HCurl space.
    rotational : GridFunction
        Rotational remainder E - grad phi in the input HCurl space.
    curl : GridFunction
        Curl (circulation density) of the rotational part - equal to the
        curl of the input field - in an L2-type space of matching order.

    All energies are obtained with the mass matrix of the same HCurl
    space the input field lives in (the curl energy with the L2-type
    mass of the curl space).  Energies are computed once when the
    decomposition is created; repeated reads return identical values
    and never modify the input field.
    """

    def __init__(self, potential, gradient, rotational, curl,
                 total_energy, gradient_energy, rotational_energy, curl_energy,
                 gradient_component_energies, rotational_component_energies):
        self.potential = potential
        self.gradient = gradient
        self.rotational = rotational
        self.curl = curl
        self.total_energy = total_energy
        self.gradient_energy = gradient_energy
        self.rotational_energy = rotational_energy
        self.curl_energy = curl_energy
        self.gradient_component_energies = tuple(gradient_component_energies)
        self.rotational_component_energies = tuple(rotational_component_energies)

    @property
    def relative_gradient_energy(self):
        """Gradient energy relative to the total energy of the input."""
        return self.gradient_energy / self.total_energy if self.total_energy > 0 else 0.0

    @property
    def relative_rotational_energy(self):
        """Rotational energy relative to the total energy of the input.

        For a pure gradient field this is the spurious (numerical)
        rotational energy and stays at solver roundoff level.
        """
        return self.rotational_energy / self.total_energy if self.total_energy > 0 else 0.0

    @property
    def circulation(self):
        """Amplitude of the circulation (L2 norm of the curl component)."""
        return math.sqrt(self.curl_energy) if self.curl_energy > 0 else 0.0

    def is_gradient_field(self, tol=1e-10):
        """True if the input is a pure gradient field up to relative tol."""
        return self.relative_rotational_energy < tol

    def is_rotational(self, tol=1e-10):
        """True if the input carries a physical circulation above relative tol."""
        return self.relative_rotational_energy >= tol

    def report(self):
        """Scale-invariant summary of the decomposition for this input."""
        return {
            "total_energy": self.total_energy,
            "gradient_energy": self.gradient_energy,
            "rotational_energy": self.rotational_energy,
            "curl_energy": self.curl_energy,
            "circulation": self.circulation,
            "relative_gradient_energy": self.relative_gradient_energy,
            "relative_rotational_energy": self.relative_rotational_energy,
            "gradient_component_energies": self.gradient_component_energies,
            "rotational_component_energies": self.rotational_component_energies,
            "is_gradient_field": self.is_gradient_field(),
            "is_rotational": self.is_rotational(),
        }

    def __repr__(self):
        return ("HelmholtzDecomposition(total={:.6e}, gradient={:.6e}, "
                "rotational={:.6e}, rel_rotational={:.3e}, curl_energy={:.6e})"
                .format(self.total_energy, self.gradient_energy,
                        self.rotational_energy, self.relative_rotational_energy,
                        self.curl_energy))


class HCurlHelmholtzModel:
    """Reusable Helmholtz decomposition model for an HCurl space.

    Building the model assembles the H1 potential problem (one order
    higher than the HCurl space) and the mass matrix of the HCurl space
    used for the energy measurements.  The model keeps only matrices of
    the same order as a native solve in the input space, so its runtime
    memory stays within twice the native same-order work (mass matrix
    plus its factorization).

    Parameters
    ----------
    fes : FESpace
        An HCurl space.
    inverse : str
        Direct solver used for the (regularized) potential problem.
    regularization : float
        Small positive shift removing the constant null-mode of the
        pure Neumann potential problem.  It does not affect the gradient
        of the potential at measurable level.
    """

    def __init__(self, fes, inverse="sparsecholesky", regularization=1e-13):
        if not str(fes.type).startswith("hcurl"):
            raise ValueError("HCurlHelmholtzModel requires an HCurl space, got "
                             + str(fes.type))
        self.fes = fes
        self.mesh = fes.mesh
        self.order = fes.globalorder

        self.potential_space = H1(self.mesh, order=self.order + 1)
        u, v = self.potential_space.TnT()
        self._potential_bf = BilinearForm(self.potential_space)
        self._potential_bf += (grad(u) * grad(v) + regularization * u * v) * dx
        self._potential_bf.Assemble()
        self._potential_inverse = self._potential_bf.mat.Inverse(
            self.potential_space.FreeDofs(), inverse=inverse)

        ut, vt = self.fes.TnT()
        self._mass = BilinearForm(self.fes)
        self._mass += ut * vt * dx
        self._mass.Assemble()

        curl_order = max(self.order - 1, 0)
        if self.mesh.dim == 3:
            self.curl_space = VectorL2(self.mesh, order=curl_order)
        else:
            self.curl_space = L2(self.mesh, order=curl_order)

    def _energy(self, gfu):
        """Energy of a field of the model space, measured in the same space."""
        return InnerProduct(self._mass.mat * gfu.vec, gfu.vec)

    def decompose(self, gfu):
        """Decompose gfu into gradient and rotational parts.

        The input GridFunction is only read, never modified, so repeated
        decompositions of the same field give identical results.
        """
        if gfu.space.ndof != self.fes.ndof or gfu.space.mesh != self.fes.mesh:
            raise ValueError("GridFunction does not live in the model's HCurl space")

        v = self.potential_space.TestFunction()
        rhs = LinearForm(self.potential_space)
        rhs += gfu * grad(v) * dx
        rhs.Assemble()

        potential = GridFunction(self.potential_space)
        potential.vec.data = self._potential_inverse * rhs.vec

        gradient = GridFunction(self.fes)
        gradient.Set(grad(potential))

        rotational = GridFunction(self.fes)
        rotational.vec.data = gfu.vec - gradient.vec

        curl_gf = GridFunction(self.curl_space)
        curl_gf.Set(curl(rotational))

        total_energy = self._energy(gfu)
        gradient_energy = self._energy(gradient)
        rotational_energy = self._energy(rotational)
        quad_order = 2 * self.order
        curl_energy = Integrate(curl(rotational) ** 2, self.mesh, order=quad_order)

        gradient_component_energies = [Integrate(gradient[d] ** 2, self.mesh,
                                                 order=quad_order)
                                       for d in range(self.mesh.dim)]
        rotational_component_energies = [Integrate(rotational[d] ** 2, self.mesh,
                                                   order=quad_order)
                                         for d in range(self.mesh.dim)]

        return HelmholtzDecomposition(
            potential=potential, gradient=gradient, rotational=rotational,
            curl=curl_gf, total_energy=total_energy,
            gradient_energy=gradient_energy, rotational_energy=rotational_energy,
            curl_energy=curl_energy,
            gradient_component_energies=gradient_component_energies,
            rotational_component_energies=rotational_component_energies)

    def memory_footprint(self):
        """Nonzero counts of the matrices held by the model, in entries."""
        footprint = {
            "mass_nze": self._mass.mat.nze,
            "potential_nze": self._potential_bf.mat.nze,
        }
        try:
            footprint["potential_inverse_nze"] = self._potential_inverse.nze
        except Exception:
            footprint["potential_inverse_nze"] = None
        footprint["total_nze"] = sum(n for n in footprint.values() if n is not None)
        return footprint


def helmholtz_decomposition(gfu, **kwargs):
    """One-shot Helmholtz decomposition of an HCurl GridFunction.

    Builds a temporary HCurlHelmholtzModel for the space of gfu and
    decomposes it; keyword arguments are forwarded to the model.
    """
    return HCurlHelmholtzModel(gfu.space, **kwargs).decompose(gfu)
