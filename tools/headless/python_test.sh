#!/usr/bin/env bash
# Build the Python bindings against the headless core build and run pytest without a display (issue #4).
# Run inside the container after the core libraries are built:
#   tools/headless/run.sh tools/headless/build.sh XFoilRun
#   tools/headless/run.sh tools/headless/python_test.sh [pytest args...]
set -euo pipefail

SRC=$(pwd)
BUILD=${BUILD:-$SRC/build-headless}
VENV=$BUILD/venv
export FLOW5_PREFIX=$BUILD/prefix

unset DISPLAY WAYLAND_DISPLAY QT_QPA_PLATFORM
[ -x "$VENV/bin/python" ] || python3 -m venv "$VENV"
"$VENV/bin/pip" install --quiet --upgrade pip
"$VENV/bin/pip" install --quiet "$SRC/python[test]" -Cbuild-dir="$BUILD/python"
"$VENV/bin/pip" install --quiet "nanobind>=2.4"
"$VENV/bin/python" -m nanobind.stubgen -q -m flow5._core -o "$BUILD/_core.pyi"
diff -u "$SRC/python/src/flow5/_core.pyi" "$BUILD/_core.pyi" \
    || { echo "python/src/flow5/_core.pyi is stale: copy $BUILD/_core.pyi over it" >&2; exit 1; }
cd "$SRC/python"
exec "$VENV/bin/python" -m pytest -v "$@"
