// oxygen_solver.cpp — matrix-free finite-volume / PCG implementation.
#include "oxygen_solver.h"

#include <algorithm>
#include <cmath>
#include <cstddef>
#include <vector>

namespace {

struct Problem {
    int n;
    double h;
    bool open[4];   // 0 left, 1 right, 2 bottom, 3 top
    double beta;
    double x0, x1, y0, y1, kappa;
    // Second-order ghost-cell Robin coefficients.
    //   q = beta*h/2 ; an open wall face contributes w = (1-a)/h^2 = e/h^2
    //   with 1-a = e = beta*h/(1+beta*h/2), hence w = beta/(h(1+q)).
    // The wall concentration reconstructed from the cell-centre value u0 is
    //   c_w = (u0 + q)/(1 + q), which keeps influx == consumption exactly.
    double qh;       // beta*h/2
    double wall_w;   // beta / (h*(1 + beta*h/2))
};

inline int idx(int i, int j, int n) { return j * n + i; }

// A cell face belongs to a centred half-length window when the coordinate of
// the face centre (parallel to the wall) lies within [0.25, 0.75].
inline bool on_window(double t) { return t >= 0.25 - 1e-15 && t <= 0.75 + 1e-15; }

// Symmetric 5-point finite-volume matrix-vector product.
// Each existing internal face contributes 1/h^2 to the diagonal and the
// neighbour coupling. An open Robin wall face contributes wall_w (the
// second-order ghost-cell Robin coefficient) to the diagonal only; closed
// faces are natural zero-flux and contribute nothing.
void matvec(const Problem& p, const double* x, double* y) {
    const int n = p.n;
    const double h = p.h;
    const double g = 1.0 / h;          // flux per unit concentration
    const double w = p.wall_w;
    for (int j = 0; j < n; ++j) {
        const double yc = (j + 0.5) * h;
        for (int i = 0; i < n; ++i) {
            const double xc = (i + 0.5) * h;
            const int k = idx(i, j, n);
            double diag = 0.0;
            double s = 0.0;

            // left face (x = 0)
            if (i == 0) {
                if (p.open[0] && on_window(yc)) diag += w;
            } else {
                diag += g * g;
                s += g * g * x[k - 1];
            }
            // right face (x = 1)
            if (i == n - 1) {
                if (p.open[1] && on_window(yc)) diag += w;
            } else {
                diag += g * g;
                s += g * g * x[k + 1];
            }
            // bottom face (y = 0)
            if (j == 0) {
                if (p.open[2] && on_window(xc)) diag += w;
            } else {
                diag += g * g;
                s += g * g * x[k - n];
            }
            // top face (y = 1)
            if (j == n - 1) {
                if (p.open[3] && on_window(xc)) diag += w;
            } else {
                diag += g * g;
                s += g * g * x[k + n];
            }

            const bool active =
                xc >= p.x0 - 1e-15 && xc <= p.x1 + 1e-15 &&
                yc >= p.y0 - 1e-15 && yc <= p.y1 + 1e-15;
            if (active) diag += p.kappa;

            y[k] = diag * x[k] - s;
        }
    }
}

void build_rhs_and_diag(const Problem& p, double* b, double* diag) {
    const int n = p.n;
    const double h = p.h;
    const double g = 1.0 / h;
    const double w = p.wall_w;
    for (int j = 0; j < n; ++j) {
        const double yc = (j + 0.5) * h;
        for (int i = 0; i < n; ++i) {
            const double xc = (i + 0.5) * h;
            const int k = idx(i, j, n);
            double d = 0.0;
            double rhs = 0.0;

            if (i == 0) {
                if (p.open[0] && on_window(yc)) { d += w; rhs += w; }
            } else d += g * g;
            if (i == n - 1) {
                if (p.open[1] && on_window(yc)) { d += w; rhs += w; }
            } else d += g * g;
            if (j == 0) {
                if (p.open[2] && on_window(xc)) { d += w; rhs += w; }
            } else d += g * g;
            if (j == n - 1) {
                if (p.open[3] && on_window(xc)) { d += w; rhs += w; }
            } else d += g * g;

            const bool active =
                xc >= p.x0 - 1e-15 && xc <= p.x1 + 1e-15 &&
                yc >= p.y0 - 1e-15 && yc <= p.y1 + 1e-15;
            if (active) d += p.kappa;

            diag[k] = d;
            b[k] = rhs;
        }
    }
}

inline double dot(const std::vector<double>& a, const std::vector<double>& b) {
    double s = 0.0;
    for (size_t k = 0; k < a.size(); ++k) s += a[k] * b[k];
    return s;
}

} // namespace

extern "C" OxsResult oxs_solve(const OxsConfig* cfg, double* field) {
    OxsResult res{};
    res.status = OXS_ERR_INVALID;
    if (cfg == nullptr) { res.status = OXS_ERR_NULL; return res; }

    auto finite_pos = [](double v) { return std::isfinite(v) && v > 0.0; };
    if (cfg->n < 4 || cfg->n > 4096) return res;
    if (!finite_pos(cfg->beta) || !finite_pos(cfg->kappa)) return res;
    if (!(std::isfinite(cfg->x0) && std::isfinite(cfg->x1) &&
          std::isfinite(cfg->y0) && std::isfinite(cfg->y1))) return res;
    if (!(0.0 <= cfg->x0 && cfg->x0 < cfg->x1 && cfg->x1 <= 1.0)) return res;
    if (!(0.0 <= cfg->y0 && cfg->y0 < cfg->y1 && cfg->y1 <= 1.0)) return res;
    for (int w : {cfg->win_left, cfg->win_right, cfg->win_bottom, cfg->win_top}) {
        if (w != 0 && w != 1) return res;
    }
    if (!(cfg->win_left || cfg->win_right || cfg->win_bottom || cfg->win_top)) {
        res.status = OXS_ERR_ALL_CLOSED;
        return res;
    }

    Problem p;
    p.n = cfg->n;
    p.h = 1.0 / cfg->n;
    p.open[0] = cfg->win_left != 0;
    p.open[1] = cfg->win_right != 0;
    p.open[2] = cfg->win_bottom != 0;
    p.open[3] = cfg->win_top != 0;
    p.beta = cfg->beta;
    p.x0 = cfg->x0; p.x1 = cfg->x1;
    p.y0 = cfg->y0; p.y1 = cfg->y1;
    p.kappa = cfg->kappa;
    p.qh = cfg->beta * p.h * 0.5;
    p.wall_w = cfg->beta / (p.h * (1.0 + p.qh));

    const int n = p.n;
    const size_t m = static_cast<size_t>(n) * n;
    const double tol = cfg->cg_tol > 0.0 ? cfg->cg_tol : 1e-15;
    const int maxit = cfg->cg_maxit > 0 ? cfg->cg_maxit : 100000;

    std::vector<double> u(m, 0.0), r(m), z(m), q(m), pvec(m), b(m), diag(m);
    build_rhs_and_diag(p, b.data(), diag.data());

    // r = b - A u  (u0 = 0)
    matvec(p, u.data(), r.data());
    for (size_t k = 0; k < m; ++k) r[k] = b[k] - r[k];

    const double r0 = std::sqrt(dot(r, r));
    double rnorm = r0;
    int it = 0;
    if (r0 > 0.0) {
        // Jacobi (diagonal) preconditioned CG.
        for (size_t k = 0; k < m; ++k) { z[k] = r[k] / diag[k]; pvec[k] = z[k]; }
        double rz = dot(r, z);
        for (it = 1; it <= maxit; ++it) {
            matvec(p, pvec.data(), q.data());
            const double pq = dot(pvec, q);
            if (!(pq > 0.0)) break;
            const double alpha = rz / pq;
            for (size_t k = 0; k < m; ++k) {
                u[k] += alpha * pvec[k];
                r[k] -= alpha * q[k];
            }
            rnorm = std::sqrt(dot(r, r));
            if (rnorm <= tol * r0) break;
            for (size_t k = 0; k < m; ++k) z[k] = r[k] / diag[k];
            const double rz_new = dot(r, z);
            const double omega = rz_new / rz;
            for (size_t k = 0; k < m; ++k) pvec[k] = z[k] + omega * pvec[k];
            rz = rz_new;
        }
    }

    res.iterations = it;
    res.rnorm_rel = (r0 > 0.0 ? rnorm / r0 : 0.0);
    if (it > maxit && rnorm > tol * r0) {
        res.status = OXS_ERR_NO_CONVERGE;
        return res;
    }

    // Diagnostics computed straight from the discrete equations so that the
    // reported influx and consumption share the same numerical balance. The
    // wall concentration c_w reconstructs the ghost value, which makes the
    // summed Robin influx identical (up to round-off) to total consumption.
    const double h = p.h;
    const double qh = p.qh;
    double influx = 0.0, consumption = 0.0, cmin = 2.0;
    int active = 0;
    for (int j = 0; j < n; ++j) {
        const double yc = (j + 0.5) * h;
        for (int i = 0; i < n; ++i) {
            const double xc = (i + 0.5) * h;
            const int k = idx(i, j, n);
            const double c = u[k];
            const double cw = (c + qh) / (1.0 + qh);  // reconstructed wall value

            if (i == 0 && p.open[0] && on_window(yc)) influx += p.beta * (1.0 - cw);
            if (i == n - 1 && p.open[1] && on_window(yc)) influx += p.beta * (1.0 - cw);
            if (j == 0 && p.open[2] && on_window(xc)) influx += p.beta * (1.0 - cw);
            if (j == n - 1 && p.open[3] && on_window(xc)) influx += p.beta * (1.0 - cw);

            const bool in_region =
                xc >= p.x0 - 1e-15 && xc <= p.x1 + 1e-15 &&
                yc >= p.y0 - 1e-15 && yc <= p.y1 + 1e-15;
            if (in_region) {
                ++active;
                cmin = std::min(cmin, c);
                consumption += p.kappa * c;
            }
        }
    }
    influx *= h;                 // face length per boundary face
    consumption *= h * h;        // cell area

    res.status = OXS_OK;
    res.cmin = (active > 0 ? cmin : 0.0);
    res.influx = influx;
    res.consumption = consumption;
    res.balance_abs = std::fabs(influx - consumption);
    res.active_cells = active;
    if (field != nullptr) {
        for (size_t k = 0; k < m; ++k) field[k] = u[k];
    }
    return res;
}

extern "C" const char* oxs_status_str(int status) {
    switch (status) {
        case OXS_OK:               return "ok";
        case OXS_ERR_INVALID:      return "invalid configuration";
        case OXS_ERR_ALL_CLOSED:   return "all windows closed";
        case OXS_ERR_NO_CONVERGE:  return "solver did not converge";
        case OXS_ERR_NULL:         return "null argument";
        default:                   return "unknown status";
    }
}
