#!/usr/bin/env bash
# Start the flow5 MCP server (#7) over stdio inside the headless container, e.g. from .mcp.json.
# Needs the core and the Python package built once:
#   tools/headless/run.sh tools/headless/build.sh && tools/headless/run.sh tools/headless/python_test.sh
# The tools read and write files only in the workspace build-headless/mcp-workspace (relative to the
# repository root); FLOW5_MCP_WORKSPACE=<folder in the repository> selects another one.
# stdout belongs to the MCP protocol: all messages of this script go to stderr.
set -euo pipefail
ROOT=$(cd "$(dirname "$0")/../.." && pwd)
IMAGE=${FLOW5_HEADLESS_IMAGE:-flow5-headless}
WORKSPACE=${FLOW5_MCP_WORKSPACE:-build-headless/mcp-workspace}
VENV=build-headless/venv

# The venv's python links to the container's interpreter, so only its pyvenv.cfg exists on the host.
if ! docker image inspect "$IMAGE" >/dev/null 2>&1 || [ ! -f "$ROOT/$VENV/pyvenv.cfg" ]; then
    echo "flow5 MCP server: build first (tools/headless/run.sh tools/headless/build.sh, then python_test.sh)" >&2
    exit 1
fi
case "/$WORKSPACE/" in
    //* | */../*)
        echo "flow5 MCP server: FLOW5_MCP_WORKSPACE must be a folder inside the repository, relative to it" >&2
        exit 1 ;;
esac
mkdir -p "$ROOT/$WORKSPACE"
exec docker run --rm -i --user "$(id -u):$(id -g)" \
    -e HOME=/tmp -e FLOW5_MCP_WORKSPACE="/src/$WORKSPACE" \
    -v "$ROOT":/src -w /src "$IMAGE" "$VENV/bin/python" -m flow5.mcp_server
