"""Stored results as PNG line plots (optional matplotlib, ``flow5[plot]``), rendered off-screen with Agg."""

from __future__ import annotations

import importlib
import importlib.util
import io
import math
import types
from collections.abc import Sequence
from dataclasses import dataclass
from typing import TYPE_CHECKING

from flow5.mcp_server.session import StoredResult
from flow5.serialize import DEFLECTION_COLUMN, HINGE_MOMENT_PREFIX, Number, Table

if TYPE_CHECKING:
    from matplotlib.axes import Axes

PLOT_SUFFIX = ".png"
PLOT_MIME_TYPE = "image/png"
MAX_PANELS = 6
MAX_SERIES = 12
PANEL_HEIGHT_IN = 2.0
FIGURE_WIDTH_IN = 6.4
FIGURE_MARGIN_IN = 0.8
DPI = 100
RUNNING_VARIABLES = ("alpha", "velocity", "beta", "ctrl")
DEFAULT_Y: dict[str, tuple[str, ...]] = {
    "flap sweep": ("cm",),
    "polar run": ("cl", "cd", "cm"),
    "trim": ("velocity", "cl", "cm"),
}
SWEEP_KIND = "flap sweep"
TIME_KIND = "time response"
TIME_COLUMN = "time"
UNITS = {
    "alpha": "deg",
    "beta": "deg",
    "phi": "deg",
    "velocity": "m/s",
    "mass": "kg",
    DEFLECTION_COLUMN: "deg",
    TIME_COLUMN: "s",
}
TIME_RESPONSE_UNITS = {"u": "m/s", "v": "m/s", "w": "m/s", "q": "rad/s", "p": "rad/s", "r": "rad/s"} | {
    "theta": "rad",
    "phi": "rad",
}
HINGE_MOMENT_UNIT = "N.m"
COEFFICIENT_UNIT = "-"


def plotting_available() -> bool:
    """Whether matplotlib is installed (``pip install flow5[plot]``)."""
    return importlib.util.find_spec("matplotlib") is not None


@dataclass(frozen=True)
class PlotAxes:
    """What to draw: ``y`` columns over ``x``, one panel per y column, one line per value of ``series``."""

    x: str
    y: tuple[str, ...]
    series: str | None = None


class ResultPlotter:
    """Draws stored results as stacked line plots, one panel per column with its unit, a legend per series."""

    def default_axes(self, stored: StoredResult) -> PlotAxes:
        """Typical plot of a result: Cm over deflection (flap sweep), coefficients over the running variable."""
        x = self._default_x(stored)
        series = self._sweep_series(stored.table) if stored.kind == SWEEP_KIND else None
        return PlotAxes(x, self._default_y(stored, x), series)

    def axes(self, stored: StoredResult, x: str | None, y: Sequence[str] | None, series: str | None) -> PlotAxes:
        """Requested axes; parts not given take the defaults (the default series only with the default x).

        Raises:
            ValueError: If a column is unknown, more than ``MAX_PANELS`` y columns are asked for or the
                series has more than ``MAX_SERIES`` values.
        """
        default = self.default_axes(stored)
        x_column = x or default.x
        default_series = default.series if x_column == default.x else None
        chosen = PlotAxes(x_column, tuple(y or default.y), series or default_series)
        self._check(stored, chosen)
        return chosen

    def render(self, stored: StoredResult, axes: PlotAxes) -> bytes:
        """PNG image of ``axes`` of a stored result (no display needed)."""
        figure_module, canvas_module = _matplotlib_modules()
        height = FIGURE_MARGIN_IN + PANEL_HEIGHT_IN * len(axes.y)
        figure = figure_module.Figure(figsize=(FIGURE_WIDTH_IN, height), dpi=DPI, layout="constrained")
        panels = figure.subplots(len(axes.y), 1, sharex=True, squeeze=False)[:, 0]
        for panel, column in zip(panels, axes.y, strict=True):
            self._draw_panel(panel, stored, axes, column)
        panels[-1].set_xlabel(_label(stored, axes.x))
        if axes.series is not None:
            panels[0].legend(fontsize="small")
        figure.suptitle(f"{stored.result_id}: {stored.kind} of {stored.source}", fontsize="medium")
        buffer = io.BytesIO()
        canvas_module.FigureCanvasAgg(figure).print_png(buffer)
        return buffer.getvalue()

    def _draw_panel(self, panel: Axes, stored: StoredResult, axes: PlotAxes, column: str) -> None:
        for label, rows in _series_rows(stored.table, axes.series):
            xs, ys = _points(stored.table, axes.x, column, rows)
            panel.plot(xs, ys, marker=".", label=label)
        panel.set_title(column, loc="left", fontsize="medium")
        panel.set_ylabel(f"[{_unit(stored, column)}]")
        panel.grid(True, alpha=0.3)

    def _default_x(self, stored: StoredResult) -> str:
        if stored.kind == TIME_KIND:
            return TIME_COLUMN
        if stored.kind == SWEEP_KIND:
            return DEFLECTION_COLUMN
        varying = [c for c in RUNNING_VARIABLES if len(_distinct(stored.table.get(c, []))) > 1]
        return next(iter(varying), next(iter(stored.table)))

    def _default_y(self, stored: StoredResult, x: str) -> tuple[str, ...]:
        wanted = DEFAULT_Y.get(stored.kind, tuple(stored.table))
        return tuple(column for column in wanted if column in stored.table and column != x)

    def _sweep_series(self, table: Table) -> str | None:
        return next((c for c in RUNNING_VARIABLES if len(_distinct(table.get(c, []))) > 1), None)

    def _check(self, stored: StoredResult, axes: PlotAxes) -> None:
        if not axes.y:
            raise ValueError(f"give y columns to plot; columns of {stored.result_id}: {', '.join(stored.table)}")
        if len(axes.y) > MAX_PANELS:
            raise ValueError(f"at most {MAX_PANELS} y columns per plot (got {len(axes.y)})")
        self._check_columns(stored, [axes.x, *axes.y, *([axes.series] if axes.series else [])])
        if axes.series is not None and len(_distinct(stored.table[axes.series])) > MAX_SERIES:
            raise ValueError(f"series {axes.series!r} has more than {MAX_SERIES} values; choose another column")

    def _check_columns(self, stored: StoredResult, named: list[str]) -> None:
        unknown = [c for c in named if c not in stored.table]
        if unknown:
            known = ", ".join(stored.table)
            raise ValueError(f"unknown column {', '.join(map(repr, unknown))}; columns of {stored.result_id}: {known}")


def _matplotlib_modules() -> tuple[types.ModuleType, types.ModuleType]:
    try:
        return importlib.import_module("matplotlib.figure"), importlib.import_module("matplotlib.backends.backend_agg")
    except ImportError as error:
        raise ImportError("plots need matplotlib: pip install flow5[plot]") from error


def _distinct(values: Sequence[Number]) -> set[float]:
    return {v for v in values if v is not None}


def _series_rows(table: Table, series: str | None) -> list[tuple[str | None, list[int]]]:
    count = len(next(iter(table.values()), []))
    if series is None:
        return [(None, list(range(count)))]
    values = table[series]
    unit = UNITS.get(series, COEFFICIENT_UNIT)
    return [
        (f"{series} = {value:g} {unit}", [i for i in range(count) if values[i] == value])
        for value in sorted(_distinct(values))
    ]


def _points(table: Table, x: str, y: str, rows: list[int]) -> tuple[list[float], list[float]]:
    pairs = sorted((_number(table[x][i]), _number(table[y][i])) for i in rows)
    return [p[0] for p in pairs], [p[1] for p in pairs]


def _number(value: Number) -> float:
    return math.nan if value is None else value


def _label(stored: StoredResult, column: str) -> str:
    return f"{column} [{_unit(stored, column)}]"


def _unit(stored: StoredResult, column: str) -> str:
    if stored.kind == TIME_KIND and column in TIME_RESPONSE_UNITS:
        return TIME_RESPONSE_UNITS[column]
    if column.startswith(HINGE_MOMENT_PREFIX):
        return HINGE_MOMENT_UNIT
    return UNITS.get(column, COEFFICIENT_UNIT)
