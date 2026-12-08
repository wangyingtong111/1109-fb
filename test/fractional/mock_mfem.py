"""A tiny numpy-backed stand-in for the subset of ``mfem.ser`` used by the
fractional driver.  It lets the driver and CLI be exercised end-to-end on a
machine (or CI) where the PyMFEM native extension is not built.  The real run
inside the guest uses the genuine binding; this mock only mirrors its data
flow using the validated P1/P2 FEM assembly from the local prototypes.
"""
import sys
import types

import numpy as np
from scipy.sparse import csr_matrix


class _IntArray:
    def __init__(self, values=None):
        if values is None:
            self._v = []
        elif isinstance(values, int):
            self._v = [0] * values
        else:
            self._v = list(values)

    def Size(self):
        return len(self._v)

    def Max(self):
        return max(self._v) if self._v else 0

    def Assign(self, value):
        self._v = [value] * len(self._v)

    def SetSize(self, n):
        self._v = [0] * n

    def ToList(self):
        return list(self._v)


class _Vector:
    def __init__(self, data):
        self._d = np.asarray(data, dtype=np.float64).copy()

    def Size(self):
        return self._d.size

    def GetDataArray(self):
        return self._d


class _GridFunction:
    def __init__(self, fespace):
        self.fespace = fespace
        self.data = np.zeros(fespace.ndof)

    def Assign(self, value):
        self.data[:] = value

    def GetDataArray(self):
        return self.data


class _SparseMat:
    def __init__(self, csr):
        self._csr = csr.tocsr().astype(np.float64)

    def Height(self):
        return self._csr.shape[0]

    def GetIArray(self):
        return self._csr.indptr.astype(np.int64)

    def GetJArray(self):
        return self._csr.indices.astype(np.int64)

    def GetDataArray(self):
        return self._csr.data.astype(np.float64)


class _BilinearForm:
    def __init__(self, fespace, kind):
        self.fespace = fespace
        self.kind = kind

    def Assemble(self):
        if self.kind == "diffusion":
            self._mat = self.fespace.mesh.K
        else:
            self._mat = self.fespace.mesh.M

    def SpMat(self):
        return _SparseMat(self._mat)


class _Mesh:
    def __init__(self, nel, base_nel=None):
        self.nel = nel
        self.base_nel = base_nel if base_nel is not None else nel
        self.ndof = 2 * nel + 1
        self._bdr_max = 1
        M, K = _p2_mass_stiffness(nel)
        self.M = csr_matrix(M)
        self.K = csr_matrix(K)
        self.nodes = _Vector(np.linspace(0.0, 1.0, self.ndof))

    def UniformRefinement(self):
        _Mesh.__init__(self, self.nel * 2, base_nel=self.base_nel)

    def Dimension(self):
        return 1

    def bdr_attributes(self):
        raise NotImplementedError

    @property
    def bdr_attributes(self):
        return _BdrAttr(self._bdr_max)

    def GetNodes(self):
        return self.nodes


class _BdrAttr:
    def __init__(self, n):
        self._n = n

    def Size(self):
        return self._n

    def Max(self):
        return self._n


class _FESpace:
    def __init__(self, mesh, order):
        self.mesh = mesh
        self.order = order
        self.ndof = mesh.ndof

    def GetNDofs(self):
        return self.ndof

    def GetEssentialTrueDofs(self, ess_bdr, out):
        # Two end-point dofs for the 1-D segment.
        out._v = [0, self.ndof - 1]


def _ref_basis(xi):
    return np.array([(1 - xi) * (1 - 2 * xi), 4 * xi * (1 - xi),
                     xi * (2 * xi - 1)])


def _ref_basis_d(xi):
    return np.array([4 * xi - 3, 4 - 8 * xi, 4 * xi - 1])


_GL_XI = np.array([0.5 - 0.5 * np.sqrt(3 / 5), 0.5,
                   0.5 + 0.5 * np.sqrt(3 / 5)])
_GL_W = np.array([5 / 18, 4 / 9, 5 / 18])


def _p2_mass_stiffness(nel):
    h = 1.0 / nel
    n = 2 * nel + 1
    M = np.zeros((n, n))
    K = np.zeros((n, n))
    for e in range(nel):
        dof = [2 * e, 2 * e + 1, 2 * e + 2]
        ml = np.zeros((3, 3))
        kl = np.zeros((3, 3))
        for q in range(3):
            xi, w = _GL_XI[q], _GL_W[q]
            phi = _ref_basis(xi)
            dphi = _ref_basis_d(xi) / h
            ml += w * h * np.outer(phi, phi)
            kl += w * h * np.outer(dphi, dphi)
        for i in range(3):
            for j in range(3):
                M[dof[i], dof[j]] += ml[i, j]
                K[dof[i], dof[j]] += kl[i, j]
    return M, K


def install(base_nel=4):
    """Register a mock ``mfem`` and ``mfem.ser`` in ``sys.modules``."""
    mfem = types.ModuleType("mfem")
    ser = types.ModuleType("mfem.ser")

    class Mesh(_Mesh):
        def __init__(self, path, *args, **kwargs):
            super().__init__(base_nel)

    class H1_FECollection:
        def __init__(self, order, dim):
            self.order = order

    class FiniteElementSpace(_FESpace):
        def __init__(self, mesh, fec):
            super().__init__(mesh, fec.order)

    class ConstantCoefficient:
        def __init__(self, value):
            self.value = value

    class DiffusionIntegrator:
        def __init__(self, coeff):
            self.coeff = coeff

    class MassIntegrator:
        def __init__(self, coeff):
            self.coeff = coeff

    class BilinearForm(_BilinearForm):
        def __init__(self, fespace):
            self.fespace = fespace
            self._kind = None

        def AddDomainIntegrator(self, integrator):
            self._kind = ("diffusion" if isinstance(
                integrator, DiffusionIntegrator) else "mass")

        def Assemble(self):
            super().__init__(self.fespace, self._kind)
            super().Assemble()

    ser.intArray = _IntArray
    ser.Vector = _Vector
    ser.GridFunction = _GridFunction
    ser.Mesh = Mesh
    ser.H1_FECollection = H1_FECollection
    ser.FiniteElementSpace = FiniteElementSpace
    ser.ConstantCoefficient = ConstantCoefficient
    ser.DiffusionIntegrator = DiffusionIntegrator
    ser.MassIntegrator = MassIntegrator
    ser.BilinearForm = BilinearForm

    mfem.ser = ser
    sys.modules["mfem"] = mfem
    sys.modules["mfem.ser"] = ser
    return ser
