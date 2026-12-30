"""Results as plain tables, JSON-ready dicts, CSV text and compact summaries (for the CLI and the MCP server)."""

import csv
import io
import math
from collections.abc import Mapping, Sequence
from typing import NotRequired, TypedDict

from flow5._core import PlaneOpp, StabilityResult
from flow5.analysis import RESULT_COLUMNS, PlaneResults
from flow5.flap_sweep import FlapSweep
from flow5.flight_state import LATERAL_STATES, LONGITUDINAL_STATES, FlightState, TimeResponse

DEFLECTION_COLUMN = "deflection"
HINGE_MOMENT_PREFIX = "hinge_moment"
DEFAULT_SUMMARY_ROWS = 20
MIN_SUMMARY_ROWS = 2
DEFAULT_SIGNIFICANT_DIGITS = 4

Number = float | None
Table = dict[str, list[Number]]
Row = dict[str, Number]


class StabilityDict(TypedDict):
    """Stability results of a type 7 point."""

    eigenvalues: list[list[Number]]
    neutral_point_x: Number
    derivatives: dict[str, Number]
    control_derivatives: dict[str, dict[str, Number]]


class ResultsDict(TypedDict):
    """Rows of a run; ``stability`` per row for type 7 points, ``warnings`` from the core's log."""

    rows: list[Row]
    stability: NotRequired[list[StabilityDict | None]]
    warnings: NotRequired[list[str]]


class SweepDict(TypedDict):
    """Rows of a flap sweep and which deflections were run."""

    rows: list[Row]
    deflections: list[float]
    failed: list[dict[str, float | str]]
    skipped: list[float]
    cancelled: bool
    missing_points: int


class FlightStateDict(TypedDict):
    """Trimmed flight state."""

    control: Number
    flaps: dict[str, Number]
    alpha: Number
    velocity: Number
    cl: Number
    cm: Number
    target_error: Number
    stability: NotRequired[StabilityDict]


class TimeResponseDict(TypedDict):
    """Time history columns."""

    longitudinal: bool
    columns: Table


class TableSummary(TypedDict):
    """Compact table: selected rows, rounded, and the value range per column."""

    columns: list[str]
    rows: list[list[Number]]
    total_rows: int
    omitted_rows: int
    ranges: dict[str, list[Number] | None]


def json_number(value: float) -> Number:
    """Float for JSON: NaN and infinities become None."""
    number = float(value)
    return number if math.isfinite(number) else None


def results_table(results: PlaneResults, flap_names: Sequence[str] = ()) -> Table:
    """Scalar results per point as columns, plus one hinge moment column [N.m] per flap.

    Args:
        results: Results of ``flow5.run``.
        flap_names: Flap names in the core's order (``[f.name for f in plane.flaps]``); without them
            the hinge moment columns are numbered ``hinge_moment_1 ...`` in the same order.

    Raises:
        ValueError: If ``flap_names`` does not match the number of flaps of the points.
    """
    table: Table = {column: [json_number(getattr(opp, column)) for opp in results.points] for column in RESULT_COLUMNS}
    moments = [[json_number(m) for wing in opp.flap_moments for m in wing] for opp in results.points]
    names = _flap_column_names(moments[0] if moments else list(flap_names), flap_names)
    return table | {f"{HINGE_MOMENT_PREFIX}_{name}": [row[k] for row in moments] for k, name in enumerate(names)}


def _flap_column_names(first_row: Sequence[object], flap_names: Sequence[str]) -> list[str]:
    if not flap_names:
        return [str(k + 1) for k in range(len(first_row))]
    if len(flap_names) != len(first_row):
        raise ValueError(f"{len(flap_names)} flap names given for {len(first_row)} flaps")
    return list(flap_names)


def sweep_table(sweep: FlapSweep, flap_names: Sequence[str] = ()) -> Table:
    """All points of a flap sweep as columns: ``deflection`` [deg], then the columns of ``results_table``.

    Steps without points add no rows; give ``flap_names`` to name the hinge moment columns.
    """
    merged: Table = {DEFLECTION_COLUMN: []}
    for step in (step for step in sweep.steps if step.results.points):
        table = results_table(step.results, flap_names)
        merged[DEFLECTION_COLUMN].extend([step.deflection] * len(step.results.points))
        for column, values in table.items():
            merged.setdefault(column, []).extend(values)
    return merged


def table_rows(table: Mapping[str, Sequence[Number]]) -> list[dict[str, Number]]:
    """Columns as a list of row records."""
    columns = list(table)
    length = len(table[columns[0]]) if columns else 0
    return [{column: table[column][i] for column in columns} for i in range(length)]


def table_to_csv(table: Mapping[str, Sequence[Number]]) -> str:
    """Columns as CSV text with a header row; missing values are empty fields."""
    buffer = io.StringIO()
    writer = csv.writer(buffer, lineterminator="\n")
    writer.writerow(table)
    for row in table_rows(table):
        writer.writerow(["" if value is None else repr(value) for value in row.values()])
    return buffer.getvalue()


def results_to_dict(results: PlaneResults, flap_names: Sequence[str] = ()) -> ResultsDict:
    """JSON-ready results: ``rows`` (see ``results_table``), ``stability`` and ``warnings`` (see ``ResultsDict``).

    ``warnings`` holds ``PlaneResults.log_issues`` and is only present if the core reported any.
    """
    data: ResultsDict = {"rows": table_rows(results_table(results, flap_names))}
    if results.log_issues:
        data["warnings"] = list(results.log_issues)
    stability = [opp.stability for opp in results.points]
    if any(result is not None for result in stability):
        data["stability"] = [None if result is None else stability_to_dict(result) for result in stability]
    return data


def results_to_csv(results: PlaneResults, flap_names: Sequence[str] = ()) -> str:
    """Results as CSV text (columns of ``results_table``)."""
    return table_to_csv(results_table(results, flap_names))


def sweep_to_dict(sweep: FlapSweep, flap_names: Sequence[str] = ()) -> SweepDict:
    """JSON-ready flap sweep: rows, deflections run, skipped by cancellation and failed point count."""
    return {
        "rows": table_rows(sweep_table(sweep, flap_names)),
        "deflections": list(sweep.deflections),
        "failed": [{"deflection": failure.deflection, "error": failure.error} for failure in sweep.failed],
        "skipped": list(sweep.skipped),
        "cancelled": sweep.cancelled,
        "missing_points": sweep.missing,
    }


def complex_pair(value: complex) -> list[Number]:
    """Complex number as [re, im] for JSON."""
    return [json_number(value.real), json_number(value.imag)]


def stability_to_dict(result: StabilityResult) -> StabilityDict:
    """Eigenvalues [[re, im]] (4 longitudinal, 4 lateral, 1/s), derivatives and control derivatives."""
    return {
        "eigenvalues": [complex_pair(value) for value in result.eigenvalues],
        "neutral_point_x": json_number(result.neutral_point_x),
        "derivatives": {name: json_number(value) for name, value in result.derivatives.items()},
        "control_derivatives": {
            name: {key: json_number(value) for key, value in derivatives.items()}
            for name, derivatives in zip(result.control_names, result.control_derivatives)
        },
    }


def operating_point_to_dict(opp: PlaneOpp) -> dict[str, Number | list[list[Number]]]:
    """Scalar results of one point (``RESULT_COLUMNS``) and ``flap_moments`` per wing and flap [N.m]."""
    data: dict[str, Number | list[list[Number]]] = {c: json_number(getattr(opp, c)) for c in RESULT_COLUMNS}
    data["flap_moments"] = [[json_number(m) for m in wing] for wing in opp.flap_moments]
    return data


def flight_state_to_dict(state: FlightState) -> FlightStateDict:
    """Trimmed state: control value, flap angles [deg], alpha, velocity, CL, Cm and stability results."""
    data: FlightStateDict = {
        "control": json_number(state.control),
        "flaps": {name: json_number(angle) for name, angle in state.flaps.items()},
        "alpha": json_number(state.alpha),
        "velocity": json_number(state.velocity),
        "cl": json_number(state.cl),
        "cm": json_number(state.point.cm),
        "target_error": None if state.target_error is None else json_number(state.target_error),
    }
    if state.point.stability is not None:
        data["stability"] = stability_to_dict(state.point.stability)
    return data


def time_response_to_dict(response: TimeResponse) -> TimeResponseDict:
    """Time [s] and the perturbation states (SI, rad) as columns."""
    names = LONGITUDINAL_STATES if response.longitudinal else LATERAL_STATES
    columns: Table = {"time": [json_number(t) for t in response.time]}
    for k, name in enumerate(names):
        columns[name] = [json_number(v) for v in response.states[:, k]]
    return {"longitudinal": response.longitudinal, "columns": columns}


def summarize(
    table: Mapping[str, Sequence[Number]],
    columns: Sequence[str] | None = None,
    max_rows: int = DEFAULT_SUMMARY_ROWS,
    significant_digits: int = DEFAULT_SIGNIFICANT_DIGITS,
) -> TableSummary:
    """Compact view of a table: evenly spaced rows (first and last kept), rounded, with column ranges.

    Args:
        table: Columns of equal length.
        columns: Columns to keep (default: all).
        max_rows: Most rows in the summary (>= 2).
        significant_digits: Digits kept per value.

    Raises:
        ValueError: If a column is unknown, max_rows < 2 or significant_digits < 1.
    """
    selected = _selected_columns(table, columns)
    if max_rows < MIN_SUMMARY_ROWS or significant_digits < 1:
        raise ValueError(f"max_rows must be >= {MIN_SUMMARY_ROWS} and significant_digits >= 1")
    length = len(table[selected[0]]) if selected else 0
    picked = _spread_indices(length, max_rows)
    return {
        "columns": selected,
        "rows": [[_rounded(table[column][i], significant_digits) for column in selected] for i in picked],
        "total_rows": length,
        "omitted_rows": length - len(picked),
        "ranges": {column: _range(table[column], significant_digits) for column in selected},
    }


def _selected_columns(table: Mapping[str, Sequence[Number]], columns: Sequence[str] | None) -> list[str]:
    selected = list(table) if columns is None else list(columns)
    unknown = [column for column in selected if column not in table]
    if unknown:
        raise ValueError(f"unknown column(s) {', '.join(unknown)}; columns: {', '.join(table)}")
    return selected


def _spread_indices(length: int, max_rows: int) -> list[int]:
    if length <= max_rows:
        return list(range(length))
    return sorted({round(i * (length - 1) / (max_rows - 1)) for i in range(max_rows)})


def _rounded(value: Number, digits: int) -> Number:
    if value is None or value == 0.0:
        return value
    return round(value, digits - 1 - math.floor(math.log10(abs(value))))


def _range(values: Sequence[Number], digits: int) -> list[Number] | None:
    present = [value for value in values if value is not None]
    return [_rounded(min(present), digits), _rounded(max(present), digits)] if present else None
