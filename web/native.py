"""ctypes binding to the C++ oxygen solver shared library.

This is the bench link used by the web interlock page: every numerical result
comes from liboxsolver (matrix-free PCG finite-volume solver), never from a
re-implementation in Python. The module only marshals plain data across the C
ABI declared in solver/oxygen_solver.h.
"""
from __future__ import annotations

import ctypes
import os

# Status codes mirrored from oxygen_solver.h
OXS_OK = 0
OXS_ERR_INVALID = 1
OXS_ERR_ALL_CLOSED = 2
OXS_ERR_NO_CONVERGE = 3
OXS_ERR_NULL = 4

_STATUS_TEXT = {
    OXS_OK: "ok",
    OXS_ERR_INVALID: "invalid configuration",
    OXS_ERR_ALL_CLOSED: "all windows closed",
    OXS_ERR_NO_CONVERGE: "solver did not converge",
    OXS_ERR_NULL: "null argument",
}

WINDOW_KEYS = ("left", "right", "bottom", "top")


class _OxsConfig(ctypes.Structure):
    _fields_ = [
        ("n", ctypes.c_int),
        ("win_left", ctypes.c_int),
        ("win_right", ctypes.c_int),
        ("win_bottom", ctypes.c_int),
        ("win_top", ctypes.c_int),
        ("beta", ctypes.c_double),
        ("x0", ctypes.c_double),
        ("x1", ctypes.c_double),
        ("y0", ctypes.c_double),
        ("y1", ctypes.c_double),
        ("kappa", ctypes.c_double),
        ("cg_tol", ctypes.c_double),
        ("cg_maxit", ctypes.c_int),
    ]


class _OxsResult(ctypes.Structure):
    _fields_ = [
        ("status", ctypes.c_int),
        ("iterations", ctypes.c_int),
        ("rnorm_rel", ctypes.c_double),
        ("cmin", ctypes.c_double),
        ("influx", ctypes.c_double),
        ("consumption", ctypes.c_double),
        ("balance_abs", ctypes.c_double),
        ("active_cells", ctypes.c_int),
    ]


class SolverError(ValueError):
    """Raised when the native library rejects a configuration or fails."""


def _default_lib_path() -> str:
    here = os.path.dirname(os.path.abspath(__file__))
    candidates = [
        os.environ.get("OXS_LIB", ""),
        os.path.join(here, "..", "solver", "build", "liboxsolver.so"),
        os.path.join(here, "..", "build", "liboxsolver.so"),
        "/opt/oxsolver/liboxsolver.so",
    ]
    for path in candidates:
        if path and os.path.exists(path):
            return os.path.abspath(path)
    raise FileNotFoundError(
        "liboxsolver.so not found; build it with `make -C solver` "
        "or set OXS_LIB to its full path."
    )


class NativeSolver:
    def __init__(self, lib_path: str | None = None):
        self._lib = ctypes.CDLL(lib_path or _default_lib_path())
        self._lib.oxs_solve.argtypes = [ctypes.POINTER(_OxsConfig), ctypes.POINTER(ctypes.c_double)]
        self._lib.oxs_solve.restype = _OxsResult
        self._lib.oxs_status_str.argtypes = [ctypes.c_int]
        self._lib.oxs_status_str.restype = ctypes.c_char_p

    def solve(
        self,
        n: int,
        windows: dict,
        beta: float,
        region: tuple,
        kappa: float,
        cg_tol: float = 1e-15,
        cg_maxit: int = 100000,
    ) -> dict:
        cfg = _OxsConfig()
        cfg.n = int(n)
        cfg.win_left = 1 if windows["left"] else 0
        cfg.win_right = 1 if windows["right"] else 0
        cfg.win_bottom = 1 if windows["bottom"] else 0
        cfg.win_top = 1 if windows["top"] else 0
        cfg.beta = float(beta)
        cfg.x0, cfg.x1, cfg.y0, cfg.y1 = (float(v) for v in region)
        cfg.kappa = float(kappa)
        cfg.cg_tol = float(cg_tol)
        cfg.cg_maxit = int(cg_maxit)

        result = self._lib.oxs_solve(ctypes.byref(cfg), None)
        if result.status != OXS_OK:
            raise SolverError(self._lib.oxs_status_str(result.status).decode())
        return {
            "status": OXS_OK,
            "n": int(n),
            "iterations": result.iterations,
            "rnorm_rel": result.rnorm_rel,
            "cmin": result.cmin,
            "influx": result.influx,
            "consumption": result.consumption,
            "balance_abs": result.balance_abs,
            "active_cells": result.active_cells,
        }


_DEFAULT_SOLVER: NativeSolver | None = None


def get_solver() -> NativeSolver:
    global _DEFAULT_SOLVER
    if _DEFAULT_SOLVER is None:
        _DEFAULT_SOLVER = NativeSolver()
    return _DEFAULT_SOLVER
