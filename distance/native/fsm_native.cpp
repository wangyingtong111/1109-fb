// Native mirror of the Python fast-sweeping distance kernel.
//
// The local Godunov update and the four alternating sweeps intentionally
// match distance/solver.py line for line.  The program is meant to be built
// with AddressSanitizer + UndefinedBehaviorSanitizer and driven through the
// three required phases:
//
//   1. solve on a small mesh,
//   2. re-open the written output and check every value,
//   3. tear all buffers down and release them.
//
// Usage: fsm_native <nx> <ny> <shape: rect|lshape> <output.bin> [phase]

#include <algorithm>
#include <cmath>
#include <cstdint>
#include <cstdio>
#include <fstream>
#include <limits>
#include <stdexcept>
#include <string>
#include <vector>

namespace {

constexpr double kInf = std::numeric_limits<double>::infinity();

struct Geometry {
    int nx;
    int ny;
    bool lshape;
    std::vector<unsigned char> active;
    std::vector<unsigned char> boundary;

    int width() const { return nx + 1; }
    int height() const { return ny + 1; }
    int index(int i, int j) const { return j * width() + i; }

    bool cell_inside(int i, int j) const {
        if (i < 0 || j < 0 || i >= nx || j >= ny) return false;
        if (lshape && i >= nx / 2 && j >= ny / 2) return false;
        return true;
    }
};

Geometry build_geometry(int nx, int ny, bool lshape) {
    Geometry g{nx, ny, lshape,
               std::vector<unsigned char>((nx + 1) * (ny + 1), 0),
               std::vector<unsigned char>((nx + 1) * (ny + 1), 0)};
    for (int j = 0; j < ny; ++j) {
        for (int i = 0; i < nx; ++i) {
            if (!g.cell_inside(i, j)) continue;
            g.active[g.index(i, j)] = 1;
            g.active[g.index(i + 1, j)] = 1;
            g.active[g.index(i, j + 1)] = 1;
            g.active[g.index(i + 1, j + 1)] = 1;
        }
    }
    for (int j = 0; j <= ny; ++j) {
        for (int i = 0; i <= nx; ++i) {
            if (!g.active[g.index(i, j)]) continue;
            int incident = 0;
            if (j < ny && i < nx && g.cell_inside(i, j)) ++incident;
            if (j > 0 && i < nx && g.cell_inside(i, j - 1)) ++incident;
            if (j < ny && i > 0 && g.cell_inside(i - 1, j)) ++incident;
            if (j > 0 && i > 0 && g.cell_inside(i - 1, j - 1)) ++incident;
            const bool left = i > 0 && g.active[g.index(i - 1, j)];
            const bool right = i < nx && g.active[g.index(i + 1, j)];
            const bool down = j > 0 && g.active[g.index(i, j - 1)];
            const bool up = j < ny && g.active[g.index(i, j + 1)];
            // Match the Python rule: a reduced incident-cell count catches
            // the re-entrant corner; missing edge neighbours catch the walls.
            g.boundary[g.index(i, j)] =
                incident < 4 || !(left && right && down && up);
        }
    }
    return g;
}

double godunov_update(double target, double ax, double ay, double dx, double dy) {
    const bool have_x = std::isfinite(ax);
    const bool have_y = std::isfinite(ay);
    if (!have_x && !have_y) return target;
    if (have_x && !have_y) return std::min(target, ax + dx);
    if (have_y && !have_x) return std::min(target, ay + dy);
    const double inv_dx2 = 1.0 / (dx * dx);
    const double inv_dy2 = 1.0 / (dy * dy);
    const double a = inv_dx2 + inv_dy2;
    const double b = -2.0 * (ax * inv_dx2 + ay * inv_dy2);
    const double c = ax * ax * inv_dx2 + ay * ay * inv_dy2 - 1.0;
    const double discriminant = b * b - 4.0 * a * c;
    if (discriminant < 0.0) return std::min(target, std::min(ax + dx, ay + dy));
    const double root = (-b + std::sqrt(discriminant)) / (2.0 * a);
    return std::min(target, std::max(root, std::max(ax, ay)));
}

double sweep(std::vector<double>& values, const Geometry& g, double dx, double dy,
             int i0, int i1, int j0, int j1) {
    double max_change = 0.0;
    const int istep = i1 >= i0 ? 1 : -1;
    const int jstep = j1 >= j0 ? 1 : -1;
    for (int j = j0; j != j1 + jstep; j += jstep) {
        for (int i = i0; i != i1 + istep; i += istep) {
            const int k = g.index(i, j);
            if (!g.active[k] || g.boundary[k]) continue;
            const double left = (i > 0 && g.active[g.index(i - 1, j)]) ? values[g.index(i - 1, j)] : kInf;
            const double right = (i < g.nx && g.active[g.index(i + 1, j)]) ? values[g.index(i + 1, j)] : kInf;
            const double down = (j > 0 && g.active[g.index(i, j - 1)]) ? values[g.index(i, j - 1)] : kInf;
            const double up = (j < g.ny && g.active[g.index(i, j + 1)]) ? values[g.index(i, j + 1)] : kInf;
            const double updated = godunov_update(values[k], std::min(left, right),
                                                  std::min(down, up), dx, dy);
            max_change = std::max(max_change, std::fabs(updated - values[k]));
            values[k] = updated;
        }
    }
    return max_change;
}

void write_output(const std::string& path, int nx, int ny, const std::vector<double>& values) {
    std::ofstream out(path, std::ios::binary | std::ios::trunc);
    if (!out) throw std::runtime_error("cannot open output file");
    const int32_t header[2] = {nx, ny};
    out.write(reinterpret_cast<const char*>(header), sizeof(header));
    out.write(reinterpret_cast<const char*>(values.data()),
              static_cast<std::streamsize>(values.size() * sizeof(double)));
    if (!out) throw std::runtime_error("failed writing output");
}

int read_back_check(const std::string& path, int nx, int ny,
                    const std::vector<unsigned char>& active,
                    const std::vector<unsigned char>& boundary) {
    std::ifstream in(path, std::ios::binary);
    if (!in) {
        std::fprintf(stderr, "phase 2 failed: cannot reopen %s\n", path.c_str());
        return 2;
    }
    int32_t header[2] = {0, 0};
    in.read(reinterpret_cast<char*>(header), sizeof(header));
    if (header[0] != nx || header[1] != ny) {
        std::fprintf(stderr, "phase 2 failed: header mismatch\n");
        return 2;
    }
    std::vector<double> stored(static_cast<size_t>((nx + 1) * (ny + 1)));
    in.read(reinterpret_cast<char*>(stored.data()),
            static_cast<std::streamsize>(stored.size() * sizeof(double)));
    for (size_t k = 0; k < stored.size(); ++k) {
        if (!active[k]) continue;
        if (boundary[k] && stored[k] != 0.0) {
            std::fprintf(stderr, "phase 2 failed: boundary value %zu = %g\n", k, stored[k]);
            return 3;
        }
        if (!boundary[k] && stored[k] < 0.0) {
            std::fprintf(stderr, "phase 2 failed: negative interior value %zu = %g\n", k, stored[k]);
            return 3;
        }
        if (!std::isfinite(stored[k])) {
            std::fprintf(stderr, "phase 2 failed: non-finite value %zu\n", k);
            return 3;
        }
    }
    std::printf("phase 2: read-back verified %zu active values\n", stored.size());
    return 0;
}

}  // namespace

int main(int argc, char** argv) {
    if (argc < 5) {
        std::fprintf(stderr, "usage: %s <nx> <ny> <rect|lshape> <output.bin> [phase]\n", argv[0]);
        return 64;
    }
    const int nx = std::stoi(argv[1]);
    const int ny = std::stoi(argv[2]);
    const std::string shape = argv[3];
    const std::string output_path = argv[4];
    const int requested_phase = argc > 5 ? std::stoi(argv[5]) : 0;
    if (nx <= 1 || ny <= 1 || (shape == "lshape" && (nx % 2 || ny % 2))) {
        std::fprintf(stderr, "degenerate geometry request rejected\n");
        return 65;
    }
    const bool lshape = shape == "lshape";
    if (!lshape && shape != "rect") {
        std::fprintf(stderr, "unknown shape %s\n", shape.c_str());
        return 64;
    }

    Geometry geometry = build_geometry(nx, ny, lshape);
    const double dx = lshape ? 1.0 / nx : 2.0 / nx;
    const double dy = lshape ? 1.0 / ny : 2.0 / ny;
    std::vector<double> values(static_cast<size_t>(geometry.width() * geometry.height()), kInf);
    for (size_t k = 0; k < values.size(); ++k) {
        if (!geometry.active[k]) values[k] = std::numeric_limits<double>::quiet_NaN();
        if (geometry.boundary[k]) values[k] = 0.0;
    }

    constexpr int kBudget = 100;
    constexpr double kTol = 1.0e-12;
    int iteration = 0;
    double change = kInf;
    for (iteration = 1; iteration <= kBudget; ++iteration) {
        change = 0.0;
        change = std::max(change, sweep(values, geometry, dx, dy, 0, nx, 0, ny));
        change = std::max(change, sweep(values, geometry, dx, dy, nx, 0, 0, ny));
        change = std::max(change, sweep(values, geometry, dx, dy, 0, nx, ny, 0));
        change = std::max(change, sweep(values, geometry, dx, dy, nx, 0, ny, 0));
        if (change <= kTol) break;
    }
    if (change > kTol) {
        std::fprintf(stderr, "budget exhausted after %d sweeps, change=%g\n", kBudget, change);
        return 66;
    }
    std::printf("phase 1: converged in %d sweep groups, final change %.3e\n", iteration, change);
    write_output(output_path, nx, ny, values);

    if (requested_phase == 1) return 0;
    const int check_rc = read_back_check(output_path, nx, ny, geometry.active, geometry.boundary);
    if (check_rc != 0) return check_rc;

    // Phase 3: explicit release.  ASan reports a leak if any buffer survives.
    std::vector<double>().swap(values);
    std::vector<unsigned char>().swap(geometry.active);
    std::vector<unsigned char>().swap(geometry.boundary);
    std::printf("phase 3: all native buffers released\n");
    return 0;
}
