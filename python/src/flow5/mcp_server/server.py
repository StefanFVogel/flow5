"""MCP tools of flow5: few, well-described tools over the Python API, one core session per process."""

from collections.abc import Iterator
from contextlib import contextmanager
from typing import Annotated

import anyio
from mcp.server.mcpserver import Context, Image, MCPServer
from mcp.server.mcpserver.exceptions import ResourceNotFoundError, ToolError
from pydantic import Field

import flow5
from flow5.case import FoilCase, MixCase, PlaneCase
from flow5.mcp_server.analysis_service import (
    AnalysisService,
    ResponseKind,
    ResponseRequest,
    SweepRequest,
    TrimQuantity,
    TrimRequest,
)
from flow5.mcp_server.object_service import ExportKind, ObjectService
from flow5.mcp_server.polar_schema import (
    POLAR_SCHEMA_URI,
    POLAR_TYPES,
    polar_case,
    polar_fields_description,
    polar_schema_json,
)
from flow5.mcp_server.result_documents import CSV_SUFFIX, JSON_SUFFIX, RESULT_URI, result_csv, result_json
from flow5.mcp_server.result_plot import MAX_PANELS, PLOT_MIME_TYPE, PLOT_SUFFIX, ResultPlotter, plotting_available
from flow5.mcp_server.session import Flow5Session, StoredResult
from flow5.mcp_server.workspace import Workspace
from flow5.serialize import DEFAULT_SUMMARY_ROWS

SERVER_NAME = "flow5"
DEFAULT_TIMEOUT_S = 300.0
MAX_TIMEOUT_S = 3600.0
MAX_RUN_POINTS = 200
MAX_RESULT_ROWS = 200
DEFAULT_TRIM_SCAN = tuple(float(c) for c in range(-10, 11, 2))
EXPECTED_ERRORS = (ValueError, TypeError, KeyError, RuntimeError, OSError)

INSTRUCTIONS = """\
flow5 aerodynamic analysis (panel/VLM methods, XFoil) of foils and planes. SI units, angles in deg.
Typical order: create_foil (hinge for flaps) -> build_plane -> create_polar or sweep_flaps / trim ->
get_results / time_response.
Objects live in one server-side session and are addressed by ID: planes by name, plane polars as
"<plane>/<polar>", results as r1, r2, ... Answers are compact (rounded, at most 20 rows); use
get_results for more rows or columns, the resources flow5://results/<id>.csv|.json for everything
(and plot_result or flow5://results/<id>.png for a diagram, if the server has matplotlib).
Flaps are named "<wing>_flap_<n>", numbered from the left to the right tip; + deflection = trailing
edge down. Long runs report progress and stop at timeout_s; a running core step always finishes,
later steps are skipped."""

POLAR_FIELDS = polar_fields_description()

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
        workspace: Directory tree the tools may read and write files in.
    """

    def __init__(self, session: Flow5Session, workspace: Workspace) -> None:
        self._session = session
        self._analysis = AnalysisService(session)
        self._objects = ObjectService(session, workspace)
        self._plotter = ResultPlotter()

    def register(self, server: MCPServer) -> None:
        """Add all tools to ``server``; their docstrings are the descriptions the client sees."""
        tools = (
            self.create_foil,
            self.build_plane,
            self.create_polar,
            self.set_flaps,
            self.sweep_flaps,
            self.load_file,
            self.list_session,
            self.reset_session,
            self.run_polar,
            self.trim,
            self.time_response,
            self.get_results,
            self.export,
        )
        for tool in tools:
            server.add_tool(tool, structured_output=False)
        csv_resource = server.resource(RESULT_URI + CSV_SUFFIX, mime_type="text/csv", description="Result as CSV")
        json_resource = server.resource(RESULT_URI + JSON_SUFFIX, mime_type="application/json", description="Result")
        csv_resource(self.result_as_csv)
        json_resource(self.result_as_json)
        schema_resource = server.resource(
            POLAR_SCHEMA_URI, mime_type="application/json", description="JSON schema of a polar type"
        )
        schema_resource(self.polar_schema)
        if plotting_available():
            server.add_tool(self.plot_result, structured_output=False)
            plot_resource = server.resource(RESULT_URI + PLOT_SUFFIX, mime_type=PLOT_MIME_TYPE, description="Plot")
            plot_resource(self.result_as_png)

    def result_as_csv(self, result_id: str) -> str:
        """All rows and columns of a stored result as CSV."""
        return result_csv(self._stored(result_id))

    def result_as_json(self, result_id: str) -> str:
        """All rows of a stored result as JSON records."""
        return result_json(self._stored(result_id))

    def polar_schema(self, polar_type: str) -> str:
        """The full JSON schema of the polar case of ``polar_type``, e.g. fixed_speed."""
        if polar_type not in POLAR_TYPES:
            raise ResourceNotFoundError(f"unknown polar type {polar_type!r}")
        return polar_schema_json(polar_type)

    def result_as_png(self, result_id: str) -> bytes:
        """The typical plot of a stored result as PNG, e.g. Cm over deflection for a flap sweep."""
        stored = self._stored(result_id)
        with tool_errors():
            return self._plotter.render(stored, self._plotter.default_axes(stored))

    async def plot_result(
        self,
        result_id: Annotated[str, Field(description="Result ID, e.g. r1")],
        y: Annotated[
            list[str] | None, Field(max_length=MAX_PANELS, description="Columns, one panel each; omit for default")
        ] = None,
        x: Annotated[str | None, Field(description="Column on the x axis; omit for the running variable")] = None,
        series: Annotated[str | None, Field(description="Column with one line per value, e.g. alpha")] = None,
    ) -> Image:
        """PNG line plot of a stored result, with axis units and a legend per series.

        Defaults: flap sweep Cm over deflection [deg] with one line per alpha (or V, beta); polar run CL,
        CD, Cm over the running variable; trim scan V, CL, Cm over the control; time response all states
        over time [s]. Only call it when a diagram is wanted: an image costs far more than a table.
        """
        with tool_errors():
            stored = self._session.result(result_id)
            axes = self._plotter.axes(stored, x, y, series)
            png = await anyio.to_thread.run_sync(self._plotter.render, stored, axes)
            return Image(data=png, format="png")

    async def export(
        self,
        kind: Annotated[
            ExportKind,
            Field(description="project (.fl5), case (.json/.yaml), plane_xml, polar_xml, result_csv, result_json"),
        ],
        path: Annotated[str, Field(description="File to write in the workspace (overwritten if it exists)")],
        object_id: Annotated[
            str | None, Field(description="Plane name, polar ID or result ID; omit for project")
        ] = None,
    ) -> dict[str, object]:
        """Write the session as a .fl5 project, a plane as a case or flow5 XML, a polar as XML, or a result.

        A .fl5 project keeps everything including flap hinges. A case (as for create_foil, build_plane and
        create_polar, with all polars of the plane) and plane XML write the foils as .dat files next to
        the file; the case keeps the hinges, the XML does not. An existing .dat with other contents is
        only replaced by plane XML.
        """
        async with self._session.lock:
            with tool_errors():
                return self._objects.export(kind, path, object_id)

    def _stored(self, result_id: str) -> StoredResult:
        if result_id not in self._session.results:
            raise ResourceNotFoundError(f"unknown result {result_id!r}")
        return self._session.results[result_id]

    async def create_foil(
        self, foil: Annotated[FoilCase, Field(description="Foil: name and naca or dat (workspace file)")]
    ) -> dict[str, object]:
        """Create a foil from a NACA designation or a .dat file, optionally repanelled and with a flap hinge.

        A trailing-edge hinge (te_flap_hinge.x_hinge as chord fraction, e.g. 0.75) makes the foil carry a
        flap; in 3D a wing strip has a flap when the foils at both of its ends have one. Write 4-digit
        NACA designations with a leading zero as strings ("0010").
        """
        async with self._session.lock:
            with tool_errors():
                return self._objects.create_foil(foil)

    async def build_plane(
        self,
        plane: Annotated[PlaneCase, Field(description="Plane: name and wings (or xml), optional fuse, point masses")],
    ) -> dict[str, object]:
        """Build a plane from wings with sections root (y = 0) to tip, or read it from a plane XML.

        An optional NURBS fuse has frames from nose to tail, each with control points [y, z] of the right
        half from the top to the keel, all frames with the same number of points.

        Sections reference foils by name; create them first. Returns span, area, MAC, mass, CoG and
        the flap names to use in polars, sweeps and trims.
        """
        async with self._session.lock:
            with tool_errors():
                return self._objects.build_plane(plane)

    async def create_polar(
        self,
        plane: Annotated[str, Field(description="Plane name")],
        polar_type: Annotated[str, Field(json_schema_extra={"enum": list(POLAR_TYPES)}, description="Kind of polar")],
        polar: Annotated[dict[str, object], Field(description=POLAR_FIELDS)],
        mixes: Annotated[
            list[MixCase] | None,
            Field(description="Flap mixes, referenced by name in a stability polar or as sweep_flaps gains"),
        ] = None,
    ) -> dict[str, object]:
        """Create a plane polar: fixed_speed (T1), fixed_lift, glide, fixed_alpha, sideslip, control (T6),
        stability (T7), operating_points (T8) or xml (read from a workspace file), chosen by polar_type.

        'polar' holds the fields of that case; flap angles [deg] go in its 'flaps' by flap name. Returns the
        polar ID for run_polar and core warnings (e.g. viscous drag ignores flap angles).
        """
        async with self._session.lock:
            with tool_errors():
                return self._objects.create_polar(plane, polar_case(polar_type, polar), mixes or [])

    async def set_flaps(
        self,
        polar: Annotated[str, Field(description='ID of a polar made with create_polar, "<plane>/<polar>"')],
        flaps: Annotated[dict[str, float], Field(description="Flap angle [deg] per flap name (T7: gains)")],
    ) -> dict[str, object]:
        """Create a copy of a polar with other flap angles; the original keeps its results.

        A polar is frozen after its first run, so changed flaps always give a new polar ID.
        """
        async with self._session.lock:
            with tool_errors():
                return self._objects.set_flaps(polar, flaps)

    async def sweep_flaps(
        self,
        polar: Annotated[
            str,
            Field(description="Base polar ID from create_polar: fixed_speed, fixed_lift, glide, fixed_alpha, sideslip"),
        ],
        deflections: Annotated[list[float], Field(min_length=1, max_length=MAX_RUN_POINTS, description="[deg]")],
        values: Annotated[
            list[float],
            Field(min_length=1, max_length=MAX_RUN_POINTS, description="Running variable per deflection (alpha [deg])"),
        ],
        gains: Annotated[
            str | dict[str, float],
            Field(description='Gain per flap name, e.g. both elevons {"<left>": 1, "<right>": 1}, or a mix name'),
        ],
        context: Context,
        timeout_s: Seconds = DEFAULT_TIMEOUT_S,
    ) -> dict[str, object]:
        """Flap sweep: one polar per deflection, flap = base angle + gain x deflection, each run over values.

        The base polar (create_polar) gives type, speed, method and the base flap angles; mixes named in
        gains are those passed to create_polar. Returns CL, CD, Cm and hinge moments [N.m] per deflection
        (compact) and a result ID. Progress is reported per deflection; the time limit and cancellation
        stop between deflections.
        """
        request = SweepRequest(polar, deflections, values, gains, timeout_s)
        async with self._session.lock:
            with tool_errors():
                return await self._analysis.sweep_flaps(context, request)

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
        runs are appended. Points the core cannot solve (e.g. no trim) are counted in failed_in_core;
        core_warnings holds the core's log lines that explain them.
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
        max_rows: Annotated[int, Field(ge=1, le=MAX_RESULT_ROWS)] = DEFAULT_SUMMARY_ROWS,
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
