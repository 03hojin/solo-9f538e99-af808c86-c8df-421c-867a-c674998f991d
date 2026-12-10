"""End-to-end tests for the native binding, registry rules and HTTP API.

Run from the repository root after building the solver:
    make -C solver
    python3 -I tests/test_solver.py

The tests use only the Python standard library and create their private data
directory under a mktemp folder that is removed on exit.
"""
from __future__ import annotations

import json
import os
import sys
import tempfile
import threading
import time
import urllib.request
import urllib.error
from http.client import RemoteDisconnected

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
os.environ["OXS_LIB"] = os.path.join(ROOT, "solver", "build", "liboxsolver.so")

from web.native import NativeSolver, SolverError  # noqa: E402
from web.registry import (  # noqa: E402
    BALANCE_TOL, MAX_RECIPES, Registry, ValidationError, evaluate,
)

REF_TOL = 4e-4  # spec acceptance tolerance around the published 4-decimal values

BASE_CASE = {
    "beta": 10.0,
    "kappa": 16.0,
    "threshold": 0.12,
    "region": [0.5, 1.0, 0.0, 0.5],
    "windows": {"left": True, "right": False, "bottom": False, "top": True},
}

_passed = 0
_failed = 0


def check(name: str, condition: bool, detail: str = "") -> None:
    global _passed, _failed
    if condition:
        _passed += 1
        print(f"  PASS {name}")
    else:
        _failed += 1
        print(f"  FAIL {name} {detail}")


def approx(a: float, b: float, tol: float = REF_TOL) -> bool:
    return abs(a - b) <= tol


def test_native_reference_values() -> None:
    print("[1] native library reproduces spec reference values")
    solver = NativeSolver()
    region = tuple(BASE_CASE["region"])

    fine_left_top = solver.solve(128, BASE_CASE["windows"], 10.0, region, 16.0)
    check("left+top cmin ~= 0.1426", approx(fine_left_top["cmin"], 0.1426),
          f"got {fine_left_top['cmin']:.6f}")
    check("left+top influx ~= 1.0320", approx(fine_left_top["influx"], 1.0320),
          f"got {fine_left_top['influx']:.6f}")

    left_only = dict(BASE_CASE["windows"], top=False)
    fine_left = solver.solve(128, left_only, 10.0, region, 16.0)
    check("left-only cmin ~= 0.1038 (interlock)", approx(fine_left["cmin"], 0.1038),
          f"got {fine_left['cmin']:.6f}")
    check("left-only is below 0.12 threshold", fine_left["cmin"] < 0.12)

    for n in (64, 128):
        run = solver.solve(n, BASE_CASE["windows"], 10.0, region, 16.0)
        check(f"n={n} balance gap <= 1e-8", run["balance_abs"] <= BALANCE_TOL,
              f"got {run['balance_abs']:.2e}")


def test_native_rejections() -> None:
    print("[2] native rejections")
    solver = NativeSolver()
    region = tuple(BASE_CASE["region"])
    closed = {k: False for k in ("left", "right", "bottom", "top")}
    try:
        solver.solve(128, closed, 10.0, region, 16.0)
        check("all-closed rejected", False)
    except SolverError:
        check("all-closed rejected", True)
    try:
        solver.solve(128, BASE_CASE["windows"], 10.0, (0.5, 1.2, 0.0, 0.5), 16.0)
        check("out-of-range region rejected", False)
    except SolverError:
        check("out-of-range region rejected", True)
    try:
        solver.solve(128, BASE_CASE["windows"], -1.0, region, 16.0)
        check("non-positive beta rejected", False)
    except SolverError:
        check("non-positive beta rejected", True)


def test_evaluate_and_registry() -> None:
    print("[3] evaluation, registry capacity and interlock flip")
    with tempfile.TemporaryDirectory(prefix="solo-check.") as tmp:
        reg = Registry(os.path.join(tmp, "recipes.json"))

        verdict = evaluate(BASE_CASE)
        check("base case released", verdict["released"] is True)
        check("both grids present", set(verdict["runs"]) == {"64", "128"})

        recipe = reg.register(BASE_CASE, name="spec-case")
        rid = recipe["id"]
        check("registered as pass", recipe["status"] == "pass")
        check("registry persisted", os.path.exists(os.path.join(tmp, "recipes.json")))

        # registry survives reload from disk
        reg2 = Registry(os.path.join(tmp, "recipes.json"))
        check("state reloads from disk", reg2.get(rid) is not None)

        # closing the top window must flip it to interlock
        flipped = reg.change_windows(rid, {**BASE_CASE["windows"], "top": False})
        check("window change flips to interlock", flipped["status"] == "interlock")
        check("interlock fine cmin ~= 0.1038",
              approx(flipped["runs"]["128"]["cmin"], 0.1038))
        original = reg.get(rid)
        try:
            reg.change_windows(rid, {k: False for k in
                                     ("left", "right", "bottom", "top")})
            check("all-closed change rejected", False)
        except ValidationError:
            check("all-closed change rejected", True)
        after = reg.get(rid)
        check("rejected change leaves stored result untouched",
              after["runs"]["128"]["cmin"] == original["runs"]["128"]["cmin"])

        # capacity cap of 8
        for i in range(MAX_RECIPES - 1):
            reg.register(BASE_CASE, name=f"fill-{i}")
        try:
            reg.register(BASE_CASE, name="overflow")
            check("full registry rejects ninth recipe", False)
        except ValidationError:
            check("full registry rejects ninth recipe", True)

        # below-threshold candidate cannot be registered
        reg3 = Registry(os.path.join(tmp, "other.json"))
        hypoxic = dict(BASE_CASE, windows={**BASE_CASE["windows"], "top": False})
        try:
            reg3.register(hypoxic, name="should-fail")
            check("hypoxic recipe cannot register", False)
        except ValidationError:
            check("hypoxic recipe cannot register", True)
        check("failed register leaves registry empty", reg3.list() == [])


def test_http_api() -> None:
    print("[4] HTTP API end to end")
    with tempfile.TemporaryDirectory(prefix="solo-check.") as tmp:
        os.environ["OXS_DATA"] = os.path.join(tmp, "http.json")
        # Import a fresh server bound to the temp data path.
        import importlib
        import web.server as server_mod
        importlib.reload(server_mod)
        httpd = server_mod.ThreadingHTTPServer(("127.0.0.1", 0), server_mod.Handler)
        port = httpd.server_address[1]
        thread = threading.Thread(target=httpd.serve_forever, daemon=True)
        thread.start()
        time.sleep(0.1)
        base = f"http://127.0.0.1:{port}"

        def call(method: str, path: str, payload=None):
            data = None if payload is None else json.dumps(payload).encode()
            req = urllib.request.Request(base + path, data=data, method=method,
                                         headers={"Content-Type": "application/json"})
            try:
                with urllib.request.urlopen(req) as resp:
                    return resp.status, json.loads(resp.read().decode())
            except urllib.error.HTTPError as exc:
                return exc.code, json.loads(exc.read().decode())

        try:
            status, health = call("GET", "/api/health")
            check("health endpoint", status == 200 and health["capacity"] == 8)

            status, verdict = call("POST", "/api/evaluate", BASE_CASE)
            check("evaluate via HTTP", status == 200 and verdict["released"])

            status, recipe = call("POST", "/api/recipes", BASE_CASE)
            check("register via HTTP", status == 201 and recipe["status"] == "pass")
            rid = recipe["id"]

            status, changed = call(
                "POST", f"/api/recipes/{rid}/windows",
                {"windows": {**BASE_CASE["windows"], "top": False}})
            check("window change via HTTP interlocks",
                  status == 200 and changed["status"] == "interlock")

            status, err = call("POST", "/api/evaluate",
                               {**BASE_CASE,
                                "windows": {k: False for k in
                                            ("left", "right", "bottom", "top")}})
            check("all-closed HTTP 400", status == 400 and "window" in err["error"])

            status, err = call("POST", "/api/evaluate",
                               {**BASE_CASE, "region": [0.5, 1.2, 0, 0.5]})
            check("out-of-range HTTP 400", status == 400)

            status, listing = call("GET", "/api/recipes")
            check("listing via HTTP", status == 200 and len(listing["recipes"]) == 1)

            with urllib.request.urlopen(base + "/") as resp:
                check("static index served", resp.status == 200 and
                      "联锁".encode() in resp.read())

            status, _ = call("DELETE", f"/api/recipes/{rid}")
            check("delete via HTTP", status == 200)
        finally:
            httpd.shutdown()
            httpd.server_close()


def main() -> int:
    test_native_reference_values()
    test_native_rejections()
    test_evaluate_and_registry()
    test_http_api()
    print(f"\n{_passed} passed, {_failed} failed")
    return 1 if _failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
