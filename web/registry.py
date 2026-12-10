"""Recipe registry and interlock business logic.

Rules implemented here (from the chamber oxygen-interlock specification):

* A candidate is solved on both the 64x64 and 128x128 grids through the native
  C++ library. The fine-grid (128) minimum cell-centre concentration and the
  total oxygen influx are reported for the two grids side by side.
* Acceptance requires the discrete mass-balance gap |influx - consumption|
  to be within BALANCE_TOL (1e-8) on both grids.
* A recipe whose fine-grid minimum meets its threshold is released ("pass")
  and may be entered into the registry, which holds at most MAX_RECIPES (8).
* Changing the window configuration of an in-book recipe triggers a fresh
  recompute and flips its state between release and hypoxia interlock.
* All-windows-closed and out-of-range requests are rejected and never alter
  the registry or any previously registered result.
"""
from __future__ import annotations

import json
import os
import threading
import time
import uuid

from .native import SolverError, WINDOW_KEYS, get_solver

GRIDS = (64, 128)
BALANCE_TOL = 1e-8
MAX_RECIPES = 8


class ValidationError(ValueError):
    """Raised for an out-of-range or otherwise inadmissible request."""


def _validate_payload(payload: dict) -> dict:
    try:
        beta = float(payload["beta"])
        kappa = float(payload["kappa"])
        threshold = float(payload["threshold"])
        region = [float(v) for v in payload["region"]]
        windows = {k: bool(payload["windows"][k]) for k in WINDOW_KEYS}
    except (KeyError, TypeError, ValueError) as exc:
        raise ValidationError(f"malformed payload: {exc}") from exc

    if not (beta > 0.0):
        raise ValidationError("beta must be positive")
    if not (kappa > 0.0):
        raise ValidationError("kappa must be positive inside the cell region")
    if not (0.0 < threshold <= 1.0):
        raise ValidationError("threshold must lie in (0, 1]")
    x0, x1, y0, y1 = region
    if not (0.0 <= x0 < x1 <= 1.0 and 0.0 <= y0 < y1 <= 1.0):
        raise ValidationError("cell region must be an ordered rectangle inside [0,1]^2")
    if not any(windows[k] for k in WINDOW_KEYS):
        raise ValidationError("at least one window must be open")
    return {"beta": beta, "kappa": kappa, "threshold": threshold,
            "region": region, "windows": windows}


def evaluate(payload: dict) -> dict:
    """Solve a candidate on both grids. Never touches the registry."""
    spec = _validate_payload(payload)
    solver = get_solver()
    runs = {}
    for n in GRIDS:
        try:
            runs[n] = solver.solve(
                n=n,
                windows=spec["windows"],
                beta=spec["beta"],
                region=tuple(spec["region"]),
                kappa=spec["kappa"],
            )
        except SolverError as exc:
            raise ValidationError(str(exc)) from exc

    for n in GRIDS:
        if runs[n]["balance_abs"] > BALANCE_TOL:
            raise ValidationError(
                f"mass-balance gap {runs[n]['balance_abs']:.2e} on {n}x{n} grid "
                f"exceeds {BALANCE_TOL:.0e}"
            )

    fine = runs[128]
    released = fine["cmin"] >= spec["threshold"]
    return {
        "accepted": True,
        "spec": spec,
        "runs": {str(n): runs[n] for n in GRIDS},
        "fine_cmin": fine["cmin"],
        "fine_influx": fine["influx"],
        "released": released,
        "decision": "pass" if released else "interlock",
    }


class Registry:
    def __init__(self, path: str):
        self._path = path
        self._lock = threading.RLock()
        self._recipes: dict[str, dict] = {}
        self._load()

    # ------------------------------------------------------------------ io
    def _load(self) -> None:
        if not os.path.exists(self._path):
            return
        try:
            with open(self._path, "r", encoding="utf-8") as fh:
                data = json.load(fh)
            if isinstance(data, list):
                self._recipes = {r["id"]: r for r in data}
        except (json.JSONDecodeError, KeyError, OSError):
            # A corrupt store must not take the interlock page down.
            self._recipes = {}

    def _persist(self) -> None:
        os.makedirs(os.path.dirname(self._path), exist_ok=True)
        tmp = self._path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump(list(self._recipes.values()), fh, indent=2)
        os.replace(tmp, self._path)

    # --------------------------------------------------------------- reads
    def list(self) -> list:
        with self._lock:
            return [dict(r) for r in self._recipes.values()]

    def get(self, recipe_id: str) -> dict | None:
        with self._lock:
            r = self._recipes.get(recipe_id)
            return dict(r) if r else None

    def is_full(self) -> bool:
        with self._lock:
            return len(self._recipes) >= MAX_RECIPES

    # -------------------------------------------------------------- writes
    def register(self, payload: dict, name: str = "") -> dict:
        verdict = evaluate(payload)  # raises ValidationError on bad input
        if not verdict["released"]:
            raise ValidationError(
                f"fine-grid minimum {verdict['fine_cmin']:.6f} is below the "
                f"threshold; recipe cannot be registered (interlock)"
            )
        with self._lock:
            if len(self._recipes) >= MAX_RECIPES:
                raise ValidationError(
                    f"registry full ({MAX_RECIPES} recipes); remove one before adding"
                )
            now = time.time()
            recipe_id = uuid.uuid4().hex[:12]
            recipe = {
                "id": recipe_id,
                "name": name or f"recipe-{recipe_id[:6]}",
                "beta": verdict["spec"]["beta"],
                "kappa": verdict["spec"]["kappa"],
                "threshold": verdict["spec"]["threshold"],
                "region": verdict["spec"]["region"],
                "windows": verdict["spec"]["windows"],
                "registered_windows": dict(verdict["spec"]["windows"]),
                "runs": verdict["runs"],
                "registered_fine": dict(verdict["runs"]["128"]),
                "status": "pass",
                "created_at": now,
                "updated_at": now,
            }
            self._recipes[recipe_id] = recipe
            self._persist()
            return dict(recipe)

    def change_windows(self, recipe_id: str, windows: dict) -> dict:
        clean = {k: bool(windows.get(k, False)) for k in WINDOW_KEYS}
        if not any(clean[k] for k in WINDOW_KEYS):
            raise ValidationError("at least one window must be open")
        with self._lock:
            recipe = self._recipes.get(recipe_id)
            if recipe is None:
                raise ValidationError("unknown recipe id")
            payload = {
                "beta": recipe["beta"],
                "kappa": recipe["kappa"],
                "threshold": recipe["threshold"],
                "region": recipe["region"],
                "windows": clean,
            }
            verdict = evaluate(payload)  # validates range and balance, no registry mutation
            recipe["windows"] = clean
            recipe["runs"] = verdict["runs"]
            recipe["status"] = verdict["decision"]
            recipe["updated_at"] = time.time()
            self._persist()
            return dict(recipe)

    def remove(self, recipe_id: str) -> bool:
        with self._lock:
            if recipe_id not in self._recipes:
                return False
            del self._recipes[recipe_id]
            self._persist()
            return True
