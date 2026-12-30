"""MCP server (#7): the tools over an in-memory client, at the FlyingWingFlaps reference case."""

import base64
import dataclasses
import json
import math
import struct
import sys
import time
from pathlib import Path

import anyio
import pytest
from mcp.client import Client
from mcp.shared.exceptions import MCPError
from mcp_types import BlobResourceContents, CallToolResult, ImageContent, TextResourceContents
from test_analysis import LEFT, RIGHT, printed_tolerance
from test_fuse_build import PLANERUN4_FUSE
from test_fuse_case import planerun4_fuse_data
from test_geometry import ELEVON_FOIL, NX_PANELS, ROOT_FOIL, build_flying_wing
from test_plane_run import (
    ELEVON_ANGLES,
    ELEVON_HINGE,
    FLYING_WING_ALPHAS,
    FOIL_BUNCHING,
    REFERENCE,
    flying_wing_polar,
    make_flying_wing,
    read_csv,
)

import flow5
from flow5 import case
from flow5.mcp_server import create_server
from flow5.mcp_server import result_documents, server
from flow5.mcp_server.chunked_run import ChunkedRun
from flow5.mcp_server.result_plot import PlotAxes, ResultPlotter
from flow5.mcp_server.session import StoredResult
from flow5.mcp_server.workspace import Workspace
from flow5.serialize import Table

pytestmark = pytest.mark.anyio

PLANE = "Flying wing"
CASE_FOLDER = "case"
T1_POLAR = "T1 elevons -5"
T1_ID = f"{PLANE}/{T1_POLAR}"
ELEVON_ANGLE = -5.0
PROJECT = "flying_wing.fl5"
BOTH_ELEVONS = {LEFT: 1.0, RIGHT: 1.0}
ROLL_MIX = {"roll": {LEFT: 1.0, RIGHT: -1.0}}
HINGE_LEFT, HINGE_RIGHT = f"hinge_moment_{LEFT}", f"hinge_moment_{RIGHT}"
SWEEP_ALPHA = 4.0
TRIM_SPEED = 15.0  # m/s, the speed of the reference prompt in #7
TRIM_SPEED_TOLERANCE = 0.02  # m/s, from the solver's control tolerance 1e-3 and dV/dc of about 5 m/s
TRIM_CONTROL_AT_15 = 0.4673  # measured with flow5.trim on bracket (-1, 1)
TRIM_CONTROL_TOLERANCE = 1e-3
PULSE = [[0.0, 0.0], [0.2, 1.0], [0.8, 1.0], [1.0, 0.0]]
DURATION, DT = 2.0, 0.01
ROUNDTRIP_TOLERANCE = 2e-5  # a .fl5 reload shifts CL by up to 1.7e-5, Cm by 1.3e-5 (alpha -4..12, delta -10..10, #31)

FOILS = [
    {"name": ROOT_FOIL, "naca": "0010", "panels": 200, "repanel": {"panels": 150, "bunching": FOIL_BUNCHING}},
    {
        "name": ELEVON_FOIL,
        "naca": "0010",
        "panels": 200,
        "repanel": {"panels": 150, "bunching": FOIL_BUNCHING},
        "te_flap_hinge": {"x_hinge": ELEVON_HINGE[0], "y_hinge": ELEVON_HINGE[1]},
    },
]
WING = {
    "name": "Main wing",
    "structural_mass": 0.40,
    "sections": [
        {"y": 0.0, "chord": 0.30, "foil": ROOT_FOIL, "nx": NX_PANELS, "ny": 7},
        {"y": 0.4, "chord": 0.24, "offset": 0.18, "twist": -1.0, "foil": ELEVON_FOIL, "nx": NX_PANELS, "ny": 13},
        {"y": 1.0, "chord": 0.15, "offset": 0.45, "twist": -4.0, "foil": ELEVON_FOIL, "nx": NX_PANELS, "ny": 13},
    ],
}
PAYLOAD = {"mass": 0.45, "position": [0.21, 0.0, 0.0], "tag": "Payload"}
REFERENCE_COLUMNS = (("cl", "CL"), ("cm", "Cm"), (HINGE_LEFT, "HM_left"), (HINGE_RIGHT, "HM_right"))
T1_AT_15 = {"name": "T1 15 m/s", "velocity": 15.0}
MAX_CREATE_POLAR_CHARS = 4000  # create_polar in tools/list, 2.8k after #36 (16.4k with the full polar schema)
PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"
PLOT_WIDTH_PX = 640  # 6.4 in at 100 dpi
SWEEP_ALPHAS = [0.0, SWEEP_ALPHA]


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"


@pytest.fixture
def workspace(tmp_path: Path) -> Workspace:
    """FlyingWingFlaps plane with an inviscid T1 polar at both elevons -5 deg, saved as a project."""
    make_flying_wing()
    plane = build_flying_wing(PLANE)
    flying_wing_polar(plane, T1_POLAR).set_flap_angles(0, [ELEVON_ANGLE, ELEVON_ANGLE])
    flow5.save_project(str(tmp_path / PROJECT))
    flow5.reset()
    return Workspace(tmp_path)


async def call(client: Client, tool: str, **arguments: object) -> dict:
    result = await client.call_tool(tool, arguments)
    assert not result.is_error, text_of(result)
    return json.loads(text_of(result))


async def call_error(client: Client, tool: str, **arguments: object) -> str:
    result = await client.call_tool(tool, arguments)
    assert result.is_error
    return text_of(result)


def text_of(result: CallToolResult) -> str:
    return "".join(block.text for block in result.content if block.type == "text")


async def resource_text(client: Client, uri: str) -> str:
    contents = (await client.read_resource(uri)).contents[0]
    assert isinstance(contents, TextResourceContents)
    return contents.text


def summary_columns(summary: dict) -> dict[str, list]:
    return {column: [row[k] for row in summary["rows"]] for k, column in enumerate(summary["columns"])}


def assert_matches_cpp(table: dict[str, list], reference: list[dict[str, str]], extra_tolerance: float = 0.0) -> None:
    """CL, Cm and both hinge moments per row within the rounding of the C++ output (+ extra_tolerance)."""
    for column, key in REFERENCE_COLUMNS:
        expected = [float(row[key]) for row in reference]
        tolerances = [printed_tolerance(row[key]) + extra_tolerance for row in reference]
        assert all(abs(a - b) <= t for a, b, t in zip(table[column], expected, tolerances, strict=True)), column


def cpp_rows(column: str, value: float) -> list[dict[str, str]]:
    return [row for row in read_csv(REFERENCE / "flying_wing_elevons_t1.csv") if float(row[column]) == value]


async def build_reference_plane(client: Client) -> dict:
    for foil in FOILS:
        await call(client, "create_foil", foil=foil)
    return await call(client, "build_plane", plane={"name": PLANE, "wings": [WING], "point_masses": [PAYLOAD]})


async def sweep_elevons_of_project(client: Client, alphas: list[float], **options: object) -> dict:
    """Load the project and sweep both elevons over ELEVON_ANGLES on a T1 polar at 15 m/s."""
    await call(client, "load_file", path=PROJECT)
    base = await call(client, "create_polar", plane=PLANE, polar_type="fixed_speed", polar=T1_AT_15)
    return await call(
        client,
        "sweep_flaps",
        polar=base["polar"],
        deflections=ELEVON_ANGLES,
        values=alphas,
        gains=BOTH_ELEVONS,
        **options,
    )


async def test_tools_are_described(workspace: Workspace) -> None:
    async with Client(create_server(workspace)) as client:
        tools = (await client.list_tools()).tools
    names = {tool.name for tool in tools}
    assert {"create_foil", "build_plane", "sweep_flaps", "trim", "time_response", "get_results"} <= names
    assert all(tool.description for tool in tools)


async def test_build_plane_takes_a_nurbs_fuselage(workspace: Workspace) -> None:
    """#22: the plane case of build_plane carries an optional fuselage; its mass adds to the plane."""
    fuse = planerun4_fuse_data()
    wing_mass = 0.40
    async with Client(create_server(workspace)) as client:
        for foil in FOILS:
            await call(client, "create_foil", foil=foil)
        plane = await call(client, "build_plane", plane={"name": PLANE, "wings": [WING], "fuse": fuse})

    assert WING["structural_mass"] == wing_mass
    assert plane["mass_kg"] == pytest.approx(wing_mass + PLANERUN4_FUSE.structural_mass)


async def test_reference_case_without_files(workspace: Workspace) -> None:
    """Acceptance of #7: build the flying wing, sweep the elevons, trim at 15 m/s, all through tools."""
    async with Client(create_server(workspace)) as client:
        plane = await build_reference_plane(client)
        base = await call(client, "create_polar", plane=PLANE, polar_type="fixed_speed", polar=T1_AT_15)
        sweep = await call(
            client,
            "sweep_flaps",
            polar=base["polar"],
            deflections=ELEVON_ANGLES,
            values=[SWEEP_ALPHA],
            gains=BOTH_ELEVONS,
        )
        columns = ["deflection", "cl", "cm", HINGE_LEFT, HINGE_RIGHT]
        details = await call(client, "get_results", result_id=sweep["result_id"], columns=columns)
        trim = await call(client, "trim", plane=PLANE, quantity="velocity", value=TRIM_SPEED, flap_gains=BOTH_ELEVONS)

    assert [flap["name"] for flap in plane["flaps"]] == [LEFT, RIGHT]
    assert sweep["deflections_run"] == ELEVON_ANGLES and sweep["incomplete"] is None
    table = summary_columns(details["summary"])
    reference = cpp_rows("alpha", SWEEP_ALPHA)
    assert table["deflection"] == [float(row["delta"]) for row in reference]
    assert_matches_cpp(table, reference)
    assert trim["trim"]["velocity"] == pytest.approx(TRIM_SPEED, abs=TRIM_SPEED_TOLERANCE)
    assert trim["trim"]["control"] == pytest.approx(TRIM_CONTROL_AT_15, abs=TRIM_CONTROL_TOLERANCE)


async def test_flap_sweep_point_matches_cpp(workspace: Workspace) -> None:
    async with Client(create_server(workspace)) as client:
        loaded = await call(client, "load_file", path=PROJECT)
        assert loaded["polars"] == [T1_ID]
        run = await call(client, "run_polar", polar=T1_ID, values=FLYING_WING_ALPHAS)
        assert run["rows"] == len(FLYING_WING_ALPHAS) and run["incomplete"] is None
        columns = ["alpha", "cl", "cm", HINGE_LEFT, HINGE_RIGHT]
        details = await call(client, "get_results", result_id=run["result_id"], columns=columns)
        rows = summary_columns(details["summary"])

    reference = cpp_rows("delta", ELEVON_ANGLE)
    assert rows["alpha"] == [float(row["alpha"]) for row in reference]
    assert_matches_cpp(rows, reference, ROUNDTRIP_TOLERANCE)


async def test_failed_points_come_with_the_core_log_lines(workspace: Workspace) -> None:
    async with Client(create_server(workspace)) as client:
        await build_reference_plane(client)
        t7 = {"name": "T7", "flap_gains": BOTH_ELEVONS}
        polar = await call(client, "create_polar", plane=PLANE, polar_type="stability", polar=t7)
        run = await call(client, "run_polar", polar=polar["polar"], values=[-3.0, 5.0])

    assert run["failed_in_core"] == 1
    assert "Unsuccessful attempt to trim the model for control position = 5.00 - skipping." in run["core_warnings"]


async def test_set_flaps_creates_a_variant(workspace: Workspace) -> None:
    async with Client(create_server(workspace)) as client:
        await build_reference_plane(client)
        flaps = {LEFT: -5.0, RIGHT: -5.0}
        t1 = {**T1_AT_15, "flaps": flaps}
        base = await call(client, "create_polar", plane=PLANE, polar_type="fixed_speed", polar=t1)
        variant = await call(client, "set_flaps", polar=base["polar"], flaps={LEFT: 5.0, RIGHT: 5.0})
        runs = [
            await call(client, "run_polar", polar=p, values=[SWEEP_ALPHA]) for p in (base["polar"], variant["polar"])
        ]

    assert variant["polar"] != base["polar"]
    cm = [summary_columns(run["summary"])["cm"][0] for run in runs]
    assert cm[0] == pytest.approx(0.0572, abs=1e-4) and cm[1] == pytest.approx(-0.0659, abs=1e-4)


async def test_trim_reference_prompt_at_15_m_s(workspace: Workspace) -> None:
    reported: list[float] = []

    async def on_progress(progress: float, total: float | None, message: str | None) -> None:
        reported.append(progress)

    async with Client(create_server(workspace)) as client:
        await call(client, "load_file", path=PROJECT)
        arguments = {"plane": PLANE, "quantity": "velocity", "value": TRIM_SPEED, "flap_gains": BOTH_ELEVONS}
        result = await client.call_tool("trim", {**arguments, "mixes": ROLL_MIX}, progress_callback=on_progress)
        assert not result.is_error, text_of(result)
        trim = json.loads(text_of(result))["trim"]

    assert trim["velocity"] == pytest.approx(TRIM_SPEED, abs=TRIM_SPEED_TOLERANCE)
    assert trim["control"] == pytest.approx(TRIM_CONTROL_AT_15, abs=TRIM_CONTROL_TOLERANCE)
    assert trim["flaps"] == {LEFT: trim["control"], RIGHT: trim["control"]}
    assert trim["controls"] == ["control", "roll"]
    assert reported and reported == sorted(reported)


async def test_unreachable_trim_lists_reachable_values(workspace: Workspace) -> None:
    async with Client(create_server(workspace)) as client:
        await call(client, "load_file", path=PROJECT)
        message = await call_error(
            client, "trim", plane=PLANE, quantity="cl", value=5.0, flap_gains=BOTH_ELEVONS, scan=[-2.0, 0.0, 2.0]
        )
    assert "not reached" in message and "cl at control -2: 0.38" in message and "no trim at control" in message


async def test_time_response_after_trim(workspace: Workspace) -> None:
    async with Client(create_server(workspace)) as client:
        await call(client, "load_file", path=PROJECT)
        trimmed = await call(
            client, "trim", plane=PLANE, quantity="velocity", value=10.0, flap_gains=BOTH_ELEVONS, bracket=[-2.0, 0.0]
        )
        response = await call(
            client,
            "time_response",
            trim_result=trimmed["result_id"],
            kind="forced",
            inputs={"control": PULSE},
            duration=DURATION,
            dt=DT,
        )
    assert response["rows"] == round(DURATION / DT) + 1
    assert response["columns"] == ["time", "u", "w", "q", "theta"]
    q_min, q_max = response["summary"]["ranges"]["q"]
    assert q_max > 0.0 > q_min


async def test_file_errors(workspace: Workspace) -> None:
    async with Client(create_server(workspace)) as client:
        assert "outside the workspace" in await call_error(client, "load_file", path="../elsewhere.fl5")
        assert "outside the workspace" in await call_error(
            client, "create_foil", foil={"name": "f", "dat": "/etc/passwd"}
        )
        await call(client, "load_file", path=PROJECT)
        (workspace.root / "broken.fl5").write_bytes(b"not a project")
        await call_error(client, "load_file", path="broken.fl5")
        assert (await call(client, "list_session"))["planes"] == []


async def test_invalid_arguments_tell_how_to_correct_the_call(workspace: Workspace) -> None:
    async with Client(create_server(workspace)) as client:
        await call(client, "load_file", path=PROJECT)
        assert f"known polars: {T1_ID}" in await call_error(client, "run_polar", polar="nope", values=[0.0])
        assert "give 'values'" in await call_error(client, "run_polar", polar=T1_ID, points=[[0.0, 0.0, 10.0]])
        assert LEFT in await call_error(client, "trim", plane=PLANE, quantity="cl", value=0.3, flap_gains={})
        assert "from a file" in await call_error(client, "set_flaps", polar=T1_ID, flaps={LEFT: 1.0})
        unknown_foil = {
            "name": "w",
            "sections": [{"y": 0.0, "chord": 0.3, "foil": "nope"}, {"y": 1.0, "chord": 0.2, "foil": "nope"}],
        }
        assert "unknown foil 'nope'" in await call_error(
            client, "build_plane", plane={"name": "p", "wings": [unknown_foil]}
        )
        run = await call(client, "run_polar", polar=T1_ID, values=[0.0])
        assert "unknown column" in await call_error(client, "get_results", result_id=run["result_id"], columns=["x"])


async def test_time_limit_keeps_computed_points(workspace: Workspace) -> None:
    async with Client(create_server(workspace)) as client:
        await call(client, "load_file", path=PROJECT)
        run = await call(client, "run_polar", polar=T1_ID, values=[0.0, 2.0], timeout_s=1e-9)
    assert run["incomplete"] == "timeout" and run["rows"] == 0


async def test_sweep_time_limit_stops_between_deflections(workspace: Workspace) -> None:
    async with Client(create_server(workspace)) as client:
        sweep = await sweep_elevons_of_project(client, [SWEEP_ALPHA], timeout_s=1e-9)
    assert sweep["incomplete"] == "timeout"
    assert sweep["deflections_run"] == ELEVON_ANGLES[:1] and sweep["skipped"] == ELEVON_ANGLES[1:]


async def test_results_as_resources_and_exported_files(workspace: Workspace) -> None:
    async with Client(create_server(workspace)) as client:
        await call(client, "load_file", path=PROJECT)
        run = await call(client, "run_polar", polar=T1_ID, values=FLYING_WING_ALPHAS)
        csv_uri, json_uri = run["resources"][:2]
        csv_text = await resource_text(client, csv_uri)
        document = json.loads(await resource_text(client, json_uri))
        await call(client, "export", kind="result_csv", path="polar.csv", object_id=run["result_id"])
        await call(client, "export", kind="plane_xml", path="plane.xml", object_id=PLANE)
        await call(client, "export", kind="project", path="copy.fl5")
        reloaded = await call(client, "load_file", path="copy.fl5")
        refused = await call_error(client, "export", kind="project", path="../copy.fl5")

    assert csv_uri == f"flow5://results/{run['result_id']}.csv"
    assert csv_text.splitlines()[0].startswith("alpha,") and len(csv_text.splitlines()) == len(FLYING_WING_ALPHAS) + 1
    assert [row["alpha"] for row in document["rows"]] == FLYING_WING_ALPHAS
    assert (workspace.root / "polar.csv").read_text(encoding="utf-8") == csv_text
    assert (workspace.root / "plane.xml").is_file() and (workspace.root / f"{ELEVON_FOIL}.dat").is_file()
    assert reloaded["polars"] == [T1_ID] and "outside the workspace" in refused


async def test_plane_exported_as_case_with_its_polars_and_foils(workspace: Workspace) -> None:
    (workspace.root / CASE_FOLDER).mkdir()
    async with Client(create_server(workspace)) as client:
        await call(client, "load_file", path=PROJECT)
        await call(client, "export", kind="case", path=f"{CASE_FOLDER}/plane.json", object_id=PLANE)

    exported = case.load_case(workspace.root / CASE_FOLDER / "plane.json")
    assert exported.plane is not None and exported.plane.name == PLANE
    assert [polar.name for polar in exported.polars] == [T1_POLAR]
    assert {foil.name for foil in exported.foils} == {ROOT_FOIL, ELEVON_FOIL}


async def test_plane_export_refuses_foil_files_linked_out_of_the_workspace(workspace: Workspace) -> None:
    outside = workspace.root.parent / "outside.dat"
    outside.write_text("keep", encoding="utf-8")
    (workspace.root / f"{ROOT_FOIL}.dat").symlink_to(outside)
    async with Client(create_server(workspace)) as client:
        await call(client, "load_file", path=PROJECT)
        refused = await call_error(client, "export", kind="plane_xml", path="plane.xml", object_id=PLANE)
        wrong_suffix = await call_error(client, "export", kind="project", path="copy.xml")

    assert "outside the workspace" in refused and outside.read_text(encoding="utf-8") == "keep"
    assert not (workspace.root / "plane.xml").exists() and ".fl5" in wrong_suffix


class SilentContext:
    async def report_progress(self, progress: float, total: float | None = None, message: str | None = None) -> None:
        return None


async def test_cancellation_finishes_the_running_step_and_skips_the_rest() -> None:
    finished: list[int] = []
    run = ChunkedRun(SilentContext(), total=2, timeout_s=math.inf)  # type: ignore[arg-type]

    def slow_step() -> None:
        time.sleep(0.2)
        finished.append(1)

    with anyio.move_on_after(0.05) as scope:
        await run.step(slow_step, "first")
        await run.step(slow_step, "second")
    assert scope.cancelled_caught and finished == [1]


def png_size(data: bytes) -> tuple[int, int]:
    assert data.startswith(PNG_SIGNATURE)
    return struct.unpack(">II", data[16:24])


def plot_size(result: CallToolResult) -> tuple[int, int]:
    """Pixel size of the single PNG image a plot_result call returns."""
    image = result.content[0]
    assert not result.is_error and isinstance(image, ImageContent) and image.mime_type == "image/png"
    return png_size(base64.b64decode(image.data))


async def test_flap_sweep_cm_plot_without_display(workspace: Workspace) -> None:
    """Acceptance of #29: Cm over the elevon deflection of the flying wing as an image, rendered with Agg."""
    async with Client(create_server(workspace)) as client:
        sweep = await sweep_elevons_of_project(client, SWEEP_ALPHAS)
        plotted = await client.call_tool("plot_result", {"result_id": sweep["result_id"]})
        resource = (await client.read_resource(sweep["resources"][2])).contents[0]
        hinge_plot = await client.call_tool("plot_result", {"result_id": sweep["result_id"], "y": [HINGE_LEFT, "cl"]})

    assert sweep["resources"][2] == f"flow5://results/{sweep['result_id']}.png"
    width, height = plot_size(plotted)
    assert width == PLOT_WIDTH_PX and plot_size(hinge_plot)[1] > height
    assert isinstance(resource, BlobResourceContents) and resource.mime_type == "image/png"
    assert png_size(base64.b64decode(resource.blob)) == (width, height)
    assert "matplotlib.pyplot" not in sys.modules


def test_default_plot_of_a_flap_sweep_is_cm_over_deflection_per_alpha() -> None:
    table: Table = {"deflection": [-1.0, 1.0, -1.0, 1.0], "alpha": [0.0, 0.0, 4.0, 4.0], "cl": [0.1] * 4, "cm": [0.0] * 4}
    sweep = StoredResult("r1", "flap sweep", "P/T1", table)
    response = StoredResult("r2", "time response", "r1", {"time": [0.0, 0.1], "u": [0.0, 0.1], "q": [0.0, 0.0]})
    plotter = ResultPlotter()

    assert plotter.default_axes(sweep) == PlotAxes("deflection", ("cm",), "alpha")
    assert plotter.axes(sweep, "alpha", ["cl"], None) == PlotAxes("alpha", ("cl",), None)
    assert plotter.default_axes(response) == PlotAxes("time", ("u", "q"), None)
    many_alphas = StoredResult("r3", "polar run", "P/T1", {"alpha": [float(a) for a in range(13)], "cl": [0.1] * 13})
    with pytest.raises(ValueError, match="more than 12 values"):
        plotter.axes(many_alphas, "cl", ["cl"], "alpha")


async def test_plot_errors_name_the_columns(workspace: Workspace) -> None:
    async with Client(create_server(workspace)) as client:
        await call(client, "load_file", path=PROJECT)
        run = await call(client, "run_polar", polar=T1_ID, values=[0.0])
        unknown = await call_error(client, "plot_result", result_id=run["result_id"], y=["lift"])
        missing = await call_error(client, "plot_result", result_id="r99")

    assert "unknown column 'lift'" in unknown and "alpha, beta" in unknown
    assert "unknown result 'r99'" in missing


async def test_server_runs_without_matplotlib(workspace: Workspace, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(server, "plotting_available", lambda: False)
    monkeypatch.setattr(result_documents, "plotting_available", lambda: False)
    async with Client(create_server(workspace)) as client:
        names = {tool.name for tool in (await client.list_tools()).tools}
        await call(client, "load_file", path=PROJECT)
        run = await call(client, "run_polar", polar=T1_ID, values=[0.0])

    assert "plot_result" not in names and "get_results" in names
    assert [uri.rsplit(".", 1)[1] for uri in run["resources"]] == ["csv", "json"]


async def test_create_polar_schema_names_every_type_and_field(workspace: Workspace) -> None:
    """#36: the tool schema lists polar types and fields compactly; the full schema of a type is a resource."""
    async with Client(create_server(workspace)) as client:
        tool = next(tool for tool in (await client.list_tools()).tools if tool.name == "create_polar")
        fixed_speed = json.loads(await resource_text(client, "flow5://schemas/polar/fixed_speed"))
        with pytest.raises(MCPError, match="unknown polar type 'fast'"):
            await client.read_resource("flow5://schemas/polar/fast")

    listed = tool.model_dump(by_alias=True, exclude_none=True, mode="json")
    properties = listed["inputSchema"]["properties"]
    fields = {f.name for cls in case.POLAR_CASES.values() for f in dataclasses.fields(cls)}
    assert len(json.dumps(listed)) < MAX_CREATE_POLAR_CHARS
    assert properties["polar_type"]["enum"] == list(case.POLAR_CASES)
    assert all(name in properties["polar"]["description"] for name in fields | set(case.POLAR_CASES))
    assert "velocity" in fixed_speed["required"] and fixed_speed["additionalProperties"] is False


async def test_polar_errors_name_the_field(workspace: Workspace) -> None:
    async with Client(create_server(workspace)) as client:
        await build_reference_plane(client)
        errors = [
            await call_error(client, "create_polar", plane=PLANE, polar_type=kind, polar=fields)
            for kind, fields in (
                ("fixed_speed", {"name": "T1"}),
                ("fixed_speed", {**T1_AT_15, "speed": 3.0}),
                ("glide", {"name": "T3", "method": "panels"}),
                ("fixed_speed", {**T1_AT_15, "type": "glide"}),
                ("fast", T1_AT_15),
            )
        ]
        typed = {**T1_AT_15, "type": "fixed_speed"}
        created = await call(client, "create_polar", plane=PLANE, polar_type="fixed_speed", polar=typed)

    missing, unknown, bad_enum, contradicting, bad_type = errors
    assert missing.endswith("polar.velocity: Field required")
    assert "polar.speed:" in unknown and missing.count("polar.") == 1
    assert "polar.method: Input should be 'vlm1'" in bad_enum
    assert "polar.type: 'glide' contradicts polar_type 'fixed_speed'" in contradicting
    assert "polar_type must be one of fixed_speed, fixed_lift" in bad_type
    assert created["polar"] == f"{PLANE}/{T1_AT_15['name']}"
