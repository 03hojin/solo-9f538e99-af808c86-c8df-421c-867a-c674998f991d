// bench_full_book.cpp — in-process timing for a full 8-recipe re-run.
#include "oxygen_solver.h"

#include <chrono>
#include <cstdio>
#include <vector>

int main() {
    OxsConfig cfg{};
    cfg.n = 128;
    cfg.beta = 10.0;
    cfg.win_left = 1; cfg.win_top = 1;
    cfg.x0 = 0.5; cfg.x1 = 1.0; cfg.y0 = 0.0; cfg.y1 = 0.5;
    cfg.kappa = 16.0;
    cfg.cg_tol = 1e-15;

    double total = 0.0;
    for (int round = 0; round < 3; ++round) {
        auto t0 = std::chrono::steady_clock::now();
        for (int k = 0; k < 8; ++k) {
            OxsResult r = oxs_solve(&cfg, nullptr);
            if (r.status != OXS_OK) { std::printf("FAIL %s\n", oxs_status_str(r.status)); return 1; }
            if (k == 0 && round == 0) {
                std::printf("cmin=%.6f influx=%.6f balance=%.2e iters=%d\n",
                            r.cmin, r.influx, r.balance_abs, r.iterations);
            }
        }
        auto t1 = std::chrono::steady_clock::now();
        double s = std::chrono::duration<double>(t1 - t0).count();
        total += s;
        std::printf("round %d: 8 solves in %.4f s (%.1f ms/solve)\n", round, s, 1000.0 * s / 8.0);
    }
    std::printf("average full-book recompute: %.4f s\n", total / 3.0);
    return 0;
}
