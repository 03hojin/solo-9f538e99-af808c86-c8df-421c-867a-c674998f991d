// oxygen_solver.h
// Steady-state oxygen transport solver for a square perfusion chamber [0,1]^2.
//
// PDE (cell-centred finite volume discretisation):
//   -Delta c + kappa(x,y) c = 0          inside the chamber
//
// Boundary conditions on each of the four sides (left x=0, right x=1,
// bottom y=0, top y=1). Every side carries a centred window of half-length
// 0.25 (so the window spans the middle half of the wall) which can be opened
// or closed independently:
//   open   window face : inward oxygen flux  beta * (1 - c_w)  (Robin BC)
//   closed / non-window: zero normal flux                      (Neumann BC)
//
// The Robin condition is imposed with a second-order ghost-cell treatment:
// q = beta*h/2, the open face adds w = beta/(h(1+q)) to the diagonal and the
// same value to the right-hand side, and the wall value reconstructed from a
// cell centre u0 is c_w = (u0 + q)/(1 + q). This makes the summed boundary
// influx equal to the cell-region consumption up to round-off.
//
// kappa is a positive constant inside a rectangular cell region and 0
// outside. The solver is matrix-free (5-point stencil), symmetric positive
// definite and solved with a Jacobi-preconditioned conjugate gradient.
//
// C ABI so the library can be loaded directly from Python with ctypes.

#ifndef OXYGEN_SOLVER_H
#define OXYGEN_SOLVER_H

#ifdef __cplusplus
extern "C" {
#endif

#define OXS_OK                 0
#define OXS_ERR_INVALID       1  // invalid argument / out-of-range geometry
#define OXS_ERR_ALL_CLOSED    2  // every window closed: nothing to solve
#define OXS_ERR_NO_CONVERGE   3  // CG did not converge in the iteration cap
#define OXS_ERR_NULL          4

typedef struct {
    int    n;            // grid cells per axis (n x n cell centres)
    int    win_left;     // 1 = left  (x=0) window open
    int    win_right;    // 1 = right (x=1) window open
    int    win_bottom;   // 1 = bottom(y=0) window open
    int    win_top;      // 1 = top   (y=1) window open
    double beta;         // positive mass-transfer coefficient
    // Cell (consumption) rectangle [x0,x1] x [y0,y1]
    double x0, x1, y0, y1;
    double kappa;        // positive consumption coefficient inside region
    double cg_tol;       // relative residual tolerance (<=0 -> built-in default)
    int    cg_maxit;     // iteration cap (<=0 -> built-in default)
} OxsConfig;

typedef struct {
    int    status;       // OXS_OK / OXS_ERR_*
    int    iterations;   // CG iterations used
    double rnorm_rel;    // final relative residual norm
    double cmin;         // minimum cell-centre concentration inside cell region
    double influx;       // total oxygen influx through open windows
    double consumption;  // total oxygen consumption in the cell region
    double balance_abs;  // |influx - consumption| (discrete mass balance)
    int    active_cells; // number of grid centres inside the cell region
} OxsResult;

// Solve one steady state. field may be NULL; otherwise it must point to a
// double array of n*n entries filled with c at cell centres, row-major with
// j (y index) as the slow index and i (x index) the fast index.
OxsResult oxs_solve(const OxsConfig* cfg, double* field);

// Human-readable status string.
const char* oxs_status_str(int status);

#ifdef __cplusplus
}
#endif

#endif // OXYGEN_SOLVER_H
