"""MCP tools of flow5: few, well-described tools over the Python API, one core session per process."""

from collections.abc import Iterator
from contextlib import contextmanager
from typing import Annotated

from mcp.server.mcpserver import Context, MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from pydantic import Field

import flow5
from flow5.mcp_server.analysis_service import (
    AnalysisService,
    ResponseKind,
    ResponseRequest,
    TrimQuantity,
    TrimRequest,
)
from flow5.mcp_server.object_service import ObjectService
from flow5.mcp_server.result_tables import MAX_SUMMARY_ROWS
from flow5.mcp_server.session import Flow5Session
from flow5.mcp_server.workspace import Workspace

SERVER_NAME = "flow5"
DEFAULT_TIMEOUT_S = 300.0
MAX_TIMEOUT_S = 3600.0
MAX_RUN_POINTS = 200
MAX_RESULT_ROWS = 200
DEFAULT_TRIM_SCAN = tuple(float(c) for c in range(-10, 11, 2))
EXPECTED_ERRORS = (ValueError, TypeError, KeyError, RuntimeError, OSError)

INSTRUCTIONS = """\
flow5 aerodynamic analysis (panel/VLM methods, XFoil) of foils and planes. SI units, angles in deg.
Objects live in one server-side session and are addressed by ID: planes by name, plane polars as
"<plane>/<polar>", results as r1, r2, ... Answers are compact (rounded, at most 20 rows); use
get_results for more rows or columns. Flaps are named "<wing>_flap_<n>", numbered from the left to the
right tip; + deflection = trailing edge down. Long runs report progress and stop at timeout_s; a
running core step always finishes, later steps are skipped."""

Seconds = Annotated[float, Field(gt=0.0, le=MAX_TIMEOUT_S, description="Wall-clock limit [s], checked between steps")]


@contextmanager
def tool_errors() -> Iterator[None]:
    """Turn expected flow5 errors into tool errors whose message the client sees and can act on."""
    try:
        yield
    except EXPECTED_ERRORS as error:
        raise ToolError(str(error)) from error


class Flow5Tools:
    """The tools of the server; each call holds the session lock for its whole duration.

    Args:
        session: The core session of this server process.
        workspace: Directory tree the tools may read files from.
    """

    def __init__(self, session: Flow5Session, workspace: Workspace) -> None:
        self._session = session
        self._analysis = AnalysisService(session)
        self._objects = ObjectService(session, workspace)

    def register(self, server: MCPServer) -> None:
        """Add all tools to ``server``; their docstrings are the descriptions the client sees."""
        tools = (
            self.load_file,
            self.list_session,
            self.reset_session,
            self.run_polar,
            self.trim,
            self.time_response,
            self.get_results,
        )
        for tool in tools:
            server.add_tool(tool, structured_output=False)

    async def load_file(
        self,
        path: Annotated[str, Field(description="File in the workspace: .fl5 project, plane .xml or plane polar .xml")],
        plane: Annotated[
            str | None, Field(description="Plane of a plane polar XML; omit for plane XML and .fl5")
        ] = None,
    ) -> dict[str, object]:
        """Load a flow5 project (.fl5, replaces all objects), a plane XML or a plane polar XML.

        Plane XML files reference foils by name: the foils must exist first. Paths are relative to the
        server's workspace directory.
        """
        async with self._session.lock:
            with tool_errors():
                return self._objects.load_file(path, plane)

    async def list_session(self) -> dict[str, object]:
        """List foils, planes (with span, area, MAC, mass, CoG and flap names), polar IDs and result IDs."""
        async with self._session.lock:
            with tool_errors():
                return self._objects.session_overview()

    async def reset_session(self) -> dict[str, object]:
        """Delete all foils, planes and polars. Stored results (r1, ...) stay readable."""
        async with self._session.lock:
            with tool_errors():
                return self._objects.reset()

    async def run_polar(
        self,
        polar: Annotated[str, Field(description='Polar ID "<plane>/<polar>"')],
        context: Context,
        values: Annotated[
            list[float] | None,
            Field(
                max_length=MAX_RUN_POINTS,
                description="Running variable: alpha [deg] for types 1-3, V [m/s] type 4, beta [deg] type 5, "
                "t in [0, 1] type 6, control value type 7",
            ),
        ] = None,
        points: Annotated[
            list[tuple[float, float, float]] | None,
            Field(max_length=MAX_RUN_POINTS, description="Type 8 only: (alpha [deg], beta [deg], V [m/s]) points"),
        ] = None,
        timeout_s: Seconds = DEFAULT_TIMEOUT_S,
    ) -> dict[str, object]:
        """Run a plane polar and store the result (CL, CD, Cm, ..., hinge moments per flap).

        Returns a result ID and a compact table. A polar is frozen after its first run; points of later
        runs are appended. Points the core cannot solve (e.g. no trim) are counted in failed_in_core.
        """
        async with self._session.lock:
            with tool_errors():
                return await self._analysis.run_polar(context, polar, values or [], points or [], timeout_s)

    async def trim(
        self,
        plane: Annotated[str, Field(description="Plane name")],
        quantity: Annotated[TrimQuantity, Field(description="Target: velocity [m/s], cl, or alpha [deg]")],
        value: Annotated[float, Field(description="Target value")],
        flap_gains: Annotated[
            dict[str, float],
            Field(description='Flap deflection per control unit [deg], e.g. both elevons {"<left>": 1, "<right>": 1}'),
        ],
        context: Context,
        mixes: Annotated[
            dict[str, dict[str, float]] | None,
            Field(description='Extra controls for derivatives and time responses, e.g. {"roll": {left: 1, right: -1}}'),
        ] = None,
        bracket: Annotated[
            tuple[float, float] | None,
            Field(description="Control interval containing the target; omit to scan for one"),
        ] = None,
        scan: Annotated[
            list[float] | None,
            Field(min_length=2, max_length=MAX_RUN_POINTS, description="Control values to scan; default -10:2:10"),
        ] = None,
        method: Annotated[flow5.AnalysisMethod, Field(description="3D method")] = flow5.AnalysisMethod.TRIUNIFORM,
        timeout_s: Seconds = DEFAULT_TIMEOUT_S,
    ) -> dict[str, object]:
        """Find the flap setting at which the plane flies trimmed (Cm = 0, lift = weight) at a target.

        Creates a stability (type 7) polar whose control deflects each flap by gain x control, scans
        the control for an interval around the target and solves for it; every evaluation is a core
        run. Returns control, flap angles, alpha, V, CL, eigenvalues and a result ID for time_response.
        If the target is out of reach, the error lists the reachable values per control.
        """
        request = TrimRequest(
            plane, quantity, value, flap_gains, mixes or {}, bracket, scan or DEFAULT_TRIM_SCAN, method, timeout_s
        )
        async with self._session.lock:
            with tool_errors():
                return await self._analysis.trim(context, request)

    async def time_response(
        self,
        trim_result: Annotated[str, Field(description="Result ID of a trim call")],
        kind: Annotated[ResponseKind, Field(description="forced (control inputs), initial (perturbation), modal")],
        duration: Annotated[float, Field(gt=0.0, description="End time [s]")],
        dt: Annotated[float, Field(gt=0.0, description="Time step [s]")],
        inputs: Annotated[
            dict[str, list[tuple[float, float]]] | None,
            Field(description='forced: control name -> (t [s], value) points, e.g. {"control": [[0,0],[0.5,1],[1,0]]}'),
        ] = None,
        initial_state: Annotated[
            tuple[float, float, float, float] | None,
            Field(description="initial: (u, w, q, theta) or (v, p, r, phi) in SI/rad"),
        ] = None,
        mode: Annotated[int | None, Field(ge=0, le=7, description="modal: 0-3 longitudinal, 4-7 lateral")] = None,
        longitudinal: Annotated[bool, Field(description="Longitudinal (u, w, q, theta) or lateral states")] = True,
    ) -> dict[str, object]:
        """Time response of the perturbation state about a trimmed flight (linear model, SI/rad).

        The controls of a trim are "control" and the names given in its mixes. Returns min, max and
        final value per state, a compact table and a result ID.
        """
        request = ResponseRequest(trim_result, kind, inputs or {}, initial_state, mode, duration, dt, longitudinal)
        async with self._session.lock:
            with tool_errors():
                return await self._analysis.time_response(request)

    async def get_results(
        self,
        result_id: Annotated[str, Field(description="Result ID, e.g. r1")],
        columns: Annotated[list[str] | None, Field(description="Columns to return; omit for all")] = None,
        first_row: Annotated[int, Field(ge=0)] = 0,
        max_rows: Annotated[int, Field(ge=1, le=MAX_RESULT_ROWS)] = MAX_SUMMARY_ROWS,
    ) -> dict[str, object]:
        """Rows of a stored result with 6 significant digits."""
        with tool_errors():
            return self._analysis.results(result_id, columns, first_row, max_rows)


def create_server(workspace: Workspace | None = None) -> MCPServer:
    """The flow5 MCP server with a fresh session."""
    server = MCPServer(SERVER_NAME, instructions=INSTRUCTIONS)
    Flow5Tools(Flow5Session(), workspace or Workspace.from_environment()).register(server)
    return server


def main() -> None:
    """Entry point ``flow5-mcp``: serve over stdio."""
    create_server().run("stdio")
