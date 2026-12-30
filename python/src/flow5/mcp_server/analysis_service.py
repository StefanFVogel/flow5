"""Tool logic of the MCP server: polar runs, trimming, time responses and results of one session."""

import os
import warnings
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from functools import partial
from typing import Literal

from mcp.server.mcpserver import Context

import flow5
from flow5 import FlightState, Mix, Plane, PlaneOpp, PlanePolar, TrimSolver
from flow5.analysis import FlapKey
from flow5.flight_state import LATERAL_STATES, LONGITUDINAL_STATES
from flow5.mcp_server.chunked_run import ChunkedRun, chunks
from flow5.mcp_server.result_tables import append_rows, compact_table, opp_table, rounded
from flow5.mcp_server.session import Flow5Session, ResultTable, StoredResult, polar_id_of
from flow5.mcp_server.trim_search import REFINE_LEVELS, REFINE_STEPS, TrimScan

MAX_THREADS = os.cpu_count() or 1
PROGRESS_STEPS = 10
CONTROL_MIX = "control"
TRIM_POLAR_PREFIX = "trim"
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
        table: ResultTable = {}
        missing = 0
        for count, work in steps:
            computed = await run.step(work, f"{polar_id}: {count} points")
            if computed is None:
                break
            append_rows(table, opp_table(plane, computed))
            missing += count - len(computed)
        columns = SUMMARY_COLUMNS[polar.type]
        stored = self._session.store("polar run", polar_id, table or opp_table(plane, []), run.stopped)
        return {
            **_result_header(stored),
            "requested": len(values) + len(points),
            "failed_in_core": missing,
            "table": compact_table(stored.table, columns),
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
        table = _scan_table(scan, state)
        stored = self._session.store("trim", polar_id_of(polar), table, run.stopped, state)
        return {**_result_header(stored), "polar": stored.source, "trim": _state_summary(state)}

    async def time_response(self, request: ResponseRequest) -> dict[str, object]:
        """Time response about a trimmed state from ``trim`` (SI units, rad)."""
        stored = self._session.result(request.trim_result)
        if stored.state is None:
            raise ValueError(f"result {request.trim_result!r} is a {stored.kind}, not a trim result")
        if request.duration / request.dt > MAX_RESPONSE_STEPS:
            raise ValueError(f"duration / dt must not exceed {MAX_RESPONSE_STEPS} steps; increase dt")
        response = _response(stored.state, request)
        names = LONGITUDINAL_STATES if response.longitudinal else LATERAL_STATES
        table = {"t": response.time.tolist(), **{name: response[name].tolist() for name in names}}
        result = self._session.store("time response", request.trim_result, table)
        return {
            **_result_header(result),
            "states": {name: _extremes(table[name]) for name in names},
            "table": compact_table(table, ["t", *names]),
        }

    def results(
        self, result_id: str, columns: Sequence[str] | None, first_row: int, max_rows: int
    ) -> dict[str, object]:
        """Rows of a stored result, 6 significant digits."""
        stored = self._session.result(result_id)
        selected = list(columns or stored.table)
        unknown = [column for column in selected if column not in stored.table]
        if unknown:
            raise ValueError(f"unknown columns {unknown}; columns of {result_id}: {', '.join(stored.table)}")
        rows = slice(first_row, first_row + max_rows)
        return {
            **_result_header(stored),
            "first_row": first_row,
            "table": {column: [rounded(v, DETAIL_DIGITS) for v in stored.table[column][rows]] for column in selected},
        }

    def _trim_polar(self, plane: Plane, request: TrimRequest) -> PlanePolar:
        if not any(request.flap_gains.values()):
            raise ValueError(
                "flap_gains must deflect at least one flap, e.g. {'<flap>': 1.0} per elevon; "
                f"flaps of {plane.name!r}: {', '.join(flap.name for flap in plane.flaps) or 'none'}"
            )
        control = Mix(CONTROL_MIX, _gains(request.flap_gains))
        mixes = [Mix(name, _gains(gains)) for name, gains in request.mixes.items() if name != CONTROL_MIX]
        spec = flow5.StabilityPolar(method=request.method, flap_gains=control, controls=[control, *mixes])
        name = self._session.unique_polar_name(plane, TRIM_POLAR_PREFIX)
        polar = flow5.create_polar(plane, spec, name)
        self._session.add_polar(polar)
        return polar


def _run_steps(
    plane: Plane, polar: PlanePolar, values: Sequence[float], points: Sequence[Point]
) -> list[tuple[int, Callable[[], tuple[PlaneOpp, ...]]]]:
    is_points = polar.type == TYPE_POINTS
    if not (points if is_points else values) or (values if is_points else points):
        wanted, unwanted = ("points", "values") if is_points else ("values", "points")
        raise ValueError(f"a type {polar.type} polar runs over '{wanted}'; give '{wanted}' and no '{unwanted}'")
    if is_points:
        return [(len(c), partial(_quietly, flow5.run_points, plane, polar, c)) for c in chunks(points, PROGRESS_STEPS)]
    return [(len(c), partial(_quietly, flow5.run, plane, polar, c)) for c in chunks(values, PROGRESS_STEPS)]


def _quietly[T](
    runner: Callable[[Plane, PlanePolar, Sequence[T], int], flow5.PlaneResults],
    plane: Plane,
    polar: PlanePolar,
    inputs: Sequence[T],
) -> tuple[PlaneOpp, ...]:
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", flow5.MissingPointsWarning)
        return runner(plane, polar, inputs, MAX_THREADS).points


def _gains(gains: Mapping[str, float]) -> dict[FlapKey, float]:
    return {flap: gain for flap, gain in gains.items()}


def _result_header(stored: StoredResult) -> dict[str, object]:
    return {
        "result_id": stored.result_id,
        "rows": stored.row_count,
        "incomplete": stored.incomplete,
        "columns": list(stored.table),
    }


def _scan_table(scan: TrimScan, state: FlightState | None) -> ResultTable:
    states = [point.state for point in scan.points if point.state is not None]
    if state is not None:
        states.append(state)
    return {column: [float(getattr(s.point, column)) for s in states] for column in TRIM_SCAN_COLUMNS}


def _state_summary(state: FlightState | None) -> dict[str, object] | None:
    if state is None:
        return None
    stability = state.stability
    return {
        "control": rounded(state.control),
        "flaps_deg": {name: rounded(angle) for name, angle in state.flaps.items()},
        "alpha_deg": rounded(state.alpha),
        "velocity_m_s": rounded(state.velocity),
        "cl": rounded(state.cl),
        "cm": rounded(state.point.cm),
        "target_error": None if state.target_error is None else rounded(state.target_error),
        "neutral_point_x_m": rounded(stability.neutral_point_x),
        "eigenvalues": [[rounded(e.real), rounded(e.imag)] for e in stability.eigenvalues],
        "controls": list(stability.control_names),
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


def _extremes(values: list[float]) -> dict[str, float | None]:
    return {"min": rounded(min(values)), "max": rounded(max(values)), "final": rounded(values[-1])}
