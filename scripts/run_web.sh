#!/usr/bin/env bash
# Build the native solver and start the interlock web page.
set -euo pipefail
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"

make -C "$HERE/solver"
export OXS_LIB="$HERE/solver/build/liboxsolver.so"
export OXS_HOST="${OXS_HOST:-0.0.0.0}"
export OXS_PORT="${OXS_PORT:-8080}"
# -I keeps the interpreter isolated; the package path is added in code.
exec python3 -I -c "import sys; sys.path.insert(0, '$HERE'); import web.server; web.server.main()"
