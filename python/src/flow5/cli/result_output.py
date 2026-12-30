"""Output of the CLI commands: JSON, CSV or a compact text table, to a file or stdout."""

import json
from collections.abc import Mapping, Sequence
from enum import StrEnum
from pathlib import Path
from typing import TextIO

from flow5.cli.exit_code import OutputError, UsageError
from flow5.serialize import DEFAULT_SUMMARY_ROWS, Number, Table, summarize, table_to_csv

JSON_INDENT = 2
COLUMN_GAP = "  "
MISSING_VALUE = "-"


class OutputFormat(StrEnum):
    """Result formats; ``table`` is a rounded summary for reading, not for further processing."""

    TABLE = "table"
    JSON = "json"
    CSV = "csv"


SUFFIX_FORMATS = {".json": OutputFormat.JSON, ".csv": OutputFormat.CSV, ".txt": OutputFormat.TABLE}


class ResultOutput:
    """Writes one result as JSON, CSV or table to ``path`` (and the table to ``stdout``) or to ``stdout``."""

    def __init__(
        self,
        stdout: TextIO,
        path: Path | None = None,
        output_format: OutputFormat | None = None,
        columns: Sequence[str] | None = None,
        max_rows: int = DEFAULT_SUMMARY_ROWS,
        quiet: bool = False,
    ) -> None:
        """Raises ``UsageError`` if the format is neither given nor known from the file suffix."""
        self._stdout = stdout
        self._path = path
        self._format = _resolved_format(path, output_format)
        self._columns = columns
        self._max_rows = max_rows
        self._quiet = quiet

    def write(self, data: object, table: Table, default_columns: Sequence[str] = ()) -> None:
        """Write ``data`` (JSON-ready) or ``table`` (CSV, table) in the chosen format.

        The text table shows ``--columns``, else those of ``default_columns`` in the table, else all
        columns with values.

        Raises:
            OutputError: If the file cannot be written.
            UsageError: If a requested column is not in the table.
        """
        text = self._formatted(data, table, default_columns)
        if self._path is None:
            self._stdout.write(text)
            return
        try:
            self._path.write_text(text, encoding="utf-8")
        except OSError as error:
            raise OutputError(f"cannot write {self._path}: {error}") from error
        if not self._quiet:
            summary = text if self._format == OutputFormat.TABLE else self.table_text(table, default_columns)
            self._stdout.write(summary + f"written to {self._path}\n")

    def table_text(self, table: Mapping[str, Sequence[Number]], default_columns: Sequence[str] = ()) -> str:
        """Rounded, evenly sampled rows of the table, aligned in columns."""
        try:
            summary = summarize(table, self._shown_columns(table, default_columns), self._max_rows)
        except ValueError as error:
            raise UsageError(f"--columns: {error}") from error
        if not summary["total_rows"]:
            return "(no points)\n"
        lines = _aligned([summary["columns"], *([_cell(value) for value in row] for row in summary["rows"])])
        if summary["omitted_rows"]:
            lines.append(f"({summary['omitted_rows']} of {summary['total_rows']} rows not shown)")
        return "\n".join(lines) + "\n"

    def _shown_columns(self, table: Mapping[str, Sequence[Number]], default_columns: Sequence[str]) -> Sequence[str]:
        if self._columns is not None:
            return self._columns
        return [column for column in default_columns if column in table] or _filled_columns(table)

    def _formatted(self, data: object, table: Table, default_columns: Sequence[str]) -> str:
        if self._format == OutputFormat.JSON:
            return json.dumps(data, indent=JSON_INDENT, allow_nan=False) + "\n"
        if self._format == OutputFormat.CSV:
            return table_to_csv(table)
        return self.table_text(table, default_columns)


def _resolved_format(path: Path | None, output_format: OutputFormat | None) -> OutputFormat:
    if output_format is not None:
        return output_format
    if path is None:
        return OutputFormat.TABLE
    if path.suffix.lower() not in SUFFIX_FORMATS:
        raise UsageError(f"--format: give the format of {path.name} ({', '.join(f.value for f in OutputFormat)})")
    return SUFFIX_FORMATS[path.suffix.lower()]


def _aligned(cells: list[list[str]]) -> list[str]:
    widths = [max(len(cell) for cell in column) for column in zip(*cells)]
    return [COLUMN_GAP.join(cell.rjust(width) for cell, width in zip(row, widths)) for row in cells]


def _filled_columns(table: Mapping[str, Sequence[Number]]) -> list[str]:
    return [column for column, values in table.items() if any(value is not None for value in values)]


def _cell(value: Number) -> str:
    return MISSING_VALUE if value is None else f"{value:g}"
