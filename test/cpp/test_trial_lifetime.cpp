// ASan/UBSan lifetime check for the native side of trial/accept stepping.
//
// The Python entry (mfem.thermal_trial.TrialStepper) computes every trial on a
// private candidate vector and builds temporary operators such as
// T = M + dt*K (mfem::Add).  A rejected trial must release all of those
// temporaries without touching the accepted state; an accepted trial promotes
// the candidate and then releases its own workspace.  This harness exercises
// the same create/use/release patterns directly against the bundled MFEM:
//
//   * repeated rejected-trial cycles that build and discard a temporary
//     SparseMatrix operator plus several Vectors;
//   * repeated accepted-trial cycles that promote the candidate;
//   * a custom Operator owning a heap SparseMatrix and a work Vector, released
//     through its destructor;
//   * raw mfem::Add temporaries with explicit release.
//
// Build/run:  bash test/cpp/run_asan.sh [mesh.mesh]
// Under AddressSanitizer + LeakSanitizer any leak, double-free, overflow or
// use-after-free aborts the process with a non-zero status.

#include "mfem.hpp"

#include <cstdio>
#include <memory>
#include <string>
#include <vector>

using namespace mfem;

namespace {

// A trial workspace mirrors one Python TrialHandle: it owns the private
// candidate vector, work vectors and the cached implicit operator T = M+dt K.
struct TrialWorkspace {
    int height;
    Vector candidate;
    Vector work_a;
    Vector work_b;
    const SparseMatrix &stiff_mat;
    std::unique_ptr<SparseMatrix> temp_operator;

    TrialWorkspace(int h, const SparseMatrix &mass, const SparseMatrix &stiff,
                  double dt, const Vector &accepted)
        : height(h), candidate(h), work_a(h), work_b(h), stiff_mat(stiff) {
        candidate = accepted;  // private copy of the last accepted state
        temp_operator.reset(Add(1.0, mass, dt, stiff));
    }

    void exercise() {
        temp_operator->Mult(candidate, work_a);
        // A second application path (e.g. the explicit Mult routine).
        stiff_mat.Mult(candidate, work_b);
        work_a.Add(0.5, work_b);
        candidate.Add(1.0e-6, work_a);
    }

    // Reject path: drop the temporary operator early; vectors release at scope.
    void discard_after_rejection() { temp_operator.reset(); }
};

// Custom operator with explicit native ownership of a temporary matrix and a
// work vector; the destructor is the single release point.
class OwnedTrialOperator : public Operator {
public:
    SparseMatrix *owned_matrix;
    Vector work;

    OwnedTrialOperator(int h, SparseMatrix *matrix)
        : Operator(h, h), owned_matrix(matrix), work(h) {}

    ~OwnedTrialOperator() override { delete owned_matrix; }

    void Mult(const Vector &x, Vector &y) const override {
        owned_matrix->Mult(x, y);
    }
};

double checksum(const Vector &v) {
    double sum = 0.0;
    for (int i = 0; i < v.Size(); ++i) {
        sum += v[i];
    }
    return sum;
}

}  // namespace

int main(int argc, char **argv) {
    const std::string mesh_path =
        (argc > 1) ? std::string(argv[1])
                   : std::string("data/thermal-hotspot-quad.mesh");

    Mesh mesh(mesh_path.c_str(), 1, 1);
    const int dim = mesh.Dimension();
    H1_FECollection fec(2, dim);
    FiniteElementSpace fes(&mesh, &fec);
    const int n = fes.GetTrueVSize();
    std::printf("trial_lifetime: mesh=%s dim=%d dofs=%d\n",
                mesh_path.c_str(), dim, n);

    Array<int> empty_tdof;

    BilinearForm mass_form(&fes);
    mass_form.AddDomainIntegrator(new MassIntegrator());
    mass_form.Assemble();
    SparseMatrix mass;
    mass_form.FormSystemMatrix(empty_tdof, mass);

    BilinearForm stiff_form(&fes);
    ConstantCoefficient one(1.0);
    stiff_form.AddDomainIntegrator(new DiffusionIntegrator(one));
    stiff_form.Assemble();
    SparseMatrix stiff;
    stiff_form.FormSystemMatrix(empty_tdof, stiff);

    Vector accepted(n);
    for (int i = 0; i < n; ++i) {
        accepted(i) = 1.0 + 0.25 * std::sin(0.07 * static_cast<double>(i));
    }
    const double accepted_checksum0 = checksum(accepted);

    constexpr int kRejectCycles = 64;
    constexpr int kAcceptCycles = 64;

    // Repeated rejected trials: each workspace is created and fully released
    // (including the temporary M + dt K operator) without promoting anything.
    for (int cycle = 0; cycle < kRejectCycles; ++cycle) {
        const double dt = (cycle % 4 == 0) ? 0.02 : 0.0025;
        TrialWorkspace trial(n, mass, stiff, dt, accepted);
        trial.exercise();
        if (cycle % 7 == 0) {
            trial.discard_after_rejection();  // explicit early release
        }
        // If the gate rejects, the candidate is simply destroyed with trial.
    }
    const double accepted_checksum_after_rejects = checksum(accepted);

    // Repeated accepted trials: promote the candidate into the accepted state;
    // the previous accepted vector is overwritten and the workspace releases.
    for (int cycle = 0; cycle < kAcceptCycles; ++cycle) {
        const double dt = 0.001;
        TrialWorkspace trial(n, mass, stiff, dt, accepted);
        trial.exercise();
        accepted = trial.candidate;  // promote (Vector assignment)
    }

    // Custom owned operator cycles: the heap matrix is freed by the destructor.
    for (int cycle = 0; cycle < 32; ++cycle) {
        SparseMatrix *temp = Add(1.0, mass, 0.001, stiff);
        OwnedTrialOperator op(n, temp);
        Vector out(n);
        op.Mult(accepted, out);
        // `op` and its owned_matrix are released here; `out` too.
    }

    // Raw Add temporary with explicit delete, the exact C++ pattern behind the
    // Python operator cache, repeated to surface any leak/double-free.
    for (int cycle = 0; cycle < 32; ++cycle) {
        SparseMatrix *temp = Add(1.0, mass, 0.02, stiff);
        Vector z(n);
        temp->Mult(accepted, z);
        delete temp;
    }

    std::printf("trial_lifetime: reject_checksum_delta=%.3e "
                "accept_checksum=%.6f cycles(reject=%d accept=%d)\n",
                std::fabs(accepted_checksum_after_rejects - accepted_checksum0),
                checksum(accepted), kRejectCycles, kAcceptCycles);
    if (std::fabs(accepted_checksum_after_rejects - accepted_checksum0) > 1.0e-12) {
        std::fprintf(stderr, "trial_lifetime: rejected trials mutated accepted state\n");
        return 2;
    }
    std::printf("ASAN_TRIAL_LIFETIME_OK\n");
    return 0;
}
