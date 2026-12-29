#!/usr/bin/env bash
# Run a command inside the flow5-headless container with the repo mounted.
# Usage (from repo root): tools/headless/run.sh <cmd> [args...]
#   tools/headless/run.sh tools/headless/build.sh XFoilRun PlaneRun1
set -euo pipefail
ROOT=$(cd "$(dirname "$0")/../.." && pwd)
IMAGE=${FLOW5_HEADLESS_IMAGE:-flow5-headless}
if ! docker image inspect "$IMAGE" >/dev/null 2>&1; then
    docker build -t "$IMAGE" "$ROOT/tools/headless"
fi
exec docker run --rm --user "$(id -u):$(id -g)" \
    -e HOME=/tmp -e JOBS="${JOBS:-}" \
    -v "$ROOT":/src -w /src "$IMAGE" "$@"
