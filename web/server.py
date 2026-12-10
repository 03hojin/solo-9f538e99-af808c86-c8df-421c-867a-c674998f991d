"""Standard-library HTTP server for the oxygen interlock page.

All numerical work is delegated to the C++ solver via web.native; this module
is only a thin JSON/HTTP layer over web.registry. No third-party packages are
required, so the same code runs locally and inside the minimal container.
"""
from __future__ import annotations

import json
import os
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from .registry import MAX_RECIPES, Registry, ValidationError

STATIC_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "static")
DATA_PATH = os.environ.get(
    "OXS_DATA",
    os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "data", "recipes.json"),
)

registry = Registry(os.path.abspath(DATA_PATH))

_CONTENT_TYPES = {
    ".html": "text/html; charset=utf-8",
    ".js": "application/javascript; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".json": "application/json; charset=utf-8",
    ".svg": "image/svg+xml",
}


class Handler(BaseHTTPRequestHandler):
    server_version = "OxsInterlock/1.0"

    # ------------------------------------------------------------- helpers
    def _send_json(self, obj: dict, status: int = 200) -> None:
        body = json.dumps(obj).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _read_json(self) -> dict:
        length = int(self.headers.get("Content-Length", 0))
        if length <= 0:
            return {}
        raw = self.rfile.read(length)
        try:
            data = json.loads(raw.decode("utf-8"))
        except json.JSONDecodeError as exc:
            raise ValidationError(f"invalid JSON body: {exc}") from exc
        if not isinstance(data, dict):
            raise ValidationError("JSON body must be an object")
        return data

    def log_message(self, fmt, *args):  # quiet, single-line access log
        pass

    # --------------------------------------------------------------- routes
    def do_GET(self):  # noqa: N802 (stdlib naming)
        path = self.path.split("?", 1)[0]
        try:
            if path == "/api/health":
                return self._send_json({"status": "ok", "capacity": MAX_RECIPES,
                                        "used": len(registry.list())})
            if path == "/api/recipes":
                return self._send_json({"recipes": registry.list(),
                                        "capacity": MAX_RECIPES})
            return self._serve_static(path)
        except Exception as exc:  # never leak a stack trace to the client
            return self._send_json({"error": str(exc)}, 500)

    def do_POST(self):  # noqa: N802
        path = self.path.split("?", 1)[0]
        try:
            payload = self._read_json()
            if path == "/api/evaluate":
                from .registry import evaluate
                return self._send_json(evaluate(payload))
            if path == "/api/recipes":
                name = str(payload.pop("name", ""))
                recipe = registry.register(payload, name=name)
                return self._send_json(recipe, 201)
            if path.startswith("/api/recipes/") and path.endswith("/windows"):
                recipe_id = path.split("/")[3]
                windows = payload.get("windows")
                if not isinstance(windows, dict):
                    raise ValidationError("missing 'windows' object")
                recipe = registry.change_windows(recipe_id, windows)
                return self._send_json(recipe)
            return self._send_json({"error": "not found"}, 404)
        except ValidationError as exc:
            return self._send_json({"error": str(exc)}, 400)
        except Exception as exc:
            return self._send_json({"error": str(exc)}, 500)

    def do_DELETE(self):  # noqa: N802
        path = self.path.split("?", 1)[0]
        try:
            if path.startswith("/api/recipes/"):
                recipe_id = path.split("/")[3]
                if registry.remove(recipe_id):
                    return self._send_json({"removed": recipe_id})
                return self._send_json({"error": "unknown recipe id"}, 404)
            return self._send_json({"error": "not found"}, 404)
        except ValidationError as exc:
            return self._send_json({"error": str(exc)}, 400)
        except Exception as exc:
            return self._send_json({"error": str(exc)}, 500)

    def _serve_static(self, path: str) -> None:
        if path in ("/", "/index.html"):
            path = "/index.html"
        rel = os.path.normpath(path).lstrip("/")
        full = os.path.normpath(os.path.join(STATIC_DIR, rel))
        if not full.startswith(STATIC_DIR) or not os.path.isfile(full):
            return self._send_json({"error": "not found"}, 404)
        ext = os.path.splitext(full)[1]
        with open(full, "rb") as fh:
            body = fh.read()
        self.send_response(200)
        self.send_header("Content-Type", _CONTENT_TYPES.get(ext, "application/octet-stream"))
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


def main() -> None:
    host = os.environ.get("OXS_HOST", "0.0.0.0")
    port = int(os.environ.get("OXS_PORT", "8080"))
    httpd = ThreadingHTTPServer((host, port), Handler)
    print(f"oxygen interlock page listening on http://{host}:{port} "
          f"(data: {os.path.abspath(DATA_PATH)})", flush=True)
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        httpd.server_close()


if __name__ == "__main__":
    main()
