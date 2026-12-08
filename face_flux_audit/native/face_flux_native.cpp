// Serial MFEM C++ lifecycle and face-flux recovery check.
//
// This translation unit is built both as an ASan CLI executable and as a C ABI
// shared library loaded by Python ctypes.  It deliberately performs assembly,
// solving, recovery, and face evaluation inside the serial MFEM C++ path.

#include "mfem.hpp"

#include <cmath>
#include <cstdio>
#include <cstring>
#include <sstream>
#include <string>

namespace {

const char *kMeshText = R"MFEM_MESH(
MFEM mesh v1.0
dimension
2
elements
2
1 3 0 1 4 3
1 3 1 2 5 4
boundary
6
1 1 0 1
1 1 1 2
1 1 2 5
1 1 5 4
1 1 4 3
1 1 3 0
vertices
6
2
0 0
1 0
2 0
0 1
1 1
2 1
)MFEM_MESH";

class LinearFluxCoefficient : public mfem::VectorCoefficient {
public:
    LinearFluxCoefficient() : mfem::VectorCoefficient(2) {}

    void Eval(mfem::Vector &value, mfem::ElementTransformation &transform,
              const mfem::IntegrationPoint &point) override {
        mfem::Vector coordinates(2);
        transform.Transform(point, coordinates);
        value(0) = coordinates(0);
        value(1) = coordinates(1);
    }
};

struct CycleResult {
    bool converged = false;
    int iterations = 0;
    double final_norm = 0.0;
    double interior_left_flux = 0.0;
    double interior_right_outward_flux = 0.0;
    double cancellation_error = 0.0;
    double boundary_right_flux = 0.0;
};

CycleResult RunCycle(bool use_hybridization) {
    CycleResult result;
    std::istringstream mesh_stream(kMeshText);
    mfem::Mesh mesh(mesh_stream, 1, 1, true);

    mfem::RT_FECollection flux_collection(0, 2);
    mfem::FiniteElementSpace flux_space(&mesh, &flux_collection);

    mfem::Array<int> essential_boundary(mesh.bdr_attributes.Max());
    essential_boundary = 1;
    mfem::Array<int> essential_dofs;
    flux_space.GetEssentialTrueDofs(essential_boundary, essential_dofs);

    LinearFluxCoefficient exact_flux;
    mfem::ConstantCoefficient one(1.0);

    mfem::LinearForm rhs(&flux_space);
    rhs.AddDomainIntegrator(new mfem::VectorFEDomainLFIntegrator(exact_flux));
    rhs.Assemble();

    mfem::GridFunction solution(&flux_space);
    solution.ProjectCoefficient(exact_flux);

    mfem::BilinearForm form(&flux_space);
    form.AddDomainIntegrator(new mfem::DivDivIntegrator(one));
    form.AddDomainIntegrator(new mfem::VectorFEMassIntegrator(one));

    mfem::DG_Interface_FECollection constraint_collection(0, 2);
    mfem::FiniteElementSpace *constraint_space = nullptr;
    if (use_hybridization) {
        constraint_space = new mfem::FiniteElementSpace(&mesh, &constraint_collection);
        form.EnableHybridization(constraint_space,
                                 new mfem::NormalTraceJumpIntegrator(),
                                 essential_dofs);
    }

    form.Assemble();

    mfem::OperatorHandle system_operator;
    mfem::Vector system_x;
    mfem::Vector system_b;
    form.FormLinearSystem(essential_dofs, solution, rhs,
                          system_operator, system_x, system_b);

    mfem::CGSolver cg;
    cg.SetPrintLevel(0);
    cg.SetMaxIter(20000);
    cg.SetRelTol(1.0e-14);
    cg.SetAbsTol(1.0e-18);
    cg.SetOperator(*system_operator.Ptr());
    cg.Mult(system_b, system_x);

    result.converged = cg.GetConverged();
    result.iterations = cg.GetNumIterations();
    result.final_norm = cg.GetFinalNorm();
    form.RecoverFEMSolution(system_x, rhs, solution);

    mfem::Geometry geometry;
    const mfem::IntegrationPoint &center = geometry.GetCenter(mfem::Geometry::SEGMENT);
    for (int face = 0; face < mesh.GetNumFaces(); ++face) {
        int element1 = -1;
        int element2 = -1;
        mesh.GetFaceElements(face, &element1, &element2);
        mfem::Array<int> vertices;
        mesh.GetFaceVertices(face, vertices);
        if (element2 >= 0 && vertices.Size() == 2) {
            const double *coordinate0 = mesh.GetVertex(vertices[0]);
            const double *coordinate1 = mesh.GetVertex(vertices[1]);
            double x0 = coordinate0[0];
            double y0 = coordinate0[1];
            double x1 = coordinate1[0];
            double y1 = coordinate1[1];
            if (std::abs(x0 - 1.0) < 1.0e-12 && std::abs(x1 - 1.0) < 1.0e-12) {
                mfem::FaceElementTransformations *transform =
                    mesh.GetFaceElementTransformations(face, 31);
                transform->SetIntPoint(&center);

                mfem::Vector normal(2);
                mfem::CalcOrtho(transform->Jacobian(), normal);
                const double length = normal.Norml2();
                normal *= 1.0 / length;

                mfem::Vector value1(2);
                solution.GetVectorValue(element1,
                                        transform->GetElement1IntPoint(), value1);
                result.interior_left_flux = value1 * normal;

                mfem::Vector value2(2);
                solution.GetVectorValue(element2,
                                        transform->GetElement2IntPoint(), value2);
                result.interior_right_outward_flux = -(value2 * normal);
                result.cancellation_error =
                    std::abs(result.interior_left_flux +
                             result.interior_right_outward_flux);
            }
        }

        if (element2 < 0) {
            mfem::Array<int> face_vertices;
            mesh.GetFaceVertices(face, face_vertices);
            if (face_vertices.Size() == 2) {
                double x0 = mesh.GetVertex(face_vertices[0])[0];
                double x1 = mesh.GetVertex(face_vertices[1])[0];
                if (std::abs(x0 - 2.0) < 1.0e-12 && std::abs(x1 - 2.0) < 1.0e-12) {
                    mfem::FaceElementTransformations *transform =
                        mesh.GetFaceElementTransformations(face, 31);
                    transform->SetIntPoint(&center);
                    mfem::Vector normal(2);
                    mfem::CalcOrtho(transform->Jacobian(), normal);
                    normal *= 1.0 / normal.Norml2();
                    mfem::Vector value(2);
                    solution.GetVectorValue(element1,
                                            transform->GetElement1IntPoint(), value);
                    result.boundary_right_flux = value * normal;
                }
            }
        }
    }

    delete constraint_space;
    return result;
}

int RunLifecycleCheck(int iterations, double tolerance, double *max_cancellation,
                     char *message, int message_capacity) {
    if (iterations <= 0) {
        iterations = 8;
    }
    if (tolerance <= 0.0) {
        tolerance = 1.0e-10;
    }

    double worst_cancellation = 0.0;
    double worst_right_boundary = 0.0;
    int completed = 0;

    for (int iteration = 0; iteration < iterations; ++iteration) {
        const bool hybrid = (iteration % 2 == 1);
        CycleResult result = RunCycle(hybrid);
        if (!result.converged) {
            std::snprintf(message, message_capacity,
                          "cycle %d mode=%s did not converge (iterations=%d norm=%.3g)",
                          iteration, hybrid ? "hybrid" : "standard",
                          result.iterations, result.final_norm);
            return 2;
        }
        if (std::abs(result.interior_left_flux - 1.0) > tolerance ||
            std::abs(result.interior_right_outward_flux + 1.0) > tolerance ||
            result.cancellation_error > tolerance ||
            std::abs(result.boundary_right_flux - 2.0) > tolerance) {
            std::snprintf(
                message, message_capacity,
                "cycle %d mode=%s flux mismatch left=%.12g right_out=%.12g "
                "cancel=%.3g boundary_right=%.12g",
                iteration, hybrid ? "hybrid" : "standard",
                result.interior_left_flux,
                result.interior_right_outward_flux,
                result.cancellation_error, result.boundary_right_flux);
            return 3;
        }
        worst_cancellation = std::max(worst_cancellation, result.cancellation_error);
        worst_right_boundary = std::max(
            worst_right_boundary, std::abs(result.boundary_right_flux - 2.0));
        ++completed;
    }

    if (max_cancellation != nullptr) {
        *max_cancellation = worst_cancellation;
    }
    std::snprintf(message, message_capacity,
                  "ok: %d serial MFEM C++ lifecycle cycles; worst interior cancellation %.3g; "
                  "worst right-boundary error %.3g",
                  completed, worst_cancellation, worst_right_boundary);
    return 0;
}

}  // namespace

extern "C" int face_flux_lifecycle_check(int iterations, double tolerance,
                                         double *max_cancellation,
                                         char *message, int message_capacity) {
    return RunLifecycleCheck(iterations, tolerance, max_cancellation,
                             message, message_capacity);
}

#ifdef FACE_FLUX_CLI
int main(int argc, char **argv) {
    int iterations = 8;
    const char *json_path = nullptr;
    for (int index = 1; index < argc; ++index) {
        std::string argument = argv[index];
        if (argument == "--iterations" && index + 1 < argc) {
            iterations = std::atoi(argv[++index]);
        } else if (argument == "--json" && index + 1 < argc) {
            json_path = argv[++index];
        }
    }

    char message[1024] = {0};
    double max_cancellation = 0.0;
    int status = face_flux_lifecycle_check(iterations, 1.0e-10,
                                           &max_cancellation,
                                           message, sizeof(message));
    std::printf("{\"status\":\"%s\",\"exit_code\":%d,\"iterations\":%d,"
                "\"max_interior_cancellation\":%.17g,\"message\":\"%s\"}\n",
                status == 0 ? "ok" : "failed", status, iterations,
                max_cancellation, message);
    if (json_path != nullptr) {
        FILE *handle = std::fopen(json_path, "w");
        if (handle != nullptr) {
                std::string quoted_message = std::string("\"") + message + "\"";
            std::fprintf(handle,
                         "{\n  \"status\": \"%s\",\n  \"exit_code\": %d,\n"
                         "  \"iterations\": %d,\n"
                         "  \"max_interior_cancellation\": %.17g,\n"
                         "  \"message\": %s\n}\n",
                         status == 0 ? "ok" : "failed", status, iterations,
                         max_cancellation, quoted_message.c_str());
            std::fclose(handle);
        }
    }
    return status;
}
#endif
