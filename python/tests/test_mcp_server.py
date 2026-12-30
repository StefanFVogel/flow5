"""MCP server (#7): the tools over an in-memory client, at the FlyingWingFlaps reference case."""

import json
import math
import time
from pathlib import Path

import anyio
import pytest
from mcp.client import Client
from mcp_types import CallToolResult
from test_analysis import LEFT, RIGHT, printed_tolerance
from test_geometry import build_flying_wing
from test_plane_run import FLYING_WING_ALPHAS, REFERENCE, flying_wing_polar, make_flying_wing, read_csv

import flow5
from flow5.mcp_server import create_server
from flow5.mcp_server.chunked_run import ChunkedRun
from flow5.mcp_server.workspace import Workspace

pytestmark = pytest.mark.anyio

PLANE = "Flying wing"
T1_POLAR = "T1 elevons -5"
T1_ID = f"{PLANE}/{T1_POLAR}"
ELEVON_ANGLE = -5.0
PROJECT = "flying_wing.fl5"
BOTH_ELEVONS = {LEFT: 1.0, RIGHT: 1.0}
ROLL_MIX = {"roll": {LEFT: 1.0, RIGHT: -1.0}}
TRIM_SPEED = 15.0  # m/s, the speed of the reference prompt in #7
TRIM_SPEED_TOLERANCE = 0.02  # m/s, from the solver's control tolerance 1e-3 and dV/dc of about 5 m/s
TRIM_CONTROL_AT_15 = 0.4673  # measured with flow5.trim on bracket (-1, 1)
TRIM_CONTROL_TOLERANCE = 1e-3
PULSE = [[0.0, 0.0], [0.2, 1.0], [0.8, 1.0], [1.0, 0.0]]
DURATION, DT = 2.0, 0.01
ROUNDTRIP_TOLERANCE = 2e-5  # the .fl5 roundtrip shifts CL by up to 1.2e-5 (alpha = -2 deg, measured)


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


async def test_tools_are_described(workspace: Workspace) -> None:
    async with Client(create_server(workspace)) as client:
        tools = (await client.list_tools()).tools
    names = {tool.name for tool in tools}
    assert {"load_file", "run_polar", "trim", "time_response", "get_results"} <= names
    assert all(tool.description for tool in tools)


async def test_flap_sweep_point_matches_cpp(workspace: Workspace) -> None:
    async with Client(create_server(workspace)) as client:
        loaded = await call(client, "load_file", path=PROJECT)
        assert loaded["polars"] == [T1_ID]
        run = await call(client, "run_polar", polar=T1_ID, values=FLYING_WING_ALPHAS)
        assert run["rows"] == len(FLYING_WING_ALPHAS) and run["incomplete"] is None
        columns = ["alpha", "cl", "cm", f"hinge_moment {LEFT}", f"hinge_moment {RIGHT}"]
        rows = (await call(client, "get_results", result_id=run["result_id"], columns=columns))["table"]

    rows_of_cpp = read_csv(REFERENCE / "flying_wing_elevons_t1.csv")
    reference = [row for row in rows_of_cpp if float(row["delta"]) == ELEVON_ANGLE]
    for i, row in enumerate(reference):
        assert rows["alpha"][i] == float(row["alpha"])
        for column, key in (("cl", "CL"), ("cm", "Cm"), (columns[3], "HM_left"), (columns[4], "HM_right")):
            tolerance = printed_tolerance(row[key]) + ROUNDTRIP_TOLERANCE
            assert rows[column][i] == pytest.approx(float(row[key]), abs=tolerance), column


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

    assert trim["velocity_m_s"] == pytest.approx(TRIM_SPEED, abs=TRIM_SPEED_TOLERANCE)
    assert trim["control"] == pytest.approx(TRIM_CONTROL_AT_15, abs=TRIM_CONTROL_TOLERANCE)
    assert trim["flaps_deg"] == {LEFT: trim["control"], RIGHT: trim["control"]}
    assert trim["controls"] == ["control", "roll"]
    assert reported and reported == sorted(reported)


async def test_unreachable_trim_lists_reachable_values(workspace: Workspace) -> None:
    async with Client(create_server(workspace)) as client:
        await call(client, "load_file", path=PROJECT)
        message = await call_error(
            client,
            "trim",
            plane=PLANE,
            quantity="cl",
            value=5.0,
            flap_gains=BOTH_ELEVONS,
            scan=[-2.0, 0.0, 2.0],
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
    assert set(response["states"]) == {"u", "w", "q", "theta"}
    assert response["states"]["q"]["max"] > 0.0 > response["states"]["q"]["min"]


async def test_errors_tell_how_to_correct_the_call(workspace: Workspace) -> None:
    async with Client(create_server(workspace)) as client:
        assert "outside the workspace" in await call_error(client, "load_file", path="../elsewhere.fl5")
        await call(client, "load_file", path=PROJECT)
        (workspace.root / "broken.fl5").write_bytes(b"not a project")
        await call_error(client, "load_file", path="broken.fl5")
        assert (await call(client, "list_session"))["planes"] == []
        await call(client, "load_file", path=PROJECT)
        assert f"known polars: {T1_ID}" in await call_error(client, "run_polar", polar="nope", values=[0.0])
        assert "give 'values'" in await call_error(client, "run_polar", polar=T1_ID, points=[[0.0, 0.0, 10.0]])
        assert LEFT in await call_error(client, "trim", plane=PLANE, quantity="cl", value=0.3, flap_gains={})
        run = await call(client, "run_polar", polar=T1_ID, values=[0.0])
        assert "unknown columns" in await call_error(client, "get_results", result_id=run["result_id"], columns=["x"])


async def test_time_limit_keeps_computed_points(workspace: Workspace) -> None:
    async with Client(create_server(workspace)) as client:
        await call(client, "load_file", path=PROJECT)
        run = await call(client, "run_polar", polar=T1_ID, values=[0.0, 2.0], timeout_s=1e-9)
    assert run["incomplete"] == "timeout" and run["rows"] == 0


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
