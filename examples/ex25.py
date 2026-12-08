
'''
   MFEM example 25
      See c++ version in the MFEM library for more detail

      This example also demonstrates how to use JITed function in
      more genral form.

      In particular it shows.
         * mfem.jit.vector decorator as a function call
         * defining constant parameters in functions using a params keyword
         * calling JITed function from JITed coefficient

      PML probes:
         * CartesianPML accepts a (dim, 2) sigma array.  Each row is an
           axis and the two columns are the lower/upper side.  The default
           is one everywhere, which reproduces the original symmetric PML.
         * Problem type 5 launches an oblique Gaussian beam.  Use
           --direction to select the incidence direction and --pml-x /
           --pml-y to configure the two orthogonal sides separately.
         * --metrics writes a config-specific JSON report with separate
           main, edge, and corner probes.  --compare-to compares that report
           with an earlier run, and --self-check exercises the normal,
           oblique, and one-axis-off controls.

'''
from numba import jit, types, carray
import os
import mfem.ser as mfem
from mfem.ser import intArray
from os.path import expanduser, join, dirname
import numpy as np
from numpy import sin, cos, exp, sqrt, pi

try:
    import numba
except ImportError:
    assert False, "Numba is required"

from mfem.common.bessel import jv as jn
from mfem.common.bessel import yv as yn

prob = ''
omega = 2.0 * pi * 5.0
epsilon = 1.0
mu = 1.0
plane_direction = None
plane_amplitude = None


def run(meshfile="",
        order=1,
        ref_levels=0,
        visualization=1,
        herm_conv=True,
        device_config='cpu',
        pa=False,
        pml_strength=None,
        axis_strength=None,
        pml_length=None,
        direction=None,
        plane_amplitude_value=None,
        write_files=True,
        return_result=False,
        output_prefix="ex25"):

    # 2. Enable hardware devices such as GPUs, and programming models such as
    #    CUDA, OCCA, RAJA and OpenMP based on command line options.
    device = mfem.Device(device_config)
    device.Print()

    # 3. Setup the mesh
    if meshfile == '':
        exact_known = prob in ("beam", "disc", "lshape", "fichera")
        if prob == "beam":
            meshfile = "beam-hex.mesh"
        elif prob == "disc":
            meshfile = "square-disc.mesh"
        elif prob == "lshape":
            meshfile = "l-shape.mesh"
        elif prob == "fichera":
            meshfile = "fichera.mesh"
        else:
            meshfile = "inline-quad.mesh"
            if prob == "general":
                exact_known = False
    else:
        exact_known = prob in ("beam", "disc", "lshape", "fichera")

    meshfile = expanduser(
        join(os.path.dirname(__file__), '..', 'data', meshfile))

    mesh = mfem.Mesh(meshfile, 1, 1)
    dim = mesh.Dimension()

    # Setup PML length
    length = np.zeros((dim, 2))

    # 4. Setup the Cartesian PML region.
    if pml_length is not None:
        value = np.asarray(pml_length, dtype=np.float64)
        if value.ndim == 0:
            length[:] = float(value)
        elif value.ndim == 1 and value.size == 1:
            length[:] = float(value[0])
        elif value.shape == (dim,):
            length[:, 0] = value
            length[:, 1] = value
        elif value.shape == (dim, 2):
            length[:, :] = value
        elif value.size == 2 * dim:
            length[:, :] = value.reshape(dim, 2)
        else:
            raise ValueError("pml_length must be a scalar, %d values, or "
                             "shape (%d, 2)" % (dim, dim))
    elif prob == "disc":
        length[:] = 0.2
    elif prob == "lshape":
        length[0, 0] = 0.1
        length[1, 0] = 0.1
    elif prob == "fichera":
        length[0, 1] = 0.5
        length[1, 1] = 0.5
        length[2, 1] = 0.5
    elif prob == "beam":
        length[0, 1] = 2.0
    else:
        length[:] = 0.25

    pml_strength = resolve_pml_strength(dim, pml_strength, axis_strength)
    pml = CartesianPML(mesh, length, sigma=pml_strength)
    comp_domain_bdr = pml.comp_dom_bdr
    domain_bdr = pml.dom_bdr

    # 5. Refine the mesh to increase the resolution.
    for l in range(ref_levels):
        mesh.UniformRefinement()

    # 6. Set element attributes in order to distinguish elements in the
    #    PML region
    pml.SetAttributes(mesh)

    if prob == "plane":
        if direction is None:
            direction = (plane_direction if plane_direction is not None
                         else [1.0] * dim)
        direction = np.asarray(direction, dtype=np.float64)
        if direction.shape != (dim,):
            raise ValueError("direction must contain %d values" % dim)
        norm = np.linalg.norm(direction)
        if not np.isfinite(norm) or norm == 0.0:
            raise ValueError("direction must be a finite non-zero vector")
        direction = direction / norm
    elif direction is not None:
        direction = np.asarray(direction, dtype=np.float64)
        if direction.shape != (dim,):
            raise ValueError("direction must contain %d values" % dim)
        norm = np.linalg.norm(direction)
        if not np.isfinite(norm) or norm == 0.0:
            raise ValueError("direction must be a finite non-zero vector")
        direction = direction / norm

    if plane_amplitude_value is None:
        plane_amplitude_value = (1.0 + 0.0j if plane_amplitude is None
                                 else plane_amplitude)
    plane_amplitude_value = complex(plane_amplitude_value)

    # 7. Define a finite element space on the mesh. Here we use the Nedelec
    #    finite elements of the specified order.
    fec = mfem.ND_FECollection(order, dim)
    fespace = mfem.FiniteElementSpace(mesh, fec)

    size = fespace.GetTrueVSize()

    print("Number of finite element unknowns: " + str(size))

    # 8. Determine the list of true essential boundary dofs. In this example,
    #    the boundary conditions are defined based on the specific mesh and the
    #    problem type.

    battrs = mesh.GetBdrAttributeArray()

    if len(battrs) > 0:
        if prob == "lshape" or prob == "fichera":
            ess_bdr0 = [0]*np.max(battrs)

            for j in range(mesh.GetNBE()):
                bdrgeom = mesh.GetBdrElementBaseGeometry(j)
                tr = mesh.GetBdrElementTransformation(j)
                center = tr.Transform(mfem.Geometries.GetCenter(bdrgeom))

                k = mesh.GetBdrAttribute(j)
                if prob == "lshape":
                    if (center[0] == 1.0 or center[0] == 0.5 or
                            center[1] == 0.5):
                        ess_bdr0[k - 1] = 1
                else:  # prob == "fichera"
                    if (center[0] == -1.0 or center[0] == 0.0 or
                            center[1] == 0.0 or center[2] == 0.0):
                        ess_bdr0[k - 1] = 1
        else:
            ess_bdr0 = [1]*np.max(battrs)

        ess_bdr = mfem.intArray(ess_bdr0)
    else:
        ess_bdr = mfem.intArray()

    ess_tdof_list = mfem.intArray()
    fespace.GetEssentialTrueDofs(ess_bdr, ess_tdof_list)

    # 9. Setup Complex Operator convention
    conv = herm_conv if mfem.ComplexOperator.HERMITIAN else mfem.ComplexOperator.BLOCK_SYMMETRIC

    # 10. Set up the linear form b(.) which corresponds to the right-hand side of
    #     the FEM linear system.
    params = {"comp_domain_bdr": comp_domain_bdr,
              "dim": dim,
              "omega": omega,
              "epsilon": epsilon,
              "prob": prob,
              "mu": mu,
              "plane_direction": (np.zeros(dim) if direction is None
                                  else direction),
              "plane_amplitude_real": plane_amplitude_value.real,
              "plane_amplitude_imag": plane_amplitude_value.imag}
    b = mfem.ComplexLinearForm(fespace, conv)
    if prob == "general":
        f = mfem.jit.vector(vdim=dim,
                            interface="c++",
                            params=params)(source)
        b.AddDomainIntegrator(None, mfem.VectorFEDomainLFIntegrator(f))
    elif prob == "plane":
        f_re = mfem.jit.vector(vdim=dim,
                               interface="c++",
                               params=params)(source_plane_re)
        f_im = mfem.jit.vector(vdim=dim,
                               interface="c++",
                               params=params)(source_plane_im)
        b.AddDomainIntegrator(mfem.VectorFEDomainLFIntegrator(f_re),
                              mfem.VectorFEDomainLFIntegrator(f_im))

    b.Assign(0.0)
    b.Assemble()

    # 11. Define the solution vector x as a complex finite element grid function
    #     corresponding to fespace.
    x = mfem.ComplexGridFunction(fespace)
    x.Assign(0.0)

    sig = types.void(types.double[:],
                     types.complex128[:], types.intc)
    exact_solution = mfem.jit.func(sig, params=params)(maxwell_solution)

    params = {'comp_domain_bdr': comp_domain_bdr,
              'exact_solution': exact_solution,
              'plane_bc': False}
    E_Re = mfem.jit.vector(vdim=dim, interface="c++",
                           params=params)(E_bdr_data_Re)
    E_Im = mfem.jit.vector(vdim=dim, interface="c++",
                           params=params)(E_bdr_data_Im)
    x.ProjectBdrCoefficientTangent(E_Re, E_Im, ess_bdr)

    # 12. Set up the sesquilinear form a(.,.)
    #
    #     In Comp
    #     Domain:   1/mu (Curl E, Curl F) - omega^2 * epsilon (E,F)
    #
    #     In PML:   1/mu (1/det(J) J^T J Curl E, Curl F)
    #               - omega^2 * epsilon (det(J) * (J^T J)^-1 * E, F)
    #
    #     where J denotes the Jacobian Matrix of the PML Stretching function

    attrs = mesh.GetAttributeArray()
    if len(attrs) > 0:
        attr = [0]*np.max(attrs)
        attrPML = [0]*np.max(attrs)

        attr[0] = 1
        if max(attrs) > 1:
            attrPML[1] = 1

    muinv = mfem.ConstantCoefficient(1/mu)
    omeg = mfem.ConstantCoefficient(-omega**2 * epsilon)
    attr = mfem.intArray(attr)
    attrPML = mfem.intArray(attrPML)
    restr_muinv = mfem.RestrictedCoefficient(muinv, attr)
    restr_omeg = mfem.RestrictedCoefficient(omeg, attr)

    # Integrators inside the computational domain (excluding the PML region)
    a = mfem.SesquilinearForm(fespace, conv)
    a.AddDomainIntegrator(mfem.CurlCurlIntegrator(restr_muinv), None)
    a.AddDomainIntegrator(mfem.VectorFEMassIntegrator(restr_omeg), None)

    cdim = 1 if dim == 2 else dim

    def dm(x, m):
        sdim = len(x)
        diag = np.empty(sdim)
        diag_func(x, diag)
        for i in range(sdim):
            m[i] = diag[i]

    # JIT compiles all functions first. params defines local variables
    # inside the JITed function.
    sig = types.void(types.double[:], types.float64[:])
    params = {"StretchFunction": pml.StretchFunction, "dim": dim}
    detJ_inv_JT_J_Re = mfem.jit.func(sig, params=params)(detJ_inv_JT_J_Re_f)
    detJ_inv_JT_J_Im = mfem.jit.func(sig, params=params)(detJ_inv_JT_J_Im_f)
    detJ_inv_JT_J_abs = mfem.jit.func(sig, params=params)(detJ_inv_JT_J_abs_f)
    params = {"StretchFunction": pml.StretchFunction, "dim": dim}
    detJ_JT_J_inv_Re = mfem.jit.func(sig, params=params)(detJ_JT_J_inv_Re_f)
    detJ_JT_J_inv_Im = mfem.jit.func(sig, params=params)(detJ_JT_J_inv_Im_f)
    detJ_JT_J_inv_abs = mfem.jit.func(sig, params=params)(detJ_JT_J_inv_abs_f)

    pml_c1_Re = mfem.jit.vector(shape=(cdim, ), interface="c++",
                                params={"diag_func": detJ_inv_JT_J_Re})(dm)
    pml_c1_Im = mfem.jit.vector(shape=(cdim, ), interface="c++",
                                params={"diag_func": detJ_inv_JT_J_Im})(dm)

    c1_Re = mfem.ScalarVectorProductCoefficient(muinv, pml_c1_Re)
    c1_Im = mfem.ScalarVectorProductCoefficient(muinv, pml_c1_Im)
    restr_c1_Re = mfem.VectorRestrictedCoefficient(c1_Re, attrPML)
    restr_c1_Im = mfem.VectorRestrictedCoefficient(c1_Im, attrPML)

    pml_c2_Re = mfem.jit.vector(shape=(dim,), interface="c++",
                                params={"diag_func": detJ_JT_J_inv_Re})(dm)
    pml_c2_Im = mfem.jit.vector(shape=(dim,), interface="c++",
                                params={"diag_func": detJ_JT_J_inv_Im})(dm)
    c2_Re = mfem.ScalarVectorProductCoefficient(omeg, pml_c2_Re)
    c2_Im = mfem.ScalarVectorProductCoefficient(omeg, pml_c2_Im)
    restr_c2_Re = mfem.VectorRestrictedCoefficient(c2_Re, attrPML)
    restr_c2_Im = mfem.VectorRestrictedCoefficient(c2_Im, attrPML)

    # Integrators inside the PML region
    a.AddDomainIntegrator(mfem.CurlCurlIntegrator(restr_c1_Re),
                          mfem.CurlCurlIntegrator(restr_c1_Im))
    a.AddDomainIntegrator(mfem.VectorFEMassIntegrator(restr_c2_Re),
                          mfem.VectorFEMassIntegrator(restr_c2_Im))

    # 13. Assemble the bilinear form and the corresponding linear system,
    #     applying any necessary transformations such as: assembly, eliminating
    #     boundary conditions, applying conforming constraints for
    #     non-conforming AMR, etc.
    if pa:
        a.SetAssemblyLevel(mfem.AssemblyLevel.PARTIAL)
    a.Assemble(0)

    A = mfem.OperatorPtr()
    B = mfem.Vector()
    X = mfem.Vector()
    a.FormLinearSystem(ess_tdof_list, x, b, A, X, B)

    # 14a. Set up the Bilinear form a(.,.) for the preconditioner
    #
    #    In Comp
    #    Domain:   1/mu (Curl E, Curl F) + omega^2 * epsilon (E,F)
    #
    #    In PML:   1/mu (abs(1/det(J) J^T J) Curl E, Curl F)
    #              + omega^2 * epsilon (abs(det(J) * (J^T J)^-1) * E, F)

    umf_solver = False
    if pa or not umf_solver:
        absomeg = mfem.ConstantCoefficient(omega**2 * epsilon)
        restr_absomeg = mfem.RestrictedCoefficient(absomeg, attr)

        prec = mfem.BilinearForm(fespace)
        prec.AddDomainIntegrator(mfem.CurlCurlIntegrator(restr_muinv))
        prec.AddDomainIntegrator(mfem.VectorFEMassIntegrator(restr_absomeg))

        pml_c1_abs = mfem.jit.vector(shape=(cdim,),
                                     params={
                                         "diag_func": detJ_inv_JT_J_abs, "dim": cdim, },
                                     interface="c++")(dm)
        c1_abs = mfem.ScalarVectorProductCoefficient(muinv, pml_c1_abs)
        restr_c1_abs = mfem.VectorRestrictedCoefficient(c1_abs, attrPML)

        pml_c2_abs = mfem.jit.vector(shape=(dim,),
                                     params={
                                         "diag_func": detJ_JT_J_inv_abs, "dim": dim},
                                     interface="c++")(dm)
        c2_abs = mfem.ScalarVectorProductCoefficient(absomeg, pml_c2_abs)
        restr_c2_abs = mfem.VectorRestrictedCoefficient(c2_abs, attrPML)

        prec.AddDomainIntegrator(mfem.CurlCurlIntegrator(restr_c1_abs))
        prec.AddDomainIntegrator(mfem.VectorFEMassIntegrator(restr_c2_abs))

        if pa:
            prec.SetAssemblyLevel(mfem.AssemblyLevel.PARTIAL)
        prec.Assemble()

        # 14b. Define and apply a GMRES solver for AU=B with a block diagonal
        #      preconditioner based on the Gauss-Seidel or Jacobi sparse smoother.
        offsets = intArray([0, fespace.GetTrueVSize(), fespace.GetTrueVSize()])
        offsets.PartialSum()

        s = -1.0 if conv == mfem.ComplexOperator.HERMITIAN else 1.0
        if pa:
            # Jacobi Smoother
            d00 = mfem.OperatorJacobiSmoother(prec, ess_tdof_list)
            d11 = mfem.ScaledOperator(d00, s)
            pc_r = d00
            pc_i = d11
        else:
            PCOpAh = mfem.OperatorPtr()
            prec.SetDiagonalPolicy(mfem.Operator.DIAG_ONE)
            prec.FormSystemMatrix(ess_tdof_list, PCOpAh)

            # Gauss-Seidel Smoother
            gs00 = mfem.GSSmoother(PCOpAh.AsSparseMatrix())
            gs11 = mfem.ScaledOperator(gs00, s)
            pc_r = gs00
            pc_i = gs11

        BlockDP = mfem.BlockDiagonalPreconditioner(offsets)
        BlockDP.SetDiagonalBlock(0, pc_r)
        BlockDP.SetDiagonalBlock(1, pc_i)

        gmres = mfem.GMRESSolver()
        gmres.SetPrintLevel(1)
        gmres.SetKDim(200)
        gmres.SetMaxIter(5000 if pa else 2000)
        # gmres.SetMaxIter(1)
        gmres.SetRelTol(1e-5)
        gmres.SetAbsTol(0.0)
        gmres.SetOperator(A.Ptr())
        gmres.SetPreconditioner(BlockDP)
        gmres.Mult(B, X)

    # 15. Recover the solution as a finite element grid function and compute the
    #     errors if the exact solution is known.
    a.RecoverFEMSolution(X, b, x)

    order_quad = max([2, 2 * order + 1])
    birs = [mfem.IntRules.Get(i, order_quad)
            for i in range(mfem.Geometry.NumGeom)]

    E_ex_Re = None
    E_ex_Im = None

    # If exact is known compute the error
    if exact_known:
        E_ex_Re = mfem.jit.vector(
            params={"exact_solution": exact_solution, "sdim": dim})(E_exact_Re)
        E_ex_Im = mfem.jit.vector(
            params={"exact_solution": exact_solution, "sdim": dim})(E_exact_Im)

        L2Error_Re = x.real().ComputeL2Error(E_ex_Re, birs, pml.elems)
        L2Error_Im = x.imag().ComputeL2Error(E_ex_Im, birs, pml.elems)

        x_gf0 = mfem.ComplexGridFunction(fespace)
        x_gf0.Assign(0.0)
        norm_E_Re = x_gf0.real().ComputeL2Error(E_ex_Re, birs, pml.elems)
        norm_E_Im = x_gf0.imag().ComputeL2Error(E_ex_Im, birs, pml.elems)

        print("")
        print(" Relative Error (Re part): || E_h - E || / ||E|| = " +
              "{:g}".format(L2Error_Re / norm_E_Re))
        print(" Relative Error (Im part): || E_h - E || / ||E|| = " +
              "{:g}".format(L2Error_Im / norm_E_Im))
        print(" Total Error : " +
              "{:g}".format(sqrt(L2Error_Re*L2Error_Re + L2Error_Im*L2Error_Im)))
        print("")

    if write_files:
        mesh.Print(output_prefix + ".mesh", 8)
        x.real().Save(output_prefix + "-sol_r.gf", 8)
        x.imag().Save(output_prefix + "-sol_i.gf", 8)

    if visualization:
        keys = "keys macF\n" if dim == 3 else "keys amrRljcUUuu\n"
        if prob == "beam" and dim == 3:
            keys = "keys macFFiYYYYYYYYYYYYYYYYYY\n"
        if prob == "beam" and dim == 2:
            keys = "keys amrRljcUUuuu\n"

        sol_sock_re = mfem.socketstream("localhost", 19916)
        sol_sock_re.precision(8)
        sol_sock_re << "solution\n" << mesh << x.real() << keys
        sol_sock_re << "window_title 'Soluiton real part'"
        sol_sock_re.flush()

        sol_sock_im = mfem.socketstream("localhost", 19916)
        sol_sock_im.precision(8)
        sol_sock_im << "solution\n" << mesh << x.imag() << keys
        sol_sock_im << "window_title 'Soluiton imag part'"
        sol_sock_im.flush()

        x_t = mfem.GridFunction(fespace)
        x_t.Assign(x.real())

        sol_sock = mfem.socketstream("localhost", 19916)
        sol_sock.precision(8)
        sol_sock << "solution\n" << mesh << x_t << keys << "autoscale off\n"
        sol_sock << "window_title 'Harmonic Solution (t = 0.0T)'"
        sol_sock << "pause\n"
        sol_sock.flush()

        print("GLVis visualization paused. Press space (in the GLVis window) to resume it.")
        num_frames = 32
        i = 0

        for i in range(num_frames):
            t = (i % num_frames) / num_frames
            oss = "Harmonic Solution (t = " + str(t) + " T)"
            dd = (cos(2.0 * pi * t)*x.real().GetDataArray() +
                  sin(2.0 * pi * t)*x.imag().GetDataArray())
            x_t.Assign(dd)
            # x_t.Assign(mfem.Vector(dd))
            sol_sock << "solution\n" << mesh << x_t
            sol_sock << "window_title '" << oss << "'"
            sol_sock.flush()

    if return_result:
        return {"mesh": mesh,
                "meshfile": meshfile,
                "ref_levels": ref_levels,
                "fespace": fespace,
                "pml": pml,
                "solution": x,
                "exact_re": E_ex_Re,
                "exact_im": E_ex_Im,
                "integration_rules": birs,
                "order": order,
                "prob": prob,
                "omega": omega,
                "epsilon": epsilon,
                "mu": mu,
                "direction": direction,
                "pml_strength": pml.sigma.copy(),
                "pml_length": pml.length.copy(),
                "pml_generation": pml.generation,
                "exact_known": exact_known}


class CartesianPML:
    def __init__(self, mesh, length, sigma=None, n=2.0, c=5.0,
                 omega=None, epsilon=None, mu=None):
        self.mesh = mesh
        self.dim = mesh.Dimension()
        self.length = self._normalize_length(length)
        self.sigma = self._normalize_sigma(sigma)
        self.strength = self.sigma
        self.n = self._positive_float(n, "n")
        self.c = self._positive_float(c, "c")
        self.omega = float(globals()["omega"] if omega is None else omega)
        self.epsilon = float(globals()["epsilon"] if epsilon is None else epsilon)
        self.mu = float(globals()["mu"] if mu is None else mu)
        self.generation = 0
        self.SetBoundaries(mesh)
        self.StretchFunction = self._GenerateStretchFunction()

    @staticmethod
    def _positive_float(value, name):
        value = float(value)
        if not np.isfinite(value) or value <= 0.0:
            raise ValueError("%s must be a positive finite number" % name)
        return value

    def _normalize_length(self, length):
        length = np.asarray(length, dtype=np.float64)
        if length.ndim == 0:
            length = np.full((self.dim, 2), float(length), dtype=np.float64)
        elif length.ndim == 1 and length.size == 1:
            length = np.full((self.dim, 2), float(length[0]),
                             dtype=np.float64)
        elif length.size == self.dim:
            length = np.repeat(length.reshape(self.dim, 1), 2, axis=1)
        elif length.size == 2 * self.dim:
            length = length.reshape(self.dim, 2)
        elif length.shape != (self.dim, 2):
            raise ValueError("length must have shape (%d, 2)" % self.dim)
        if not np.all(np.isfinite(length)) or np.any(length < 0.0):
            raise ValueError("length must be finite and non-negative")
        return np.ascontiguousarray(length.copy())

    def _normalize_sigma(self, sigma):
        if sigma is None:
            return np.ones((self.dim, 2), dtype=np.float64)
        if isinstance(sigma, dict):
            values = np.ones((self.dim, 2), dtype=np.float64)
            for key, value in sigma.items():
                axis = {"x": 0, "y": 1, "z": 2}.get(str(key).lower(), key)
                if not isinstance(axis, (int, np.integer)):
                    raise ValueError("sigma key must be an axis index or "
                                     "one of x/y/z")
                if axis < 0 or axis >= self.dim:
                    raise ValueError("sigma axis is out of range")
                value = np.asarray(value, dtype=np.float64).reshape(-1)
                if value.size == 1:
                    values[axis, :] = value[0]
                elif value.size == 2:
                    values[axis, :] = value
                else:
                    raise ValueError("sigma axis must contain one or two "
                                     "values")
            sigma = values
        sigma = np.asarray(sigma, dtype=np.float64)
        if sigma.ndim == 0:
            sigma = np.full((self.dim, 2), float(sigma), dtype=np.float64)
        elif sigma.ndim == 1:
            if sigma.size == 1:
                sigma = np.full((self.dim, 2), float(sigma[0]),
                                dtype=np.float64)
            elif sigma.size == self.dim:
                sigma = np.repeat(sigma.reshape(self.dim, 1), 2, axis=1)
            elif sigma.size == 2 * self.dim:
                sigma = sigma.reshape(self.dim, 2)
            else:
                raise ValueError(
                    "sigma must contain 1, %d, or %d values" %
                    (self.dim, 2 * self.dim))
        elif sigma.shape != (self.dim, 2):
            raise ValueError("sigma must have shape (%d, 2)" % self.dim)
        if not np.all(np.isfinite(sigma)) or np.any(sigma < 0.0):
            raise ValueError("sigma must be finite and non-negative")
        return np.ascontiguousarray(sigma.copy())

    def SetBoundaries(self, mesh):
        self.mesh = mesh
        self.comp_dom_bdr = np.zeros((self.dim, 2))
        self.dom_bdr = np.zeros((self.dim, 2))
        pmin, pmax = mesh.GetBoundingBox()
        for i in range(self.dim):
            self.dom_bdr[i, 0] = pmin[i]
            self.dom_bdr[i, 1] = pmax[i]
            self.comp_dom_bdr[i, 0] = self.dom_bdr[i, 0] + self.length[i, 0]
            self.comp_dom_bdr[i, 1] = self.dom_bdr[i, 1] - self.length[i, 1]

    def SetAttributes(self, mesh):
        self.mesh = mesh
        # Initialize bdr attributes
        self.elems = mfem.intArray(mesh.GetNE())

        for i in range(mesh.GetNBE()):
            mesh.GetBdrElement(i).SetAttribute(i+1)

        #  Loop through the elements and identify which of them are in the PML
        for i in range(mesh.GetNE()):
            self.elems[i] = 1

            in_pml = False
            el = mesh.GetElement(i)

            #  Initialize attribute
            el.SetAttribute(1)
            vertices = el.GetVerticesArray()
            nrvert = len(vertices)

            # Check if any vertex is in the PML
            for iv in range(nrvert):
                vert_idx = vertices[iv]
                coords = mesh.GetVertexArray(vert_idx)

                for comp in range(self.dim):
                    if (coords[comp] > self.comp_dom_bdr[comp, 1] or
                            coords[comp] < self.comp_dom_bdr[comp, 0]):
                        in_pml = True
                        break

            if in_pml:
                self.elems[i] = 0
                el.SetAttribute(2)

        # construct attribute array in Mesh object
        mesh.SetAttributes()
        self.StretchFunction = self._GenerateStretchFunction()

    def SetLength(self, length, mesh=None):
        new_length = self._normalize_length(length)
        self.length = new_length
        target = self.mesh if mesh is None else mesh
        self.SetBoundaries(target)
        self.SetAttributes(target)
        self.generation += 1
        return self.length

    def SetStrength(self, sigma):
        new_sigma = self._normalize_sigma(sigma)
        self.sigma = new_sigma
        self.strength = self.sigma
        self.StretchFunction = self._GenerateStretchFunction()
        self.generation += 1
        return self.sigma

    def SetMedium(self, omega=None, epsilon=None, mu=None):
        if omega is not None:
            self.omega = float(omega)
        if epsilon is not None:
            self.epsilon = float(epsilon)
        if mu is not None:
            self.mu = float(mu)
        self.StretchFunction = self._GenerateStretchFunction()
        self.generation += 1

    SetSigma = SetStrength
    set_strength = SetStrength

    def _GenerateStretchFunction(self):
        sig = types.void(types.double[:], types.complex128[:])
        comp_capture = np.ascontiguousarray(self.comp_dom_bdr.copy())
        length_capture = np.ascontiguousarray(self.length.copy())
        sigma_capture = np.ascontiguousarray(self.sigma.copy())
        params = {"comp_domain_bdr": comp_capture,
                  "dim": self.dim,
                  "length": length_capture,
                  "sigma": sigma_capture,
                  "n": self.n,
                  "c": self.c,
                  "omega": self.omega,
                  "epsilon": self.epsilon,
                  "mu": self.mu}
        self._parameter_capture = (comp_capture, length_capture,
                                   sigma_capture)

        def _StretchFunction(x, dxs):
            zi = 1j

            k = omega * sqrt(epsilon * mu)

            # Stretch in each direction independently.  In a corner both
            # factors are retained; they must not be averaged or merged.
            for i in range(dim):
                dxs[i] = 1.0
                if length[i, 1] > 0.0 and x[i] >= comp_domain_bdr[i, 1]:
                    coeff = n * c * sigma[i, 1] / k / length[i, 1]**n
                    dxs[i] = (1.0 + zi * coeff *
                              abs((x[i] - comp_domain_bdr[i, 1])**(n-1.0)))
                if length[i, 0] > 0.0 and x[i] <= comp_domain_bdr[i, 0]:
                    coeff = n * c * sigma[i, 0] / k / length[i, 0]**n
                    dxs[i] = (1.0 + zi * coeff *
                              abs((x[i] - comp_domain_bdr[i, 0])**(n-1.0)))

        func = mfem.jit.func(sig, params=params)(_StretchFunction)
        return func

    def EvaluateStretch(self, x):
        x = np.ascontiguousarray(np.asarray(x, dtype=np.float64))
        if x.shape != (self.dim,):
            raise ValueError("x must have shape (%d,)" % self.dim)
        out = np.empty(self.dim, dtype=np.complex128)
        self.StretchFunction(x, out)
        return out

    def Parameters(self):
        return {"length": self.length.copy(),
                "sigma": self.sigma.copy(),
                "n": self.n,
                "c": self.c,
                "omega": self.omega,
                "epsilon": self.epsilon,
                "mu": self.mu,
                "comp_domain_bdr": self.comp_dom_bdr.copy(),
                "generation": self.generation}

#
#  functions (these are JITed using Numba insdie run())
#


def source(x, out):
    center = np.zeros(dim)
    r = 0
    for i in range(dim):
        center[i] = 0.5 * (comp_domain_bdr[i, 0] + comp_domain_bdr[i, 1])
        r += (x[i] - center[i])**2
        out[i] = 0

    n = 5.0 * omega * sqrt(epsilon * mu) / pi
    coeff = n**2 / pi
    alpha = -n**2 * r

    out[0] = coeff * exp(alpha)


def source_plane_re(x, out):
    center = np.zeros(dim)
    r = 0.0
    for i in range(dim):
        center[i] = (comp_domain_bdr[i, 0] +
                     0.30 * (comp_domain_bdr[i, 1] - comp_domain_bdr[i, 0]))
        r += (x[i] - center[i])**2
    min_width = comp_domain_bdr[0, 1] - comp_domain_bdr[0, 0]
    for i in range(dim):
        width = comp_domain_bdr[i, 1] - comp_domain_bdr[i, 0]
        if width < min_width:
            min_width = width
    n = 4.0 / min_width
    coeff = n**2 / pi
    alpha = -n**2 * r
    k = omega * sqrt(epsilon * mu)
    phase = 0.0
    for i in range(dim):
        phase += plane_direction[i] * (x[i] - center[i])
    phase *= k
    if dim == 1:
        ax = 1.0
        ay = 0.0
        az = 0.0
    elif dim == 2:
        ax = -plane_direction[1]
        ay = plane_direction[0]
        az = 0.0
    else:
        dxy = sqrt(plane_direction[0] * plane_direction[0] +
                   plane_direction[1] * plane_direction[1])
        if dxy > 1e-12:
            ax = plane_direction[1] / dxy
            ay = -plane_direction[0] / dxy
            az = 0.0
        else:
            ax = 1.0
            ay = 0.0
            az = 0.0
    value = coeff * exp(alpha) * (plane_amplitude_real * cos(phase) -
                                  plane_amplitude_imag * sin(phase))
    out[0] = value * ax
    if dim > 1:
        out[1] = value * ay
    if dim > 2:
        out[2] = value * az


def source_plane_im(x, out):
    center = np.zeros(dim)
    r = 0.0
    for i in range(dim):
        center[i] = (comp_domain_bdr[i, 0] +
                     0.30 * (comp_domain_bdr[i, 1] - comp_domain_bdr[i, 0]))
        r += (x[i] - center[i])**2
    min_width = comp_domain_bdr[0, 1] - comp_domain_bdr[0, 0]
    for i in range(dim):
        width = comp_domain_bdr[i, 1] - comp_domain_bdr[i, 0]
        if width < min_width:
            min_width = width
    n = 4.0 / min_width
    coeff = n**2 / pi
    alpha = -n**2 * r
    k = omega * sqrt(epsilon * mu)
    phase = 0.0
    for i in range(dim):
        phase += plane_direction[i] * (x[i] - center[i])
    phase *= k
    if dim == 1:
        ax = 1.0
        ay = 0.0
        az = 0.0
    elif dim == 2:
        ax = -plane_direction[1]
        ay = plane_direction[0]
        az = 0.0
    else:
        dxy = sqrt(plane_direction[0] * plane_direction[0] +
                   plane_direction[1] * plane_direction[1])
        if dxy > 1e-12:
            ax = plane_direction[1] / dxy
            ay = -plane_direction[0] / dxy
            az = 0.0
        else:
            ax = 1.0
            ay = 0.0
            az = 0.0
    value = coeff * exp(alpha) * (plane_amplitude_real * sin(phase) +
                                  plane_amplitude_imag * cos(phase))
    out[0] = value * ax
    if dim > 1:
        out[1] = value * ay
    if dim > 2:
        out[2] = value * az


def maxwell_solution(x, E, sdim):
    # Initialize
    for i in range(sdim):
        E[i] = 0.0
    zi = 1j
    k = omega * sqrt(epsilon * mu)

    if prob == "disc" or prob == "lshape" or prob == "fichera":
        shift = np.zeros(sdim)
        if prob == "fichera":
            shift += 1.0
        elif prob == "disc":
            shift -= 0.5
        else:
            shift -= 1.0

        if sdim == 2:
            x0 = x[0] + shift[0]
            x1 = x[1] + shift[1]
            r = sqrt(x0 * x0 + x1 * x1)
            beta = k * r

            # Bessel functions
            Ho = jn(0.0, beta) + zi * yn(0, beta)
            Ho_r = -k * (jn(1.0, beta) + zi * yn(1, beta))
            Ho_rr = -k * k * (1.0 / beta *
                              (jn(1., beta) + zi * yn(1, beta)) -
                              (jn(2., beta) + zi * yn(2, beta)))

            # First derivatives
            r_x = x0 / r
            r_y = x1 / r
            r_xy = -(r_x / r) * r_y
            r_xx = (1.0 / r) * (1.0 - r_x * r_x)

            val = 0.25 * zi * Ho
            val_xx = 0.25 * zi * (r_xx * Ho_r + r_x * r_x * Ho_rr)
            val_xy = 0.25 * zi * (r_xy * Ho_r + r_x * r_y * Ho_rr)
            E[0] = zi / k * (k * k * val + val_xx)
            E[1] = zi / k * val_xy
        elif sdim == 3:
            x0 = x[0] + shift[0]
            x1 = x[1] + shift[1]
            x2 = x[2] + shift[2]
            r = sqrt(x0 * x0 + x1 * x1 + x2 * x2)

            r_x = x0 / r
            r_y = x1 / r
            r_z = x2 / r

            r_xx = (1.0 / r) * (1.0 - r_x * r_x)
            r_yx = -(r_y / r) * r_x
            r_zx = -(r_z / r) * r_x

            val = exp(zi * k * r) / r
            val_r = val / r * (zi * k * r - 1.0)
            val_rr = val / (r * r) * (-k * k * r * r
                                      - 2.0 * zi * k * r + 2.0)

            val_xx = val_rr * r_x * r_x + val_r * r_xx
            val_yx = val_rr * r_x * r_y + val_r * r_yx
            val_zx = val_rr * r_x * r_z + val_r * r_zx

            alpha = zi * k / 4.0 / pi / k / k

            E[0] = alpha * (k * k * val + val_xx)
            E[1] = alpha * val_yx
            E[2] = alpha * val_zx
        else:
            pass
    elif prob == 'beam':
        # T_10 mode
        if sdim == 3:
            k10 = sqrt(k * k - pi*pi)
            E[1] = -zi * k / pi * sin(pi*x[2])*exp(zi * k10 * x[0])
        elif sdim == 2:
            E[1] = -zi * k / pi * exp(zi * k * x[0])
        else:
            pass
    elif prob == 'plane':
        d = plane_direction
        amp = plane_amplitude_real + 1j * plane_amplitude_imag
        if sdim == 2:
            ax = -d[1]
            ay = d[0]
            phase = k * (d[0] * x[0] + d[1] * x[1])
            E[0] = amp * ax * exp(zi * phase)
            E[1] = amp * ay * exp(zi * phase)
        elif sdim == 3:
            dxy = sqrt(d[0] * d[0] + d[1] * d[1])
            if dxy > 1e-12:
                ax = d[1] / dxy
                ay = -d[0] / dxy
                az = 0.0
            else:
                ax = 1.0
                ay = 0.0
                az = 0.0
            phase = k * (d[0] * x[0] + d[1] * x[1] + d[2] * x[2])
            E[0] = amp * ax * exp(zi * phase)
            E[1] = amp * ay * exp(zi * phase)
            E[2] = amp * az * exp(zi * phase)
        else:
            pass
    else:
        pass


def E_exact_Re(x, E):
    sdim = len(x)
    E_ = np.empty(sdim, dtype=np.complex128)
    exact_solution(x, E_, sdim)
    for i in range(sdim):
        E[i] = E_[i].real


def E_exact_Im(x, E):
    sdim = len(x)
    E_ = np.empty(sdim, dtype=np.complex128)
    exact_solution(x, E_, sdim)
    for i in range(sdim):
        E[i] = E_[i].imag


def E_bdr_data_Re(x, E):
    sdim = len(x)
    for i in range(sdim):
        E[i] = 0.0
    in_pml = False

    if not plane_bc:
        for i in range(sdim):
            # check if in PML
            if ((x[i] - comp_domain_bdr[i, 0]) < 0.0 or
                    (x[i] - comp_domain_bdr[i, 1]) > 0.0):
                in_pml = True
                break
    if plane_bc or not in_pml:
        E_ = np.empty(sdim, dtype=np.complex128)
        exact_solution(x, E_, sdim)
        for i in range(sdim):
            E[i] = E_[i].real


def E_bdr_data_Im(x, E):
    sdim = len(x)
    for i in range(sdim):
        E[i] = 0.0
    in_pml = False

    if not plane_bc:
        for i in range(sdim):
            # check if in PML
            if ((x[i] - comp_domain_bdr[i, 0]) < 0.0 or
                    (x[i] - comp_domain_bdr[i, 1]) > 0.0):
                in_pml = True
                break
    if plane_bc or not in_pml:
        E_ = np.empty(sdim, dtype=np.complex128)
        exact_solution(x, E_, sdim)
        for i in range(sdim):
            E[i] = E_[i].imag


def detJ_JT_J_inv_Re_f(x, D):
    dxs = np.empty(dim, dtype=np.complex128)
    det = complex(1.0)
    StretchFunction(x, dxs)
    for i in range(dim):
        det *= dxs[i]
    for i in range(dim):
        D[i] = (det / (dxs[i]**2)).real
    # print(D)


def detJ_JT_J_inv_Im_f(x, D):
    dxs = np.empty(dim, dtype=np.complex128)
    det = complex(1.0)
    StretchFunction(x, dxs)
    for i in range(dim):
        det *= dxs[i]
    for i in range(dim):
        D[i] = (det / (dxs[i]**2)).imag
    # print("imag", D)


def detJ_JT_J_inv_abs_f(x, D):
    dxs = np.empty(dim, dtype=np.complex128)
    det = complex(1.0)
    StretchFunction(x, dxs)
    for i in range(dim):
        det *= dxs[i]
    for i in range(dim):
        D[i] = abs(det / (dxs[i]**2))


def detJ_inv_JT_J_Re_f(x, D):
    dxs = np.empty(dim, dtype=np.complex128)
    det = 1.0
    StretchFunction(x, dxs)
    for i in range(dim):
        det *= dxs[i]
    # in the 2D case the coefficient is scalar 1/det(J)
    if dim == 2:
        D[0] = (1.0 / det).real
    else:
        for i in range(dim):
            D[i] = (dxs[i]**2 / det).real


def detJ_inv_JT_J_Im_f(x, D):
    dxs = np.empty(dim, dtype=np.complex128)
    det = 1.0
    StretchFunction(x, dxs)
    for i in range(dim):
        det *= dxs[i]
    # in the 2D case the coefficient is scalar 1/det(J)
    if dim == 2:
        D[0] = (1.0 / det).imag
    else:
        for i in range(dim):
            D[i] = (dxs[i]**2 / det).imag


def detJ_inv_JT_J_abs_f(x, D):
    dxs = np.empty(dim, dtype=np.complex128)
    det = 1.0
    StretchFunction(x, dxs)
    for i in range(dim):
        det *= dxs[i]
    # in the 2D case the coefficient is scalar 1/det(J)
    if dim == 2:
        D[0] = abs(1.0 / det)
    else:
        for i in range(dim):
            D[i] = abs(dxs[i]**2 / det)


def _jsonable(value):
    if isinstance(value, dict):
        return {str(k): _jsonable(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_jsonable(v) for v in value]
    if isinstance(value, np.ndarray):
        return _jsonable(value.tolist())
    if isinstance(value, (np.floating, np.integer)):
        return value.item()
    if isinstance(value, (np.complexfloating, complex)):
        return {"real": float(value.real), "imag": float(value.imag)}
    return value


def resolve_pml_strength(dim, pml_strength=None, axis_strength=None):
    if isinstance(pml_strength, dict):
        axis_strength = dict(pml_strength)
        pml_strength = None
    if pml_strength is None:
        out = np.ones((dim, 2), dtype=np.float64)
    else:
        value = np.asarray(pml_strength, dtype=np.float64)
        if value.ndim == 0:
            out = np.full((dim, 2), float(value), dtype=np.float64)
        elif value.ndim == 1 and value.size == 1:
            out = np.full((dim, 2), float(value[0]), dtype=np.float64)
        elif value.size == dim:
            out = np.repeat(value.reshape(dim, 1), 2, axis=1)
        elif value.size == 2 * dim:
            out = value.reshape(dim, 2).copy()
        else:
            raise ValueError("pml_strength must contain 1, %d, or %d values"
                             % (dim, 2 * dim))
    axis_strength = axis_strength or {}
    for axis, value in axis_strength.items():
        if value is None:
            continue
        if isinstance(axis, str):
            axis = {"x": 0, "y": 1, "z": 2}.get(axis.lower(), axis)
        if not isinstance(axis, (int, np.integer)):
            raise ValueError("axis strength key must be an axis index or "
                             "one of x/y/z")
        if axis < 0 or axis >= dim:
            raise ValueError("axis strength index is out of range for "
                             "dimension %d" % dim)
        value = np.asarray(value, dtype=np.float64).reshape(-1)
        if value.size == 1:
            out[axis, :] = value[0]
        elif value.size == 2:
            out[axis, :] = value
        else:
            raise ValueError("axis strength must contain one or two values")
    if not np.all(np.isfinite(out)) or np.any(out < 0.0):
        raise ValueError("pml_strength must be finite and non-negative")
    return out


def _element_centers(mesh):
    centers = np.empty((mesh.GetNE(), mesh.Dimension()), dtype=np.float64)
    for i in range(mesh.GetNE()):
        vertices = mesh.GetElement(i).GetVerticesArray()
        coords = np.asarray([mesh.GetVertexArray(v) for v in vertices],
                            dtype=np.float64)
        centers[i, :] = np.mean(coords, axis=0)
    return centers


def build_probe_regions(comp_domain_bdr, observation_margin=0.20,
                        probe_width=0.25, corner_size=None):
    comp_domain_bdr = np.asarray(comp_domain_bdr, dtype=np.float64)
    dim = comp_domain_bdr.shape[0]
    inner0 = comp_domain_bdr[:, 0]
    inner1 = comp_domain_bdr[:, 1]
    widths = inner1 - inner0
    if np.any(widths <= 0.0):
        raise ValueError("computational domain has non-positive width")
    min_width = float(np.min(widths))
    margin = np.clip(float(observation_margin), 0.0, 0.45) * min_width
    strip = np.clip(float(probe_width), 0.01, 0.49) * min_width
    if corner_size is None:
        corner_size = probe_width
    corner = np.clip(float(corner_size), 0.01, 0.49) * min_width
    corner = min(corner, strip)

    main = (inner0 + margin, inner1 - margin)
    regions = {"main": (main[0], main[1]), "full": (inner0.copy(),
                                                    inner1.copy())}
    if dim == 2:
        x0, x1 = float(inner0[0]), float(inner1[0])
        y0, y1 = float(inner0[1]), float(inner1[1])
        edge_y0 = y0 + corner
        edge_y1 = y1 - corner
        edge_x0 = x0 + corner
        edge_x1 = x1 - corner
        regions["edge_x_minus"] = (np.array([x0, edge_y0]),
                                   np.array([x0 + strip, edge_y1]))
        regions["edge_x_plus"] = (np.array([x1 - strip, edge_y0]),
                                  np.array([x1, edge_y1]))
        regions["edge_y_minus"] = (np.array([edge_x0, y0]),
                                   np.array([edge_x1, y0 + strip]))
        regions["edge_y_plus"] = (np.array([edge_x0, y1 - strip]),
                                  np.array([edge_x1, y1]))
        regions["corner_ll"] = (np.array([x0, y0]),
                                np.array([x0 + corner, y0 + corner]))
        regions["corner_lr"] = (np.array([x1 - corner, y0]),
                                np.array([x1, y0 + corner]))
        regions["corner_ul"] = (np.array([x0, y1 - corner]),
                                np.array([x0 + corner, y1]))
        regions["corner_ur"] = (np.array([x1 - corner, y1 - corner]),
                                np.array([x1, y1]))
    else:
        lo = inner0 + corner
        hi = inner1 - corner
        regions["edge_x_minus"] = (np.array([inner0[0], lo[1], lo[2]]),
                                   np.array([inner0[0] + strip, hi[1], hi[2]]))
        regions["edge_x_plus"] = (np.array([hi[0], lo[1], lo[2]]),
                                  np.array([inner1[0], hi[1], hi[2]]))
        regions["edge_y_minus"] = (np.array([lo[0], inner0[1], lo[2]]),
                                   np.array([hi[0], inner0[1] + strip, hi[2]]))
        regions["edge_y_plus"] = (np.array([lo[0], hi[1], lo[2]]),
                                  np.array([hi[0], inner1[1], hi[2]]))
        for name, base in (("corner_ll", (inner0[0], inner0[1])),
                           ("corner_lr", (inner1[0], inner0[1])),
                           ("corner_ul", (inner0[0], inner1[1])),
                           ("corner_ur", (inner1[0], inner1[1]))):
            base = np.array([base[0], base[1], inner0[2]])
            regions[name] = (base, base + np.array([corner, corner, corner]))
    return regions


def _select_region(centers, bounds, allow_fallback=True):
    lo, hi = bounds
    mask = np.all((centers >= lo) & (centers <= hi), axis=1)
    elems = np.flatnonzero(mask)
    fallback = False
    if elems.size == 0 and allow_fallback:
        target = 0.5 * (lo + hi)
        distance = np.maximum(lo - centers, 0.0) + np.maximum(
            centers - hi, 0.0)
        elems = np.array([int(np.argmin(np.linalg.norm(distance, axis=1)))])
        fallback = True
    return elems.astype(np.int32), fallback


def _grid_function_norm(result, data, elems):
    gf = mfem.GridFunction(result["fespace"])
    gf.Assign(np.ascontiguousarray(data))
    zero = mfem.ConstantCoefficient(0.0)
    marker = np.zeros(result["mesh"].GetNE(), dtype=np.int32)
    marker[np.asarray(elems, dtype=np.int32)] = 1
    return gf.ComputeL2Error(zero, result["integration_rules"],
                             mfem.intArray(marker.tolist()))


def _component_norms(result, real_data, imag_data, elems):
    norm_re = _grid_function_norm(result, real_data, elems)
    norm_im = _grid_function_norm(result, imag_data, elems)
    return norm_re * norm_re + norm_im * norm_im


def region_metrics(result, reference, elems):
    x = result["solution"]
    xr = np.asarray(x.real().GetDataArray(), dtype=np.float64)
    xi = np.asarray(x.imag().GetDataArray(), dtype=np.float64)
    rr = np.asarray(reference.real().GetDataArray(), dtype=np.float64)
    ri = np.asarray(reference.imag().GetDataArray(), dtype=np.float64)
    n_u = _component_norms(result, xr, xi, elems)
    n_r = _component_norms(result, rr, ri, elems)
    d0 = _component_norms(result, xr - rr, xi - ri, elems)
    d1 = _component_norms(result, xr + ri, xi - rr, elems)
    re_inner = 0.5 * (n_u + n_r - d0)
    im_inner = 0.5 * (n_u + n_r - d1)
    phase = float(np.arctan2(im_inner, re_inner)) if n_u > 0.0 else 0.0
    real_rel = (_component_norms(result, xr - rr, np.zeros_like(xi), elems)
                / max(_component_norms(result, rr, np.zeros_like(ri), elems),
                      1e-300))
    imag_rel = (_component_norms(result, np.zeros_like(xr), xi - ri, elems)
                / max(_component_norms(result, np.zeros_like(rr), ri, elems),
                      1e-300))
    return {"rel_l2": float(np.sqrt(d0 / max(n_r, 1e-300)))
            if n_r > 0.0 else float(np.sqrt(d0)),
            "phase_rad": phase,
            "real_rel_l2": float(np.sqrt(max(real_rel, 0.0))),
            "imag_rel_l2": float(np.sqrt(max(imag_rel, 0.0))),
            "norm_solution": float(np.sqrt(n_u)),
            "norm_reference": float(np.sqrt(n_r))}


def _sample_field(gf, result, elems):
    if elems.size == 0:
        return None
    elem = int(elems[0])
    geom = result["mesh"].GetElementBaseGeometry(elem)
    ip = mfem.Geometries.GetCenter(geom)
    vdim = result["fespace"].GetVDim()
    value = mfem.Vector(vdim)
    try:
        try:
            returned = gf.GetVectorValue(elem, ip)
            if hasattr(returned, "GetDataArray"):
                value = returned
            else:
                gf.GetVectorValue(elem, ip, value)
        except TypeError:
            gf.GetVectorValue(elem, ip, value)
    except Exception:
        return None
    return np.asarray(value.GetDataArray()).astype(float).tolist()


def exact_reference(result):
    if not result["exact_known"] or result["exact_re"] is None:
        return None
    ref = mfem.ComplexGridFunction(result["fespace"])
    ref.ProjectCoefficient(result["exact_re"], result["exact_im"])
    return ref


def load_reference_grid_function(result, real_path, imag_path):
    ref = mfem.ComplexGridFunction(result["fespace"])
    try:
        ref.real().Load(real_path)
        ref.imag().Load(imag_path)
    except Exception:
        real_gf = mfem.GridFunction(result["mesh"], real_path)
        imag_gf = mfem.GridFunction(result["mesh"], imag_path)
        if real_gf.Size() != ref.real().Size():
            raise ValueError("reference GridFunction has incompatible size")
        ref.real().Assign(real_gf.GetDataArray())
        ref.imag().Assign(imag_gf.GetDataArray())
    return ref


def analyze_result(result, reference=None, observation_margin=0.20,
                   probe_width=0.25, corner_size=None):
    if reference is None:
        reference = exact_reference(result)
    if reference is None:
        raise ValueError("a reference grid function is required")
    regions = build_probe_regions(result["pml"].comp_dom_bdr,
                                  observation_margin=observation_margin,
                                  probe_width=probe_width,
                                  corner_size=corner_size)
    centers = _element_centers(result["mesh"])
    probes = {}
    for name, bounds in regions.items():
        elems, fallback = _select_region(centers, bounds)
        item = region_metrics(result, reference, elems)
        item["n_elements"] = int(elems.size)
        item["fallback_element"] = bool(fallback)
        sample_re = _sample_field(result["solution"].real(), result, elems)
        sample_im = _sample_field(result["solution"].imag(), result, elems)
        item["sample"] = (None if sample_re is None or sample_im is None
                          else {"element": int(elems[0]),
                                "real": sample_re,
                                "imag": sample_im})
        probes[name] = item
    probes["edge_x"] = _max_probe(probes, ("edge_x_minus", "edge_x_plus"))
    probes["edge_y"] = _max_probe(probes, ("edge_y_minus", "edge_y_plus"))
    probes["corner"] = _max_probe(probes, ("corner_ll", "corner_lr",
                                           "corner_ul", "corner_ur"))
    probes["edge"] = _max_probe(probes, ("edge_x", "edge_y"))
    return {"observation_margin": observation_margin,
            "probe_width": probe_width,
            "corner_size": corner_size,
            "probes": probes}


def _max_probe(probes, names):
    item = dict(probes[names[0]])
    item["max_rel_l2"] = max(probes[n]["rel_l2"] for n in names)
    item["max_phase_rad"] = max(abs(probes[n]["phase_rad"]) for n in names)
    item["rel_l2"] = item["max_rel_l2"]
    item["sources"] = list(names)
    return item


def result_config(result):
    return {"meshfile": result["meshfile"],
            "order": result["order"],
            "ref_levels": result["ref_levels"],
            "prob": result["prob"],
            "direction": None if result["direction"] is None
            else result["direction"].tolist(),
            "omega": float(result["omega"]),
            "epsilon": float(result["epsilon"]),
            "mu": float(result["mu"]),
            "pml_length": result["pml_length"].tolist(),
            "pml_strength": result["pml_strength"].tolist(),
            "pml_generation": int(result["pml_generation"])}


def compare_result_summaries(before, after):
    out = {}
    for key in ("main", "edge_x", "edge_y", "corner", "edge"):
        b = before["probes"][key]["rel_l2"]
        a = after["probes"][key]["rel_l2"]
        out[key] = {"before": float(b), "after": float(a),
                    "delta": float(a - b),
                    "ratio": float(a / b) if b != 0.0 else None}
    return out


def compare_json_files(before_path, after_path):
    import json
    with open(before_path, "r", encoding="utf-8") as handle:
        before = json.load(handle)
    with open(after_path, "r", encoding="utf-8") as handle:
        after = json.load(handle)
    return {"before": str(before_path),
            "after": str(after_path),
            "probes": compare_result_summaries(before, after),
            "before_config": before.get("config"),
            "after_config": after.get("config")}


class PMLStudy:
    def __init__(self, meshfile="", order=1, ref_levels=0, pml_length=None,
                 omega_value=None, epsilon_value=None, mu_value=None,
                 prob_value=None, device_config="cpu"):
        self.meshfile = meshfile
        self.order = order
        self.ref_levels = ref_levels
        self.pml_length = pml_length
        self.omega_value = (omega if omega_value is None else omega_value)
        self.epsilon_value = (epsilon if epsilon_value is None
                              else epsilon_value)
        self.mu_value = mu if mu_value is None else mu_value
        self.prob_value = prob if prob_value is None else prob_value
        self.device_config = device_config
        self.previous = None
        self.reference_cache = {}

    def run_case(self, pml_strength=None, direction=None, reference=None,
                 axis_strength=None,
                 observation_margin=0.20, probe_width=0.25, corner_size=None,
                 herm_conv=True, pa=False, reference_factor=4.0):
        global prob, omega, epsilon, mu
        prob = self.prob_value
        omega = self.omega_value
        epsilon = self.epsilon_value
        mu = self.mu_value
        result = run(meshfile=self.meshfile, order=self.order,
                     ref_levels=self.ref_levels, visualization=0,
                     herm_conv=herm_conv, device_config=self.device_config,
                     pa=pa, pml_strength=pml_strength,
                     axis_strength=axis_strength,
                     pml_length=self.pml_length, direction=direction,
                     write_files=False, return_result=True)
        reference_gf = None
        reference = reference or "auto"
        if reference == "auto":
            reference = ("analytic" if result["exact_known"]
                         else "strong-pml")
        if reference == "analytic":
            reference_gf = exact_reference(result)
        elif isinstance(reference, (tuple, list)) and len(reference) == 2:
            reference_gf = load_reference_grid_function(result, reference[0],
                                                        reference[1])
        elif reference in ("strong-pml", "wide-pml"):
            reference_gf = self._strong_reference(result, reference_factor)
        else:
            raise ValueError("reference must be 'analytic', 'strong-pml', "
                             "'auto', or (real_path, imag_path)")
        summary = {"config": result_config(result),
                   "probes": analyze_result(
                       result, reference=reference_gf,
                       observation_margin=observation_margin,
                       probe_width=probe_width,
                       corner_size=corner_size)["probes"]}
        if self.previous is not None:
            summary["previous"] = {
                "config": self.previous["summary"]["config"],
                "probes": compare_result_summaries(
                    self.previous["summary"], summary)}
            previous_gf = mfem.ComplexGridFunction(result["fespace"])
            previous_gf.real().Assign(self.previous["real"])
            previous_gf.imag().Assign(self.previous["imag"])
            regions = build_probe_regions(
                result["pml"].comp_dom_bdr,
                observation_margin=observation_margin,
                probe_width=probe_width,
                corner_size=corner_size)
            centers = _element_centers(result["mesh"])
            summary["previous"]["solution_difference"] = {}
            for name in ("main", "edge_x_minus", "edge_x_plus",
                         "edge_y_minus", "edge_y_plus", "corner_ll",
                         "corner_lr", "corner_ul", "corner_ur"):
                elems, _ = _select_region(centers, regions[name])
                summary["previous"]["solution_difference"][name] = \
                    region_metrics(result, previous_gf, elems)["rel_l2"]
        self.previous = {
            "real": np.asarray(result["solution"].real().GetDataArray(),
                               dtype=np.float64).copy(),
            "imag": np.asarray(result["solution"].imag().GetDataArray(),
                               dtype=np.float64).copy(),
            "summary": summary}
        return summary

    def _strong_reference(self, result, factor):
        direction = result["direction"]
        direction_key = (() if direction is None
                         else tuple(np.round(direction, 12).tolist()))
        key = (direction_key, float(factor),
               tuple(np.round(result["pml_length"].reshape(-1), 12).tolist()))
        if key not in self.reference_cache:
            self.reference_cache.clear()
            strength = np.full(result["pml_strength"].shape, float(factor))
            reference_result = run(
                meshfile=result["meshfile"], order=result["order"],
                ref_levels=result["ref_levels"], visualization=0,
                pml_strength=strength, pml_length=result["pml_length"],
                direction=direction, write_files=False, return_result=True)
            self.reference_cache[key] = (
                np.asarray(reference_result["solution"].real()
                           .GetDataArray(), dtype=np.float64).copy(),
                np.asarray(reference_result["solution"].imag()
                           .GetDataArray(), dtype=np.float64).copy())
        real_data, imag_data = self.reference_cache[key]
        reference_gf = mfem.ComplexGridFunction(result["fespace"])
        reference_gf.real().Assign(real_data)
        reference_gf.imag().Assign(imag_data)
        return reference_gf

    def close(self):
        self.previous = None
        self.reference_cache.clear()
        import gc
        gc.collect()

    def __del__(self):
        try:
            self.close()
        except Exception:
            pass


def run_self_check(meshfile="inline-quad.mesh", order=1, ref_levels=1,
                   observation_margin=0.20, probe_width=0.25, output=None):
    global prob, omega, epsilon, mu
    prob = "plane"
    omega = 2.0 * pi * 5.0
    epsilon = 1.0
    mu = 1.0
    study = PMLStudy(meshfile=meshfile, order=order, ref_levels=ref_levels,
                     omega_value=omega, epsilon_value=epsilon, mu_value=mu)
    diagonal = np.array([1.0, 1.0])
    normal = np.array([1.0, 0.0])
    cases = {}
    cases["normal_symmetric"] = study.run_case(
        np.ones((2, 2)), normal, observation_margin=observation_margin,
        probe_width=probe_width)
    cases["oblique_symmetric"] = study.run_case(
        np.ones((2, 2)), diagonal, observation_margin=observation_margin,
        probe_width=probe_width)
    cases["oblique_x_off"] = study.run_case(
        np.array([[0.0, 0.0], [1.0, 1.0]]), diagonal,
        observation_margin=observation_margin, probe_width=probe_width)
    cases["oblique_y_off"] = study.run_case(
        np.array([[1.0, 1.0], [0.0, 0.0]]), diagonal,
        observation_margin=observation_margin, probe_width=probe_width)
    symmetry = cases["oblique_symmetric"]["probes"]
    x_off = cases["oblique_x_off"]["probes"]
    y_off = cases["oblique_y_off"]["probes"]
    normal_phase = cases["normal_symmetric"]["probes"]["main"]["phase_rad"]
    values = [x_off["edge_x"]["rel_l2"], x_off["edge_y"]["rel_l2"],
              y_off["edge_x"]["rel_l2"], y_off["edge_y"]["rel_l2"],
              x_off["corner"]["rel_l2"], y_off["corner"]["rel_l2"]]
    if not np.all(np.isfinite(values)):
        raise AssertionError("non-finite probe value")
    checks = {
        "normal_phase_is_symmetric": bool(abs(normal_phase) < 0.5),
        "disable_x_increases_x_edge": bool(
            x_off["edge_x"]["rel_l2"] > symmetry["edge_x"]["rel_l2"]),
        "disable_y_increases_y_edge": bool(
            y_off["edge_y"]["rel_l2"] > symmetry["edge_y"]["rel_l2"]),
        "corner_is_separate": bool(
            abs(x_off["corner"]["rel_l2"] -
                symmetry["corner"]["rel_l2"]) > 1e-12),
        "previous_solution_retained": bool(
            "previous" in cases["oblique_y_off"] and
            "solution_difference" in cases["oblique_y_off"]["previous"]),
    }
    report = {"schema": "pymfem-ex25-pml/1",
              "case": "self-check",
              "checks": checks,
              "cases": cases}
    if not all(checks.values()):
        raise AssertionError("PML self-check failed: %r" % checks)
    study.close()
    if output:
        import json
        with open(output, "w", encoding="utf-8") as handle:
            json.dump(_jsonable(report), handle, indent=2, sort_keys=True)
    return report


if __name__ == "__main__":
    from mfem.common.arg_parser import ArgParser

    parser = ArgParser(
        description='Ex25 (PML)')
    parser.add_argument('-m', '--mesh',
                        default="",
                        action='store', type=str,
                        help='Mesh file to use.')
    parser.add_argument('-o', '--order',
                        action='store', default=1, type=int,
                        help="Finite element order (polynomial degree)")
    parser.add_argument("-prob",
                        "--problem-type",
                        action='store', type=int, default=4,
                        help=" 0: beam, 1: disc, 2: lshape, 3: fichera, "
                             "4: General, 5: oblique plane wave")
    parser.add_argument("-ref", "--refine",
                        action='store', type=int, default=3,
                        help="Number of times to refine the mesh uniformly.")
    parser.add_argument("-mu", "--permeability",
                        action='store', type=float, default=1.0,
                        help="Permeability of free space (or 1/(spring constant)).")
    parser.add_argument("-eps", "--permittivity",
                        action='store', type=float, default=1.0,
                        help="Permittivity of free space (or mass constant).")
    parser.add_argument("-f", "--frequency",
                        action='store',
                        type=float,
                        default=5.0,
                        help="Set the frequency for the exact")
    parser.add_argument("-no-herm", "--no-hermitian",
                        action='store_false',
                        default=True,
                        help="Do not use convention for Hermitian operators.")
    parser.add_argument('-vis', '--visualization',
                        action='store_true',
                        default=True,
                        help='Enable GLVis visualization')
    parser.add_argument('--no-vis',
                        action='store_false',
                        dest='visualization',
                        help='Disable GLVis visualization')
    parser.add_argument("-pa", "--partial-assembly",
                        action='store_true',
                        help="Enable Partial Assembly.")
    parser.add_argument("-d", "--device",
                        default="cpu", type=str,
                        help="Device configuration string, see Device::Configure().")
    parser.add_argument("-pml", "--pml-strength", "--sigma",
                        nargs='+', type=float, default=None,
                        help="Per-axis or per-side PML strength.  With one "
                             "value it applies everywhere; with ndim values "
                             "it applies per axis; with 2*ndim values the "
                             "order is lower,upper for each axis.")
    parser.add_argument("-pmlx", "--pml-x", "--pml-strength-x", "--sigma-x",
                        nargs=2, type=float, default=None,
                        help="PML strength for the lower and upper x side.")
    parser.add_argument("-pmly", "--pml-y", "--pml-strength-y", "--sigma-y",
                        nargs=2, type=float, default=None,
                        help="PML strength for the lower and upper y side.")
    parser.add_argument("-pmlz", "--pml-z", "--pml-strength-z", "--sigma-z",
                        nargs=2, type=float, default=None,
                        help="PML strength for the lower and upper z side.")
    parser.add_argument("-pml-len", "--pml-length",
                        nargs='+', type=float, default=None,
                        help="PML length: one value, ndim values, or "
                             "2*ndim lower/upper values.")
    parser.add_argument("-dir", "--direction",
                        nargs='+', type=float, default=None,
                        help="Incident direction for problem type 5.")
    parser.add_argument("--observation-margin", type=float, default=0.20,
                        help="Main-domain margin as a fraction of its width.")
    parser.add_argument("--probe-width", type=float, default=0.25,
                        help="Edge probe width as a fraction of domain width.")
    parser.add_argument("--corner-size", type=float, default=None,
                        help="Corner probe size as a fraction of domain width.")
    parser.add_argument("--reference", default="auto",
                        choices=("auto", "analytic", "strong-pml", "external"),
                        help="Reference field used by probe metrics.")
    parser.add_argument("--reference-factor", type=float, default=4.0,
                        help="Strength multiplier for the strong-PML reference.")
    parser.add_argument("--reference-r", default=None,
                        help="External real GridFunction file.")
    parser.add_argument("--reference-i", default=None,
                        help="External imaginary GridFunction file.")
    parser.add_argument("--metrics", action='store_true',
                        help="Write a config-specific JSON probe report.")
    parser.add_argument("--json-output", default=None,
                        help="Explicit JSON report path.")
    parser.add_argument("--print-json", action='store_true',
                        help="Print the JSON report as a PML_JSON line.")
    parser.add_argument("--compare-to", default=None,
                        help="Compare this run with a previous JSON report.")
    parser.add_argument("--self-check", action='store_true',
                        help="Run normal/oblique and per-axis control cases.")

    args = parser.parse_args()
    parser.print_options(args)

    probs = {0: "beam", 1: "disc", 2: "lshape", 3: "fichera", 4: "general",
             5: "plane"}
    globals()["prob"] = probs[args.problem_type]
    globals()["omega"] = 2*pi*args.frequency
    globals()["epsilon"] = args.permittivity
    globals()["mu"] = args.permeability

    axis_strength = {0: args.pml_x, 1: args.pml_y, 2: args.pml_z}
    reference = args.reference
    if args.reference == "external":
        if not args.reference_r or not args.reference_i:
            parser.error("--reference external requires --reference-r and "
                         "--reference-i")
        reference = (args.reference_r, args.reference_i)

    if args.self_check:
        report = run_self_check(
            meshfile=(args.mesh or "inline-quad.mesh"),
            order=args.order,
            ref_levels=(1 if args.refine > 1 else args.refine),
            observation_margin=args.observation_margin,
            probe_width=args.probe_width,
            output=args.json_output)
        if args.print_json or args.json_output is None:
            import json
            print("PML_JSON " + json.dumps(_jsonable(report),
                                           sort_keys=True))
        raise SystemExit(0)

    metrics_requested = (args.metrics or args.json_output is not None or
                         args.compare_to is not None or args.print_json)
    if metrics_requested:
        import json
        study = PMLStudy(
            meshfile=args.mesh, order=args.order, ref_levels=args.refine,
            pml_length=args.pml_length, omega_value=2*pi*args.frequency,
            epsilon_value=args.permittivity, mu_value=args.permeability,
            device_config=args.device)
        summary = study.run_case(
            pml_strength=args.pml_strength, axis_strength=axis_strength,
            direction=args.direction, reference=reference,
            observation_margin=args.observation_margin,
            probe_width=args.probe_width, corner_size=args.corner_size,
            herm_conv=args.no_hermitian, pa=args.partial_assembly,
            reference_factor=args.reference_factor)
        report = {"schema": "pymfem-ex25-pml/1",
                  "case": "single",
                  "checks": {
                      "all_probe_values_finite": bool(all(
                          np.isfinite(v["rel_l2"])
                          for v in summary["probes"].values()))},
                  "config": summary["config"],
                  "probes": summary["probes"]}
        output_path = args.json_output
        if output_path is None and (args.metrics or args.compare_to is not None):
            strength_tag = "_".join(
                "%.4g" % value for value in np.asarray(
                    summary["config"]["pml_strength"]).reshape(-1))
            direction = summary["config"]["direction"]
            direction_tag = ("-" + "_".join("%.4g" % value
                                            for value in direction)
                             if direction else "")
            output_path = "ex25-pml-%s%s.json" % (strength_tag,
                                                 direction_tag)
        if output_path:
            with open(output_path, "w", encoding="utf-8") as handle:
                json.dump(_jsonable(report), handle, indent=2,
                          sort_keys=True)
            if args.compare_to is not None:
                report["comparison"] = compare_json_files(
                    args.compare_to, output_path)
                with open(output_path, "w", encoding="utf-8") as handle:
                    json.dump(_jsonable(report), handle, indent=2,
                              sort_keys=True)
        elif args.compare_to is not None:
            raise SystemExit("--compare-to requires a JSON output path")
        if args.print_json or output_path is None:
            print("PML_JSON " + json.dumps(_jsonable(report),
                                           sort_keys=True))
        study.close()
        raise SystemExit(0)

    run(meshfile=args.mesh,
        order=args.order,
        ref_levels=args.refine,
        visualization=args.visualization,
        herm_conv=args.no_hermitian,
        device_config=args.device,
        pa=args.partial_assembly,
        pml_strength=args.pml_strength,
        axis_strength=axis_strength,
        pml_length=args.pml_length,
        direction=args.direction)
