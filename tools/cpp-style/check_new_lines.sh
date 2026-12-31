#!/usr/bin/env bash
# Show clang-format suggestions for NEW/CHANGED C++ lines only.
#
# Equivalent to `git clang-format --diff <base>`, but works without a local
# clang-format: git runs on the host, clang-format-diff in the headless image.
# Never touches unchanged upstream lines and never writes files.
#
# Usage (from repo root):
#   tools/cpp-style/check_new_lines.sh [base] [path ...]   # default base: HEAD
# Optional paths (git pathspecs, e.g. C++ files) restrict the check.
# Exit code: 0 = new lines match .clang-format, 1 = suggestions printed.
set -euo pipefail

BASE=${1:-HEAD}
shift || true
ROOT=$(cd "$(dirname "$0")/../.." && pwd)
cd "$ROOT"

PATCH_FILE=build-headless/cpp-style-new-lines.patch
mkdir -p build-headless
if [ "$#" -gt 0 ]; then
    git diff -U0 --no-color "$BASE" -- "$@" > "$PATCH_FILE"
else
    git diff -U0 --no-color "$BASE" -- '*.h' '*.cpp' > "$PATCH_FILE"
fi
if [ ! -s "$PATCH_FILE" ]; then
    echo "Keine geänderten C++-Zeilen gegenüber $BASE."
    exit 0
fi
# run.sh does not forward stdin, so the patch is passed as a file in the mount.
# clang-format-diff exits 1 when it has suggestions (expected); any other
# non-zero code (docker/clang-format missing) is an error, not a pass.
rc=0
suggestions=$(tools/headless/run.sh sh -c "clang-format-diff -p1 -style=file < $PATCH_FILE") || rc=$?
if [ "$rc" -gt 1 ]; then
    echo "Fehler: clang-format-diff im Container fehlgeschlagen (Exit $rc)." >&2
    exit "$rc"
fi
if [ -z "$suggestions" ]; then
    echo "Neue/geänderte Zeilen entsprechen .clang-format."
    exit 0
fi
printf '%s\n' "$suggestions"
exit 1
