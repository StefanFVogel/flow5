"""Tool logic of the MCP server: polar runs, flap sweeps, trimming, time responses and results of one session."""

import os
import warnings
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from functools import partial
from typing import Literal

from mcp.server.mcpserver import Context

import flow5
from flow5 import FlightState, Mix, Plane, PlaneOpp, PlanePolar, TrimSolver
from flow5.analysis import FlapKey, PlaneResults
from flow5.case import MixCase, sweep_spec
from flow5.flap_sweep import FlapSweep
from flow5.mcp_server.chunked_run import ChunkedRun, StepCallback, chunks
from flow5.mcp_server.result_documents import result_uris
from flow5.mcp_server.session import Flow5Session, StoredResult, polar_id_of
from flow5.mcp_server.trim_search import REFINE_LEVELS, REFINE_STEPS, TrimScan
from flow5.serialize import (
    DEFLECTION_COLUMN,
    HINGE_MOMENT_PREFIX,
    Table,
    TableSummary,
    flight_state_to_dict,
    results_table,
    summarize,
    sweep_table,
    time_response_to_dict,
)

MAX_THREADS = os.cpu_count() or 1
PROGRESS_STEPS = 10
MAX_CORE_WARNINGS = 20  # distinct log lines; one line per failed point keeps tool results short
CONTROL_MIX = "control"
TRIM_POLAR_PREFIX = "trim"
SWEEP_POLAR_PREFIX = "flap sweep"
DETAIL_DIGITS = 6
TYPE_POINTS = 8
MAX_RESPONSE_STEPS = 100_000

TrimQuantity = Literal["velocity", "cl", "alpha"]
ResponseKind = Literal["forced", "initial", "modal"]
Point = tuple[float, float, float]

TARGETS: dict[str, type[flow5.Velocity] | type[flow5.Lift] | type[flow5.Alpha]] = {
    "velocity": flow5.Velocity,
    "cl": flow5.Lift,
    "alpha": flow5.Alpha,
}
SUMMARY_COLUMNS: dict[int, tuple[str, ...]] = {
    1: ("alpha", "cl", "cd", "cm"),
    2: ("alpha", "velocity", "cl", "cd", "cm"),
    3: ("alpha", "velocity", "cl", "cd", "cm"),
    4: ("velocity", "cl", "cd", "cm"),
    5: ("beta", "cy", "croll", "cn"),
    6: ("ctrl", "alpha", "velocity", "cl", "cm"),
    7: ("ctrl", "alpha", "velocity", "cl", "cm"),
    8: ("alpha", "beta", "velocity", "cl", "cd", "cm"),
}
SWEEP_VARIABLES: dict[type, str] = {
    flow5.FixedSpeedPolar: "alpha",
    flow5.FixedLiftPolar: "alpha",
    flow5.GlidePolar: "alpha",
    flow5.FixedAlphaPolar: "velocity",
    flow5.SideslipPolar: "beta",
}
TRIM_SCAN_COLUMNS = ("ctrl", "alpha", "velocity", "cl", "cm")


@dataclass(frozen=True)
class TrimRequest:
    """Inputs of the ``trim`` tool; see its description in ``server.py``."""

    plane: str
    quantity: TrimQuantity
    value: float
    flap_gains: Mapping[str, float]
    mixes: Mapping[str, Mapping[str, float]]
    bracket: tuple[float, float] | None
    scan: Sequence[float]
    method: flow5.AnalysisMethod
    timeout_s: float


@dataclass(frozen=True)
class SweepRequest:
    """Inputs of the ``sweep_flaps`` tool; see its description in ``server.py``."""

    polar: str
    deflections: Sequence[float]
    values: Sequence[float]
    gains: str | Mapping[str, float]
    timeout_s: float


@dataclass(frozen=True)
class ResponseRequest:
    """Inputs of the ``time_response`` tool; see its description in ``server.py``."""

    trim_result: str
    kind: ResponseKind
    inputs: Mapping[str, Sequence[tuple[float, float]]]
    initial_state: tuple[float, float, float, float] | None
    mode: int | None
    duration: float
    dt: float
    longitudinal: bool


class AnalysisService:
    """Runs analyses for the tools and keeps their results in the session.

    Every public coroutine expects the caller to hold ``session.lock``. Expected problems with the
    inputs raise ``ValueError`` with a message that tells the client how to correct the call.
    """

    def __init__(self, session: Flow5Session) -> None:
        self._session = session

    async def run_polar(
        self,
        context: Context,
        polar_id: str,
        values: Sequence[float],
        points: Sequence[Point],
        timeout_s: float,
    ) -> dict[str, object]:
        """Run a polar over its running variable (types 1-7) or at (alpha, beta, V) points (type 8)."""
        polar = self._session.polar(polar_id)
        plane = self._session.plane(polar.plane_name)
        steps = _run_steps(plane, polar, values, points)
        run = ChunkedRun(context, len(steps), timeout_s)
        computed: list[PlaneOpp] = []
        log_issues: dict[str, None] = {}
        attempted = 0
        for count, work in steps:
            chunk = await run.step(work, f"{polar_id}: {count} points")
            if chunk is None:
                break
            computed.extend(chunk.points)
            log_issues.update(dict.fromkeys(chunk.log_issues))
            attempted += count
        table = results_table(PlaneResults(tuple(computed)), _flap_names(plane))
        stored = self._session.store("polar run", polar_id, table, run.stopped)
        return {
            **_result_header(stored),
            "requested": len(values) + len(points),
            "failed_in_core": attempted - len(computed),
            "core_warnings": list(log_issues)[:MAX_CORE_WARNINGS],
            "summary": summarize(table, SUMMARY_COLUMNS[polar.type]),
        }

    async def sweep_flaps(self, context: Context, request: SweepRequest) -> dict[str, object]:
        """One fixed-flap polar per deflection, each run over the same values (``flow5.sweep_flaps``)."""
        description = self._session.polar_description(request.polar)
        plane = self._session.plane(self._session.polar(request.polar).plane_name)
        spec = sweep_spec(description.case, description.mixes)
        gains = _sweep_gains(request.gains, description.mixes)
        prefix = self._session.unique_polar_name(plane, SWEEP_POLAR_PREFIX)
        run = ChunkedRun(context, len(request.deflections), request.timeout_s)
        sweep = await run.steps(partial(_sweep, plane, spec, request, gains, prefix), "flap sweep")
        names = _flap_names(plane)
        table = sweep_table(sweep, names)
        stored = self._session.store("flap sweep", request.polar, table, run.stopped)
        columns = [DEFLECTION_COLUMN, SWEEP_VARIABLES[type(spec)], "cl", "cd", "cm"]
        return {
            **_result_header(stored),
            "polar_prefix": prefix,
            "deflections_run": list(sweep.deflections),
            "failed": [{"deflection": f.deflection, "error": f.error} for f in sweep.failed],
            "skipped": list(sweep.skipped),
            "failed_in_core": sweep.missing,
            "summary": summarize(table, [*columns, *_hinge_columns(table)]),
        }

    async def trim(self, context: Context, request: TrimRequest) -> dict[str, object]:
        """Trimmed state of a plane at a target speed, CL or alpha, found over a new type 7 polar."""
        plane = self._session.plane(request.plane)
        polar = self._trim_polar(plane, request)
        target = TARGETS[request.quantity](request.value)
        steps = len(request.scan) + REFINE_LEVELS * (REFINE_STEPS - 1) + 1
        run = ChunkedRun(context, steps, request.timeout_s)
        solver = TrimSolver(plane, polar, MAX_THREADS)
        scan = TrimScan(solver, target, run)
        bracket = request.bracket or await scan.bracket(sorted(request.scan))
        if bracket is None and not run.stopped:
            reachable = scan.reachable_summary(request.quantity)
            raise ValueError(f"target {request.quantity} = {request.value:g} not reached; {reachable}")
        state = None if bracket is None else await run.step(lambda: solver.solve(target, bracket), "trim solve")
        stored = self._session.store("trim", polar_id_of(polar), _scan_table(scan, state), run.stopped, state)
        return {**_result_header(stored), "polar": stored.source, "trim": _state_summary(state)}

    async def time_response(self, request: ResponseRequest) -> dict[str, object]:
        """Time response about a trimmed state from ``trim`` (SI units, rad)."""
        stored = self._session.result(request.trim_result)
        if stored.state is None:
            raise ValueError(f"result {request.trim_result!r} is a {stored.kind}, not a trim result")
        if request.duration / request.dt > MAX_RESPONSE_STEPS:
            raise ValueError(f"duration / dt must not exceed {MAX_RESPONSE_STEPS} steps; increase dt")
        table = time_response_to_dict(_response(stored.state, request))["columns"]
        result = self._session.store("time response", request.trim_result, table)
        return {**_result_header(result), "summary": summarize(table)}

    def results(
        self, result_id: str, columns: Sequence[str] | None, first_row: int, max_rows: int
    ) -> dict[str, object]:
        """Rows ``first_row ...`` of a stored result, 6 significant digits."""
        stored = self._session.result(result_id)
        rows = slice(first_row, first_row + max_rows)
        window: Table = {column: values[rows] for column, values in stored.table.items()}
        summary: TableSummary = summarize(window, columns, max(max_rows, 2), DETAIL_DIGITS)
        return {**_result_header(stored), "first_row": first_row, "summary": summary}

    def _trim_polar(self, plane: Plane, request: TrimRequest) -> PlanePolar:
        if not any(request.flap_gains.values()):
            raise ValueError(
                "flap_gains must deflect at least one flap, e.g. {'<flap>': 1.0} per elevon; "
                f"flaps of {plane.name!r}: {', '.join(_flap_names(plane)) or 'none'}"
            )
        control = Mix(CONTROL_MIX, _gains(request.flap_gains))
        mixes = [Mix(name, _gains(gains)) for name, gains in request.mixes.items() if name != CONTROL_MIX]
        spec = flow5.StabilityPolar(method=request.method, flap_gains=control, controls=[control, *mixes])
        polar = flow5.create_polar(plane, spec, self._session.unique_polar_name(plane, TRIM_POLAR_PREFIX))
        self._session.add_polar(polar)
        return polar


def _run_steps(
    plane: Plane, polar: PlanePolar, values: Sequence[float], points: Sequence[Point]
) -> list[tuple[int, Callable[[], PlaneResults]]]:
    if polar.type == TYPE_POINTS:
        _require_run_inputs(polar.type, ("points", points), ("values", values))
        return [(len(c), partial(_quietly, flow5.run_points, plane, polar, c)) for c in chunks(points, PROGRESS_STEPS)]
    _require_run_inputs(polar.type, ("values", values), ("points", points))
    return [(len(c), partial(_quietly, flow5.run, plane, polar, c)) for c in chunks(values, PROGRESS_STEPS)]


def _require_run_inputs(
    polar_type: int, wanted: tuple[str, Sequence[object]], unwanted: tuple[str, Sequence[object]]
) -> None:
    if not wanted[1] or unwanted[1]:
        name, other = wanted[0], unwanted[0]
        raise ValueError(f"a type {polar_type} polar runs over '{name}'; give '{name}' and no '{other}'")


def _quietly[T](
    runner: Callable[[Plane, PlanePolar, Sequence[T], int], PlaneResults],
    plane: Plane,
    polar: PlanePolar,
    inputs: Sequence[T],
) -> PlaneResults:
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", flow5.MissingPointsWarning)
        return runner(plane, polar, inputs, MAX_THREADS)


def _sweep(
    plane: Plane,
    spec: flow5.FixedSpeedPolar | flow5.FixedLiftPolar | flow5.FixedAlphaPolar | flow5.SideslipPolar,
    request: SweepRequest,
    gains: Mix | Mapping[str, float],
    prefix: str,
    on_step: StepCallback,
) -> FlapSweep:
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", flow5.MissingPointsWarning)
        return flow5.sweep_flaps(
            plane, spec, request.deflections, request.values, gains, prefix, MAX_THREADS, on_step=on_step
        )


def _sweep_gains(gains: str | Mapping[str, float], mixes: Sequence[MixCase]) -> Mix | Mapping[str, float]:
    if not isinstance(gains, str):
        return gains
    by_name = {mix.name: mix for mix in mixes}
    if gains not in by_name:
        raise ValueError(f"gains: unknown mix {gains!r}; mixes of the polar: {', '.join(by_name) or 'none'}")
    return Mix(gains, _gains(by_name[gains].gains))


def _gains(gains: Mapping[str, float]) -> dict[FlapKey, float]:
    return {flap: gain for flap, gain in gains.items()}


def _flap_names(plane: Plane) -> list[str]:
    return [flap.name for flap in plane.flaps]


def _hinge_columns(table: Table) -> list[str]:
    return [column for column in table if column.startswith(HINGE_MOMENT_PREFIX)]


def _result_header(stored: StoredResult) -> dict[str, object]:
    return {
        "result_id": stored.result_id,
        "rows": stored.row_count,
        "incomplete": stored.incomplete,
        "columns": list(stored.table),
        "resources": result_uris(stored.result_id),
    }


def _scan_table(scan: TrimScan, state: FlightState | None) -> Table:
    states = [point.state for point in scan.points if point.state is not None]
    if state is not None:
        states.append(state)
    return {column: [float(getattr(s.point, column)) for s in states] for column in TRIM_SCAN_COLUMNS}


def _state_summary(state: FlightState | None) -> dict[str, object] | None:
    if state is None:
        return None
    data = flight_state_to_dict(state)
    stability = data.pop("stability", None)
    if stability is None:
        return dict(data)
    controls = list(state.stability.control_names)
    return {
        **data,
        "eigenvalues": stability["eigenvalues"],
        "neutral_point_x": stability["neutral_point_x"],
        "controls": controls,
    }


def _response(state: FlightState, request: ResponseRequest) -> flow5.TimeResponse:
    if request.kind == "forced":
        return state.forced_response(dict(request.inputs), request.duration, request.dt, request.longitudinal)
    if request.kind == "initial":
        if request.initial_state is None:
            raise ValueError("kind 'initial' needs initial_state (u, w, q, theta) or (v, p, r, phi), SI/rad")
        return state.initial_response(request.initial_state, request.duration, request.dt, request.longitudinal)
    if request.mode is None:
        raise ValueError("kind 'modal' needs mode: 0-3 longitudinal, 4-7 lateral (order of the trim eigenvalues)")
    return state.modal_response(request.mode, request.duration, request.dt)
