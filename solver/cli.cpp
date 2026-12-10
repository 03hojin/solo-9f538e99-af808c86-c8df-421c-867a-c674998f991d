// cli.cpp — bench/standalone front-end for liboxsolver.
//
// Usage:
//   oxs_cli <n> <beta> <L,R,B,T> <x0 x1 y0 y1> <kappa> [tol] [maxit]
// L,R,B,T are 0/1 window switches (left, right, bottom, top).
#include "oxygen_solver.h"

#include <cstdio>
#include <cstdlib>
#include <cstring>

int main(int argc, char** argv) {
    if (argc < 11) {
        std::fprintf(stderr,
            "usage: %s n beta L R B T x0 x1 y0 y1 kappa [tol] [maxit]\n",
            argv[0]);
        return 2;
    }
    OxsConfig cfg{};
    cfg.n = std::atoi(argv[1]);
    cfg.beta = std::atof(argv[2]);
    cfg.win_left   = std::atoi(argv[3]);
    cfg.win_right  = std::atoi(argv[4]);
    cfg.win_bottom = std::atoi(argv[5]);
    cfg.win_top    = std::atoi(argv[6]);
    cfg.x0 = std::atof(argv[7]);
    cfg.x1 = std::atof(argv[8]);
    cfg.y0 = std::atof(argv[9]);
    cfg.y1 = std::atof(argv[10]);
    cfg.kappa = std::atof(argv[11]);
    cfg.cg_tol = argc > 12 ? std::atof(argv[12]) : 1e-15;
    cfg.cg_maxit = argc > 13 ? std::atoi(argv[13]) : 100000;

    OxsResult r = oxs_solve(&cfg, nullptr);
    if (r.status != OXS_OK) {
        std::fprintf(stderr, "solver failed: %s\n", oxs_status_str(r.status));
        return 1;
    }
    std::printf("n=%d iters=%d relres=%.3e\n", cfg.n, r.iterations, r.rnorm_rel);
    std::printf("cmin=%.10f influx=%.10f consumption=%.10f balance_abs=%.3e active=%d\n",
                r.cmin, r.influx, r.consumption, r.balance_abs, r.active_cells);
    return 0;
}
