"""Result columns and compact tables that keep tool answers within a small token budget."""

import math
from collections.abc import Mapping, Sequence

from flow5 import Plane, PlaneOpp
from flow5.analysis import RESULT_COLUMNS
from flow5.mcp_server.session import ResultTable

MAX_SUMMARY_ROWS = 20
SIGNIFICANT_DIGITS = 4
HINGE_PREFIX = "hinge_moment "

JsonNumber = float | None


def opp_table(plane: Plane, points: Sequence[PlaneOpp]) -> ResultTable:
    """All scalar results per point plus one hinge-moment column [N.m] per flap of ``plane``."""
    table: ResultTable = {column: [float(getattr(opp, column)) for opp in points] for column in RESULT_COLUMNS}
    for flap in plane.flaps:
        table[HINGE_PREFIX + flap.name] = [float(opp.flap_moments[flap.wing][flap.index]) for opp in points]
    return table


def append_rows(table: ResultTable, rows: ResultTable) -> None:
    """Extend every column of ``table`` by the rows of ``rows`` (same columns)."""
    for column, values in rows.items():
        table.setdefault(column, []).extend(values)


def rounded(value: float, digits: int = SIGNIFICANT_DIGITS) -> JsonNumber:
    """``value`` to ``digits`` significant digits; None for NaN and infinities (no JSON form)."""
    if not math.isfinite(value):
        return None
    return float(f"{value:.{digits}g}")


def compact_table(
    table: Mapping[str, Sequence[float]], columns: Sequence[str], max_rows: int = MAX_SUMMARY_ROWS
) -> dict[str, list[JsonNumber]]:
    """Selected columns, rounded, with at most ``max_rows`` evenly spaced rows (first and last kept)."""
    missing = [column for column in columns if column not in table]
    if missing:
        raise ValueError(f"unknown columns {missing}; columns: {', '.join(table)}")
    length = len(table[columns[0]]) if columns else 0
    rows = _sample_rows(length, max_rows)
    return {column: [rounded(table[column][row]) for row in rows] for column in columns}


def _sample_rows(length: int, max_rows: int) -> list[int]:
    if length <= max_rows:
        return list(range(length))
    if max_rows == 1:
        return [0]
    return sorted({round(i * (length - 1) / (max_rows - 1)) for i in range(max_rows)})
